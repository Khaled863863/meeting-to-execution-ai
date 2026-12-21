"""Meeting analysis: LLM path (Ollama, schema-validated) with a deterministic rule-based fallback.

The rule-based analyzer is NOT AI inference. It is bilingual (EN/AR) pattern extraction that keeps a
segment reference for every item, and its output is labelled `rule_based` everywhere."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai import llm
from app.ai.schemas import CATEGORIES, AnalysisItem, MeetingAnalysis
from app.ai.textutil import detect_language, jaccard, keywords, split_sentences, strip_ar_marks
from app.ingestion import Segment, sec_to_ts
from app.security import llm_guard
from app.security.injection import scan, wrap_untrusted


@dataclass
class AnalysisOutput:
    analysis: MeetingAnalysis
    analyzer: str
    summary_method: str
    language: str
    notes: list[str]


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.IGNORECASE)


P = {
    "decision": _rx(r"\b(we|team|board|everyone)\s+(have\s+|has\s+|all\s+)?(decided|agreed|approved|confirmed)\b",
                    r"\bdecision\s*(is|:)", r"\bit'?s (decided|agreed)\b", r"\blet'?s go with\b", r"\bwe will go with\b",
                    r"\bfinal (decision|call)\b", r"\bis approved\b", r"\bagreed\b\s*[:.]",
                    r"قررنا", r"اتفقنا", r"تم الاتفاق", r"القرار", r"تمت الموافقة", r"وافقنا", r"سنعتمد",
                    # Lebanese / Levantine
                    r"خلص (منعمل|منمشي|منبلش|منروح|منعتمد|قررنا|اتفقنا)", r"منمشي ب", r"استقرينا على", r"رسينا على",
                    r"ثبتنا", r"حسمنا", r"متفقين", r"صار القرار", r"قرار نهائي"),
    "commitment": _rx(r"\bI(?:'ll| will| can take| am going to|'m going to| commit to| own)\b", r"\bmy team will\b",
                      r"\bleave it (with|to) me\b", r"سأقوم", r"سأتولى", r"سأعمل", r"سأجهز", r"سأرسل", r"سأكون مسؤول",
                      r"سأعد", r"سأتابع", r"فريقي سي",
                      # Lebanese: "I'll ..." is "أنا رح ..." / "أنا ب..." / "عليّ"
                      r"(أنا|انا) (رح|ح|بدي|عم) ", r"(أنا|انا) ب(جهز|عمل|تابع|بعت|حكي|كتب|حضر|تكفل|اهتم|خلص)",
                      r"خلي(ها|ه)? علي", r"عليي", r"بتكفل", r"بتكفّل", r"(أنا|انا) مسؤول"),
    "action_item": _rx(r"\baction item\b", r"\bneeds? to\b", r"\bhas to\b", r"\bhave to\b", r"\bmust\b",
                       r"\bto[- ]do\b", r"\bplease\b", r"\bwill (prepare|draft|build|set up|deliver|create|send|review|update|integrate|migrate|publish|launch|train|run|map|define)\b",
                       r"\b\w+ will (own|handle|lead|take)\b",
                       r"يجب", r"نحتاج إلى", r"نحتاج الى", r"لازم", r"مطلوب", r"بند عمل",
                       r"بدنا", r"منحتاج", r"ضروري", r"المطلوب", r"لازمنا"),
    "idea": _rx(r"\bwhat if\b", r"\b(an |one |my )?idea\b", r"\bwe could\b", r"\bmaybe we\b", r"\bhow about\b",
                r"\b(i |we )?(suggest|propose)\b", r"\bproposal\b", r"\bmight be worth\b", r"\bcould try\b",
                r"\bwhy don'?t we\b", r"\bbrainstorm", r"ماذا لو", r"فكرة", r"اقترح", r"أقترح", r"نقترح", r"يمكننا", r"ربما",
                r"شو رأي(كن|كم|ك|كو)", r"شو بتقول(و)?", r"ليش ما (منعمل|نعمل|منجرب|نجرب)", r"فينا ن", r"منقدر ن",
                r"بقترح", r"منقترح", r"اقتراحي", r"يمكن من(عمل|جرب)"),
    "risk": _rx(r"\brisks?\b", r"\bconcern", r"\bworr(y|ied)\b", r"\b(might|could|will) (delay|slip|block)\b",
                r"\bbottleneck\b", r"\bblock(er|ed)\b", r"\bthe problem is\b", r"\bchallenge\b", r"\bdepends on\b",
                r"\bdependency\b", r"\bcan'?t start until\b", r"خطر", r"مخاطر", r"قلق", r"مشكلة", r"تأخير", r"عائق", r"يعتمد على",
                r"خايف", r"خوفي", r"قلقان", r"تأخر", r"تتأخر", r"يتأخر", r"ما (تكفي|بتكفي|بيكفي|يكفي)", r"مش (كافية|كافي)",
                r"بيعتمد على", r"متوقف على", r"ما منقدر نبلش قبل"),
    "question": _rx(r"\?\s*$", r"؟", r"\bopen question\b", r"\bnot sure\b", r"\bunclear\b", r"\bunresolved\b",
                    r"\bTBD\b", r"\bwe don'?t know\b", r"\bstill need to (figure|decide)\b", r"غير واضح", r"لم نحدد", r"سؤال",
                    r"مش واضح", r"مش معروف", r"ما حددنا", r"ما قررنا", r"ما منعرف", r"بعد ما (عرفنا|حددنا)"),
    "follow_up": _rx(r"\bfollow[- ]?up\b", r"\bnext meeting\b", r"\brevisit\b", r"\bcheck back\b", r"\bcircle back\b",
                     r"\breport back\b", r"\bcheck[- ]in\b", r"متابعة", r"الاجتماع القادم", r"نراجع", r"سنعود",
                     r"منرجع (منحكي|منشوف|منتابع)", r"(الاجتماع|الجلسة) (الجاي|الجاية|الجايي)", r"منتابع", r"منراجع"),
    "insight": _rx(r"\bdata shows\b", r"\bwe (found|learned|noticed|saw)\b", r"\binsight\b", r"\bturns out\b",
                   r"\bsurvey\b", r"\b\d+(\.\d+)?\s?%", r"\baverage\b", r"\b(increased|decreased|dropped|rose|grew)\b",
                   r"\bcurrently\b.*\b\d+\b", r"\bpercent\b", r"لاحظنا", r"البيانات", r"نسبة", r"متوسط", r"ارتفع", r"انخفض",
                   r"طلع معنا", r"الأرقام بتقول", r"الارقام بتقول"),
}
TOPIC_RX = re.compile(r"^(agenda(\s+item)?\s*\d*|topic\s*\d*|item\s*\d+|next (topic|item)|moving on to|let'?s move to|"
                      r"البند(\s+(الأول|الاول|الثاني|التاني|الثالث|التالت|الرابع|الخامس|الأخير|الاخير|التالي|\d+))?|"
                      r"الموضوع(\s+(الأول|الاول|الثاني|التاني|التالي|\d+))?|ننتقل إلى|منتقل ع)\s*[:\-–]?\s*(.+)$", re.IGNORECASE)
DUE_RX = re.compile(
    r"\b(by|before|until|no later than)\s+((next|this)\s+\w+|end of (the )?(week|month|quarter|year|q[1-4])|"
    r"(mon|tues|wednes|thurs|fri|satur|sun)day|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(st|nd|rd|th)?|"
    r"\d{4}-\d{2}-\d{2}|q[1-4])\b|\b(before|by) the end of (the )?(week|month|quarter|year)\b|\bin (\d+|one|two|three|four) (days?|weeks?|months?)\b|\bwithin\s+(\d+|one|two|three|four|six)\s+(days?|weeks?|months?)\b|\bnext (week|month|sprint)\b|"
    r"بحلول\s+\S+(\s+\S+)?|قبل نهاية\s+\S+|خلال\s+(\d+|أسبوع|أسبوعين|شهر|شهرين)(\s+\S+)?|"
    # Levantine / Lebanese: weekdays, Syriac month names (كانون الثاني, شباط, آذار ...), "next week", "tomorrow"
    r"(قبل|يوم|نهار)\s+(ال)?(اثنين|إثنين|تنين|ثلاثاء|تلاتا|أربعاء|اربعاء|أربعا|اربعا|خميس|جمعة|جمعه|سبت|أحد|احد)(\s+(الجاية|الجايي|الجاي|القادمة|القادم|المقبلة|المقبل))?|"
    r"(قبل|بحلول|أول|اول|آخر|اخر|نص|نصف|نهاية)\s+(شهر\s+)?(\d{1,2}\s+)?(كانون الثاني|كانون الأول|كانون الاول|شباط|آذار|اذار|نيسان|أيار|ايار|حزيران|تموز|آب|أيلول|ايلول|تشرين الأول|تشرين الاول|تشرين الثاني|تشرين التاني)|"
    r"(ال)?(أسبوع|اسبوع|شهر)\s+(الجاي|الجاية|القادم|المقبل)|(آخر|اخر|نهاية)\s+(ال)?(أسبوع|اسبوع|شهر)|بعد بكرا|بكرا|بكرة",
    re.IGNORECASE)
PRIORITY_ORDER = ["decision", "commitment", "action_item", "risk", "history", "idea", "question", "follow_up", "insight"]
P["history"] = _rx(r"\b(already|previously) (discussed|proposed|raised)\b", r"\bproposal from (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b",
                   r"\bwas (postponed|put on hold|rejected|cancelled|deferred)\b", r"\blast (month|quarter|year)\b.*\b(decided|discussed|agreed)\b",
                   r"سبق (أن )?(ناقشنا|نوقش)", r"تم تأجيل")


def _speaker_name(label: str | None) -> str | None:
    if not label:
        return None
    return re.sub(r"\s*\(.*?\)\s*", "", label).strip() or None


def _owner_from_text(sentence: str, participants: list[str]) -> str | None:
    for name in participants:
        first = name.split()[0]
        if re.search(rf"\b{re.escape(first)}\b\s*(will|to own|should|can|'ll|to take|is going to|سي|ست|رح|بدو|بدها|عليه|عليها)", sentence, re.I) or \
           re.search(rf"\b(assign(ed)? to|owner:?|owned by|lead:?)\s*{re.escape(first)}\b", sentence, re.I):
            return name
    return None


def _clean(s: str) -> str:
    s = re.sub(r"^(decision|action item|agreed|idea|risk|question|follow[- ]?up)\s*[:\-–]\s*", "", s.strip(), flags=re.I)
    return s.strip(" -–")


def rule_based_analyze(segments: list[Segment], meeting_title: str = "") -> AnalysisOutput:
    analysis = MeetingAnalysis()
    buckets: dict[str, list[AnalysisItem]] = {c: [] for c in CATEGORIES}
    participants = sorted({n for n in (_speaker_name(s.speaker) for s in segments) if n})
    topic_items: list[AnalysisItem] = []
    notes: list[str] = []

    for seg in segments:
        if seg_flagged(seg.text):
            notes.append(f"segment {seg.idx} skipped for extraction: suspected embedded instructions")
            continue
        tm = TOPIC_RX.match(strip_ar_marks(seg.text.strip()))
        if tm:
            topic_items.append(AnalysisItem(text=_clean(tm.group(tm.lastindex)), segments=[seg.idx],
                                            speaker=seg.speaker, confidence=0.9))
            continue
        for sent in split_sentences(seg.text):
            if len(sent) < 12:
                continue
            m_sent = strip_ar_marks(sent)  # matching only; the item keeps the original wording
            hits = [c for c in PRIORITY_ORDER if P[c].search(m_sent)]
            if not hits:
                continue
            cat = hits[0]
            # A first-person commitment that also contains a decision cue stays a decision + commitment
            spk = _speaker_name(seg.speaker)
            due = DUE_RX.search(m_sent)
            owner = spk if cat == "commitment" else _owner_from_text(m_sent, participants)
            conf = 0.55 + 0.1 * min(len(hits), 3) + (0.1 if seg.speaker else 0)
            item = AnalysisItem(text=_clean(sent), segments=[seg.idx], speaker=seg.speaker, owner_hint=owner,
                                due_hint=due.group(0).strip(" .،") if due else None, confidence=round(min(conf, 0.95), 2))
            key = {"decision": "decisions", "commitment": "commitments", "action_item": "action_items", "risk": "risks",
                   "question": "questions", "idea": "ideas", "follow_up": "follow_ups", "insight": "insights",
                   "history": "insights"}[cat]
            buckets[key].append(item)
            # secondary categories that carry distinct meaning
            if cat == "decision" and "commitment" in hits:
                buckets["commitments"].append(item.model_copy(update={"owner_hint": spk}))
            if cat in ("decision", "commitment") and "risk" in hits:
                buckets["risks"].append(item.model_copy(update={"confidence": 0.5}))
            if cat == "risk" and "follow_up" in hits:
                buckets["follow_ups"].append(item.model_copy())

    # de-duplicate near-identical items inside each bucket
    for k, items in buckets.items():
        kept: list[AnalysisItem] = []
        for it in items:
            if not any(jaccard(it.text, o.text) > 0.8 for o in kept):
                kept.append(it)
        buckets[k] = kept

    if not topic_items:  # derive topics from keyword clusters
        all_text = " ".join(s.text for s in segments)
        for kw in keywords(all_text, 5):
            segs = [s.idx for s in segments if kw in s.text.lower()][:5]
            if segs:
                topic_items.append(AnalysisItem(text=kw.capitalize(), segments=segs, confidence=0.4))
        notes.append("topics derived from keyword frequency (no explicit agenda markers)")
    buckets["topics"] = topic_items

    for k, v in buckets.items():
        setattr(analysis, k, v)
    lang = detect_language(" ".join(s.text for s in segments[:60]))
    analysis.executive_summary = extractive_summary(analysis, meeting_title, lang)
    return AnalysisOutput(analysis, "rule_based", "extractive_template", lang, notes)


def seg_flagged(text: str) -> bool:
    return any(f.severity == "high" for f in scan(text))


def extractive_summary(a: MeetingAnalysis, title: str, lang: str) -> str:
    topics = ", ".join(t.text for t in a.topics[:4]) or "-"
    decs = "; ".join(d.text.rstrip(".") for d in a.decisions[:3])
    if lang == "ar":
        s = (f"ناقش الاجتماع «{title}» المواضيع التالية: {topics}. "
             f"تم تأكيد {len(a.decisions)} قرارات" + (f"، أبرزها: {decs}." if decs else ".") +
             f" تم رصد {len(a.action_items)} بنود عمل و{len(a.commitments)} التزامات، "
             f"و{len(a.risks)} مخاطر و{len(a.questions)} أسئلة مفتوحة.")
    else:
        s = (f"The meeting \"{title}\" covered: {topics}. "
             f"{len(a.decisions)} decision(s) were confirmed" + (f", including: {decs}." if decs else ".") +
             f" {len(a.action_items)} action item(s) and {len(a.commitments)} explicit commitment(s) were captured; "
             f"{len(a.ideas)} idea(s) remain suggestions, with {len(a.risks)} risk(s) and {len(a.questions)} open question(s).")
    return s


def _segments_block(segments: list[Segment]) -> str:
    lines = []
    for s in segments:
        ts = sec_to_ts(s.start_sec)
        meta = " | ".join(x for x in [ts, f"Speaker: {s.speaker} (unverified)" if s.speaker else None,
                                       f"page {s.page}" if s.page else None] if x)
        lines.append(f"[S{s.idx}{' | ' + meta if meta else ''}] {s.text}")
    return wrap_untrusted("meeting_transcript", "\n".join(lines))


def validate_refs(a: MeetingAnalysis, valid_idx: set[int]) -> tuple[MeetingAnalysis, int]:
    """Drop citations to non-existent segments; drop items without any valid citation."""
    dropped = 0
    for c in CATEGORIES:
        kept = []
        for it in getattr(a, c):
            it.segments = [i for i in it.segments if i in valid_idx]
            if it.segments:
                kept.append(it)
            else:
                dropped += 1
        setattr(a, c, kept)
    return a, dropped


def analyze(segments: list[Segment], meeting_title: str, org_name: str, *, org_id: int | None = None,
            workflow_run_id: int | None = None, force_rule_based: bool = False) -> AnalysisOutput:
    text_len = sum(len(s.text) for s in segments)
    lang = detect_language(" ".join(s.text for s in segments[:60]))
    rt = llm.route("meeting_analysis", sensitive=True, language=lang, text_len=text_len, org_id=org_id,
                   workflow_run_id=workflow_run_id)
    if force_rule_based or rt.provider == "rule_based":
        out = rule_based_analyze(segments, meeting_title)
        out.notes.insert(0, rt.reason)
        return out
    safe_segments = [s for s in segments if not seg_flagged(s.text)]
    guard = llm_guard.review(safe_segments, rt, org_id=org_id, workflow_run_id=workflow_run_id)
    if guard.flagged:
        safe_segments = [s for s in safe_segments if s.idx not in guard.flagged]
    system = llm.load_prompt("system_prompt").replace("{org_name}", org_name)
    user = llm.load_prompt("meeting_analysis").format(
        language="Arabic" if lang == "ar" else "English", segments=_segments_block(safe_segments))
    last_err = ""
    for attempt in range(2):
        try:
            raw = llm.chat_json(rt, system, user + (f"\n\nYour previous output was invalid: {last_err}" if last_err else ""),
                                org_id=org_id, workflow_run_id=workflow_run_id, name="meeting_analysis")
            a = MeetingAnalysis.model_validate(raw)
            a, dropped = validate_refs(a, {s.idx for s in safe_segments})
            notes = [rt.reason] + guard.notes() + ([f"{dropped} item(s) dropped for missing/invalid citations"] if dropped else [])
            return AnalysisOutput(a, f"{rt.provider}:{rt.model}", "llm_abstractive", lang, notes)
        except (ValidationError, llm.LLMOutputInvalid) as e:
            last_err = str(e)[:300]
        except llm.LLMUnavailable:
            break
    out = rule_based_analyze([s for s in segments if s.idx not in guard.flagged], meeting_title)
    out.notes[0:0] = ["LLM output invalid or unavailable → deterministic fallback used"] + guard.notes()
    return out


def classify_statements(items: dict[str, list[AnalysisItem]], segments: list[Segment]) -> dict[int, str]:
    """Stage 5: decision & commitment classification. Returns {action_item index: statement_type}.
    An action item counts as 'decided' only if its segment (or an adjacent one) carries a decision or
    commitment cue — every other mentioned work item stays 'suggested'."""
    by_idx = {s.idx: s.text for s in segments}
    out = {}
    for i, it in enumerate(items.get("action_items", [])):
        decided = False
        for sidx in it.segments:
            ctx = " ".join(by_idx.get(j, "") for j in (sidx - 1, sidx, sidx + 1))
            if P["decision"].search(ctx) or P["commitment"].search(by_idx.get(sidx, "")):
                decided = True
        out[i] = "decided" if decided else "suggested"
    return out


def topic_counter(a: MeetingAnalysis) -> Counter:
    return Counter(t.text for t in a.topics)
