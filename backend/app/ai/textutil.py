"""Bilingual (English/Arabic) text utilities: language detection, normalization, tokenization."""
from __future__ import annotations

import re
from collections import Counter

_AR_RANGE = re.compile(r"[\u0600-\u06FF]")
_LAT_RANGE = re.compile(r"[A-Za-z]")
_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9'-]+|[\u0621-\u064A]{2,}|\d+")

STOP_EN = set("""a an the and or but if of to in on at by for with from as is are was were be been being this that these
those it its we our you your they their he she i me my us them do does did done have has had not no yes so than then
there here what which who whom when where why how all any each more most some such can could should would will shall
may might must also just about into over under again very too only own same other out up down off further once both
few nor per via let lets let's okay ok thanks thank think going get got need needs one two three new well like make
really yeah sure right maybe next last week weeks month day days time team meeting""".split())
STOP_AR = set("""في من على إلى الى عن مع هذا هذه ذلك تلك التي الذي الذين هو هي هم نحن انا أنا أنت انت كان كانت يكون
تكون ثم أو او و لا لم لن ما ماذا لماذا كيف هل قد كل بعض أي اي إن ان أن إذا اذا عند حتى بين بعد قبل لكن يجب نحتاج
سوف سيتم تم أيضا ايضا جدا فقط الآن الان اليوم غدا""".split())


def detect_language(text: str) -> str:
    ar = len(_AR_RANGE.findall(text))
    lat = len(_LAT_RANGE.findall(text))
    if ar == 0 and lat == 0:
        return "unknown"
    if ar and lat:
        ratio = ar / (ar + lat)
        if 0.15 < ratio < 0.85:
            return "mixed"
        return "ar" if ratio >= 0.85 else "en"
    return "ar" if ar else "en"


def normalize_ar(text: str) -> str:
    text = _DIACRITICS.sub("", text)
    text = re.sub("[إأآا]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return text


_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٪", "01234567890123456789%")


def strip_ar_marks(text: str) -> str:
    """Remove harakat and tatweel and turn Arabic-Indic digits and ٪ into ASCII. Letters are kept as written,
    so patterns that spell hamza forms still match. Used before rule matching, never on displayed text."""
    return _DIACRITICS.sub("", text).translate(_AR_DIGITS)


def normalize(text: str) -> str:
    return normalize_ar(text.lower())


def _stem_ar(tok: str) -> str:
    for p in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if tok.startswith(p) and len(tok) - len(p) >= 3:
            tok = tok[len(p):]
            break
    for s in ("ات", "ون", "ين", "ها", "هم", "نا"):
        if tok.endswith(s) and len(tok) - len(s) >= 3:
            tok = tok[: -len(s)]
            break
    return tok


def _stem_en(tok: str) -> str:
    for s in ("ingly", "ing", "edly", "ed", "ies", "es", "s"):
        if tok.endswith(s) and len(tok) - len(s) >= 4:
            return tok[: -len(s)] + ("y" if s == "ies" else "")
    return tok


def tokens(text: str, stem: bool = True) -> list[str]:
    out = []
    for t in _TOKEN.findall(normalize(text)):
        if t in STOP_EN or t in STOP_AR:
            continue
        if stem:
            t = _stem_ar(t) if _AR_RANGE.match(t) else _stem_en(t)
        out.append(t)
    return out


def keywords(text: str, k: int = 8) -> list[str]:
    c = Counter(t for t in tokens(text) if len(t) > 3 and not t.isdigit())
    return [w for w, _ in c.most_common(k)]


def jaccard(a: str, b: str) -> float:
    sa, sb = set(tokens(a)), set(tokens(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?؟])\s+|\n+", text)
    return [p.strip() for p in parts if p and p.strip()]
