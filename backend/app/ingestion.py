"""Upload validation (type, size, magic bytes, archive bombs) and text extraction with source refs."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.ai.textutil import detect_language
from app.config import get_settings

TEXT_EXT = {".txt", ".md", ".vtt", ".srt", ".csv"}
OFFICE_EXT = {".docx", ".pptx", ".xlsx"}
DOC_EXT = TEXT_EXT | OFFICE_EXT | {".pdf"}
AUDIO_EXT = {".webm", ".ogg", ".wav", ".mp3", ".m4a"}
MAX_UNZIPPED = 100 * 1024 * 1024


class UploadRejected(ValueError):
    pass


@dataclass
class Segment:
    idx: int
    text: str
    speaker: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    page: int | None = None
    language: str = "en"


@dataclass
class Extracted:
    text: str
    segments: list[Segment]
    page_count: int | None = None
    kind: str = "document"
    meta: dict = field(default_factory=dict)


def _sniff_audio(data: bytes, ext: str) -> bool:
    if ext == ".webm":
        return data[:4] == b"\x1a\x45\xdf\xa3"
    if ext == ".ogg":
        return data[:4] == b"OggS"
    if ext == ".wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if ext == ".mp3":
        return data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
    if ext == ".m4a":
        return data[4:8] == b"ftyp"
    return False


def validate_upload(filename: str, data: bytes, allowed: set[str]) -> str:
    """Returns the normalized extension or raises UploadRejected."""
    st = get_settings()
    if not filename or len(filename) > 255 or "\x00" in filename:
        raise UploadRejected("invalid filename")
    ext = Path(filename).suffix.lower()
    if ext not in allowed:
        raise UploadRejected(f"file type {ext or '(none)'} not allowed")
    if not data:
        raise UploadRejected("empty file")
    if len(data) > st.max_upload_mb * 1024 * 1024:
        raise UploadRejected(f"file exceeds {st.max_upload_mb} MB")
    if ext in AUDIO_EXT:
        if not _sniff_audio(data, ext):
            raise UploadRejected("audio content does not match its extension")
    elif ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise UploadRejected("not a valid PDF")
    elif ext in OFFICE_EXT:
        if not data.startswith(b"PK"):
            raise UploadRejected("not a valid Office Open XML file")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if "[Content_Types].xml" not in names:
                    raise UploadRejected("missing content types")
                if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                    raise UploadRejected("archive expands beyond allowed size")
                if any(n.lower().endswith((".exe", ".dll", ".sh", ".js", ".bat")) for n in names):
                    raise UploadRejected("embedded executable content")
                if any(n.lower().endswith("vbaproject.bin") for n in names):
                    raise UploadRejected("macro-enabled documents are not accepted")
        except zipfile.BadZipFile as e:
            raise UploadRejected("corrupted archive") from e
    elif ext in TEXT_EXT:
        if b"\x00" in data[:4096]:
            raise UploadRejected("binary content in text file")
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise UploadRejected("text files must be UTF-8") from e
    return ext


def store_bytes(org_id: int, data: bytes, ext: str) -> tuple[str, str]:
    """Stores under a server-generated name (never the user filename). Storage abstraction: local disk;
    swap this function for object storage in production."""
    base = Path(get_settings().storage_dir) / f"org_{org_id}"
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(data)
    return str(path), hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ transcript parsing
_TS = r"(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)"
_LINE_TS_SPK = re.compile(rf"^\s*\[?{_TS}\]?\s*[-–—]?\s*([^:\[\]]{{1,80}}?)\s*:\s*(.+)$")
_LINE_SPK = re.compile(r"^\s*([A-Za-z\u0600-\u06FF][A-Za-z\u0600-\u06FF .'()\-]{0,60}?)\s*:\s+(.+)$")
_VTT_CUE = re.compile(rf"{_TS}\s*-->\s*{_TS}")
_VTT_VOICE = re.compile(r"<v\s+([^>]+)>(.*)")


def ts_to_sec(ts: str) -> float:
    parts = ts.replace(",", ".").split(":")
    parts = [float(p) for p in parts]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def sec_to_ts(sec: float | None) -> str | None:
    if sec is None:
        return None
    s = int(sec)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _looks_like_speaker(name: str) -> bool:
    words = name.split()
    return 0 < len(words) <= 6 and not any(ch.isdigit() for ch in name) and not name.lower().startswith(
        ("http", "note", "agenda", "action", "decision", "topic", "item", "q", "re"))


def parse_transcript(text: str) -> list[Segment]:
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    segs: list[Segment] = []
    if "-->" in text:  # VTT / SRT
        lines = text.split("\n")
        i = 0
        while i < len(lines):
            m = _VTT_CUE.search(lines[i])
            if m:
                start, end = ts_to_sec(m.group(1)), ts_to_sec(m.group(2))
                i += 1
                buf = []
                while i < len(lines) and lines[i].strip() and not _VTT_CUE.search(lines[i]):
                    buf.append(lines[i].strip())
                    i += 1
                body = " ".join(buf)
                spk = None
                vm = _VTT_VOICE.match(body)
                if vm:
                    spk, body = vm.group(1).strip(), re.sub(r"</v>", "", vm.group(2)).strip()
                else:
                    sm = _LINE_SPK.match(body)
                    if sm and _looks_like_speaker(sm.group(1)):
                        spk, body = sm.group(1).strip(), sm.group(2).strip()
                if body:
                    segs.append(Segment(len(segs), body, spk, start, end, language=detect_language(body)))
            else:
                i += 1
        if segs:
            return segs
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.upper() == "WEBVTT":
            continue
        m = _LINE_TS_SPK.match(line)
        if m and _looks_like_speaker(m.group(2)):
            segs.append(Segment(len(segs), m.group(3).strip(), m.group(2).strip(), ts_to_sec(m.group(1)),
                                language=detect_language(m.group(3))))
            continue
        m = _LINE_SPK.match(line)
        if m and _looks_like_speaker(m.group(1)):
            segs.append(Segment(len(segs), m.group(2).strip(), m.group(1).strip(), language=detect_language(m.group(2))))
            continue
        if segs and segs[-1].speaker is None and len(segs[-1].text) < 600 and not line.startswith(("#", "-", "*")):
            segs[-1].text += " " + line
        else:
            segs.append(Segment(len(segs), line.lstrip("#-* ").strip(), None, language=detect_language(line)))
    # fill end times
    for a, b in zip(segs, segs[1:]):
        if a.start_sec is not None and b.start_sec is not None and a.end_sec is None:
            a.end_sec = b.start_sec
    return [s for s in segs if s.text]


# ------------------------------------------------------------------ document extraction
def _paragraph_segments(pages: list[str]) -> list[Segment]:
    segs: list[Segment] = []
    for pno, page in enumerate(pages, start=1):
        for para in re.split(r"\n\s*\n|\n(?=[-*•]\s)", page):
            para = " ".join(para.split())
            if len(para) >= 3:
                segs.append(Segment(len(segs), para, page=pno if len(pages) > 1 or pno > 1 else pno,
                                    language=detect_language(para)))
    return segs


def extract(filename: str, data: bytes) -> Extracted:
    ext = Path(filename).suffix.lower()
    if ext in {".txt", ".md", ".vtt", ".srt"}:
        text = data.decode("utf-8-sig")
        segs = parse_transcript(text)
        has_speakers = sum(1 for s in segs if s.speaker) >= max(2, len(segs) // 3)
        if not has_speakers and ext in {".txt", ".md"}:
            segs = _paragraph_segments([text])
        return Extracted(text, segs, kind="transcript" if has_speakers or ext in {".vtt", ".srt"} else "document")
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
        return Extracted("\n\n".join(pages), _paragraph_segments(pages), page_count=len(pages))
    if ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        paras = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                paras.append(" | ".join(c.text.strip() for c in row.cells))
        text = "\n".join(paras)
        segs = parse_transcript(text)
        if sum(1 for s in segs if s.speaker) < max(2, len(segs) // 3):
            segs = [Segment(i, p, language=detect_language(p)) for i, p in enumerate(paras)]
            return Extracted(text, segs)
        return Extracted(text, segs, kind="transcript")
    if ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        pages = []
        for slide in prs.slides:
            texts = [sh.text_frame.text for sh in slide.shapes if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip()]
            pages.append("\n\n".join(texts))
        return Extracted("\n\n".join(pages), _paragraph_segments(pages), page_count=len(pages), meta={"unit": "slide"})
    if ext == ".csv":
        text = data.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        header = rows[0] if rows else []
        segs = []
        for r in rows[1:2001]:
            line = "; ".join(f"{h}: {v}" for h, v in zip(header, r) if v)
            if line:
                segs.append(Segment(len(segs), line, page=len(segs) + 2, language=detect_language(line)))
        return Extracted(text, segs, meta={"unit": "row"})
    if ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        segs, lines = [], []
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True, max_row=2000))
            header = [str(h) if h is not None else "" for h in (rows[0] if rows else [])]
            for rno, r in enumerate(rows[1:], start=2):
                line = "; ".join(f"{h}: {v}" for h, v in zip(header, r) if v not in (None, ""))
                if line:
                    lines.append(line)
                    segs.append(Segment(len(segs), f"[{ws.title}] {line}", page=rno, language=detect_language(line)))
        return Extracted("\n".join(lines), segs, meta={"unit": "row"})
    raise UploadRejected(f"cannot extract {ext}")
