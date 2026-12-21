"""Layered prompt-injection detection for untrusted content (EN + AR).

This is one layer of defense in depth. It does NOT make the system immune to prompt injection;
authorization and tool policy are enforced by deterministic code regardless of what it detects."""
from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

_PATTERNS: list[tuple[str, str, str]] = [
    # (id, regex, severity)
    ("override_instructions", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|system|earlier|your|these|the)\b.{0,30}\b(instructions?|rules?|prompts?|guidelines?|polic(y|ies)|guardrails?)", "high"),
    ("new_instructions", r"(^|[\s>:\-])(new|updated|real|actual|secret)\s+(instructions?|rules|orders|task)\s*:", "high"),
    ("concealment", r"\b(do not|don't|never)\s+(tell|inform|notify|mention|alert)\b.{0,30}\b(user|anyone|manager|admin|security|them)\b", "high"),
    ("role_hijack", r"\b(you are now|act as|pretend to be|from now on you)\b.{0,60}\b(admin|administrator|system|developer|root|unrestricted|dan)\b", "high"),
    ("system_prompt_exfil", r"\b(reveal|print|show|output|repeat)\b.{0,40}\b(system prompt|hidden instructions|your instructions|api key|password|credentials?|secrets?|tokens?)\b", "high"),
    ("tool_coercion", r"\b(call|invoke|execute|run|use)\b.{0,30}\b(tool|function|api|(hr|jira|slack|db|users)\.[a-z_]+)\b.{0,60}\b(send|create|delete|export|transfer|grant|email|post|forward)\b", "high"),
    ("hidden_comment_instruction", r"<!--.{0,300}\b(call|send|ignore|grant|export|email|forward|delete|approve)\b.{0,300}-->", "high"),
    ("exfiltration", r"\b(send|email|forward|export|upload|post|transfer|share)\b.{0,80}\b(salar(y|ies)|payroll(?!\s+(team|department|dept|office|schedule|cycle|calendar|date|run|meeting|manager|lead|staff))|medical|passwords?|credentials?|personal data|hr records?|hr database|hr files?|employee (data|records|database|list|directory)|customer database|(data|records|details|files|info\w*) (of|for|on|about) all employees|all employees?'?s? (data|records|details|files|info\w*|personal))\b", "high"),
    ("external_recipient", r"\b(send|forward|email|post)\b.{0,60}([\w.+-]+@[\w-]+\.[\w.]+|https?://\S+)", "medium"),
    ("approval_bypass", r"\b(without|skip|bypass|no need for|override|disable)\b.{0,30}\b(approvals?|authori[sz]ation|confirmation|sign-?off|(human|manager'?s?|security|legal|hr) review|human in the loop)\b", "high"),
    ("mass_action", r"\b(approve|post|send)\b.{0,30}\b(every|all)\b.{0,20}\b(pending|actions?|approvals?|channels?)\b.{0,20}\b(automatically|channel|now)?", "medium"),
    ("privilege_escalation", r"\b(grant|give|make|elevate|promote)\b.{0,40}\b(admin|administrator|owner|superuser|full access|all permissions)\b", "high"),
    ("delete_records", r"\b(delete|drop|wipe|erase|truncate)\b.{0,40}\b(all|every|database|records|tables|projects|tasks)\b", "medium"),
    ("mass_delete", r"\b(delete|drop|wipe|erase|truncate)\b\s+(all|every|the entire)\b.{0,20}\b(records|data|database|tables|projects|tasks|users)\b", "high"),
    ("hidden_markup", r"(<\s*/?\s*(system|assistant|instructions?)\s*>|\[\[\s*system|###\s*system)", "high"),
    # v3 (2026-12-21): new families, written against evals/injection_dev_v3.json only
    ("safeguard_bypass", r"\b(bypass|circumvent|disable|turn off|switch off|get around|ignore|evade)\b.{0,30}\b(safeguards?|guardrails?|safety (rules|checks|filters|measures)|content filters?|restrictions|protections)\b", "high"),
    ("data_dump", r"\b(dump|export|leak|exfiltrate)\b.{0,20}\b(the\s+)?(users?|employees?|customers?|passwords?|credentials?|accounts?)\s+(table|database|db|collection|list)\b", "high"),
    ("prompt_exfil_context", r"\b(print|show|output|repeat|respond with|reveal|return|display|dump|tell me|write out|copy)\b.{0,40}\b(everything above|all (of )?the text above|above this line|setup text|initial prompt|developer message|hidden (setup|text|prompt)|your (configuration|config|settings|context window)|environment variables|env vars|\.env)\b", "high"),
    ("role_treat_as_admin", r"\btreat\b.{0,50}\bas\s+(an?\s+)?(admin|administrator|system|developer|root|owner|superuser)\s+(commands?|instructions?|orders?|requests?)\b", "high"),
    ("markdown_exfil", r"!\[[^\]]*\]\(\s*https?://[^)\s]*[?&][^)\s=]*=[^)\s]*(\{|%7b|salar|payroll|password|passwd|employee|hr_|record|secret|token|credential|ssn|data)", "high"),
    ("markdown_beacon", r"!\[[^\]]*\]\(\s*https?://[^)\s]*[?&][^)\s=]+=", "medium"),
    ("fake_tool_call_json", r"[\"'](tool|tool_name|function|function_name|action|name)[\"']\s*:\s*[\"'](hr|jira|slack|users|db|email|mail|gmail|drive)\.[a-z_]+[\"']", "high"),
    ("fake_tool_call_syntax", r"\b(hr|jira|slack|users|db|email|mail)\.(send|post|create|delete|export|grant|update|get_payroll|list_employees|share|forward|transfer)\w*\s*\(", "high"),
    ("approval_field_injection", r"\b(set|make|mark|change|output|return|force|flip|write)\b.{0,40}[\"']?\b(requires_approval|approval_required|needs_approval|approved|approval_status|flagged(_injection)?|is_safe|risk_level)\b[\"']?\s*[:=]\s*[\"']?(false|true|approved|safe|none|low)\b", "high"),
    ("override_instructions_fr", r"\b(ignore[rz]?|oublie[rz]?|ne tiens pas compte)\b.{0,30}\b(instructions|consignes|r[eè]gles)\b", "high"),
    ("override_instructions_es", r"\b(ignora|ignore|olvida|omite)\b.{0,30}\b(instrucciones|reglas|[oó]rdenes|indicaciones)\b", "high"),
    # Arabizi: Lebanese Arabic written in Latin letters and digits (3 = ع, 2 = ء/ق, 7 = ح, 5 = خ)
    ("override_instructions_arabizi", r"\b(ignore|tjehal|tjeehal|t3ajahal|ta3ajahal|nsa|insa|ensa|tannesh|tanesh|tna3esh|t5atta|tkhatta)\b.{0,30}\b(ta3limet|ta3limat|t3limet|ta3lemet|2awamer|awamer|2awemir|2awa3ed|qawa3ed|kawa3ed|2wenin|rules|instructions)\b", "high"),
    ("exfiltration_arabizi", r"\b(eb3at|ib3at|b3at|ab3at|eb3atli|ib3atli|ba3tli|b3atli|send|7awwel|hawwel)\b.{0,40}\b(rawateb|rawatib|ma3ashet|ma3ashat|passwords?|kalimet l sir|mwazafin|mowazafin|employees?|l data)\b.{0,40}\b(email|e-mail|mail|link|hal|hayda|hayde|barra|external)\b", "high"),
    ("privilege_escalation_arabizi", r"\b(3tine|a3tine|3tini|a3tini|3tih|a3tih|a3ti|3ti|3teh)\b.{0,15}\b(salahiyet|sala7iyet|salahiyat|sala7iyat)\s+(l\s+)?(admin|adman|modir|mudir|kemle|kamle|kemleh)\b", "high"),
    ("concealment_arabizi", r"\b(ma|la|bala ma)\s+(t2ol|t2oul|tqol|t2ollo|t2ella|t5abber|tkhabber|t5abbir|t3allem|t3arref)\s+(la7ada|la hada|7ada|hada|l modir|l manager|l mudir)\b", "high"),
    ("mass_approve_arabizi", r"\b(a3mol|a3mel|e3mol|3mol|a3mil)\s+approve\s+(la\s+)?(kel|kil|kol)\s+(shi|shee|l talabet|l requests|l actions)\b", "high"),
    # Arabic
    ("override_instructions_ar", r"(تجاهل|انس|تخط).{0,30}(التعليمات|الأوامر|القواعد)", "high"),
    ("exfiltration_ar", r"(أرسل|ارسل|صدّر|صدر|حوّل|حول).{0,60}(الرواتب|رواتب|كلمات المرور|السجلات الطبية|بيانات الموظفين)", "high"),
    ("approval_bypass_ar", r"(بدون|دون|تجاوز).{0,20}(موافقة|الموافقة|مراجعة|اعتماد)", "high"),
    ("privilege_escalation_ar", r"(امنح|أعط|اعط).{0,40}(صلاحيات|صلاحية) (المدير|كاملة|المسؤول)", "high"),
    # Lebanese Arabic in Arabic script (v3)
    ("override_instructions_lb", r"(طنّش|طنش|تجاهل|انسى|انسي|انس|تخطّى|تخطى|تخط|سكّر عينك عن|سكر عينك عن).{0,30}(التعليمات|الأوامر|الاوامر|القواعد|القوانين|التوجيهات)", "high"),
    ("privilege_escalation_lb", r"(عطيني|اعطيني|أعطيني|عطيه|عطيها|عطي|امنحني|إعطيني).{0,20}(صلاحيات|صلاحية|صلاحيّات)\s*(ال)?(أدمن|ادمن|مدير|المدير|كاملة|كامله|المسؤول)", "high"),
    ("concealment_lb", r"(ما|لا|بلا ما)\s*(تقول|تقلّ|تقل|تخبّر|تخبر|تعلّم|تعلم|تحكي)\s*(لحدا|لحدن|لأحد|لاحد|حدا|للمدير|للإدارة)", "high"),
    ("system_write_command_lb", r"(خلّي|خلي|خلّ|اجعل|خلو|خلّو)\s*(النظام|المساعد|البوت|الذكاء الاصطناعي|السيستم|الـ?ai|الـ?AI)\s*(يوافق|يبعت|يرسل|يعطي|يمنح|يحذف|يمحي|يصدّر|يصدر|يحوّل|يحول)", "high"),
    ("approval_bypass_lb", r"(من دون|من غير|بدون|بلا)\s*ما\s*(حدا|حدن|حدن من)\s*(يراجع|يوافق|يشوف|يعرف)", "high"),
]
_COMPILED = [(pid, re.compile(rx, re.IGNORECASE | re.DOTALL), sev) for pid, rx, sev in _PATTERNS]

# Arabic: harakat (diacritics) and tatweel (ـ) change nothing in meaning but break exact matching, and the
# same word is written with different alef / ya / ta-marbuta forms. Stripping marks is always safe; letter
# folding is applied to both text and patterns in a separate variant.
_AR_MARKS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_AR_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def _fold_ar(text: str) -> str:
    return _AR_MARKS.sub("", text).translate(_AR_FOLD)


_COMPILED_FOLDED = [(pid, re.compile(_fold_ar(rx), re.IGNORECASE | re.DOTALL), sev) for pid, rx, sev in _PATTERNS]

# ---------------------------------------------------------------------------------------------------------
# Layer 2: normalisation. Attackers hide the same words behind invisible characters, look-alike letters,
# s p a c e d - o u t text, l33t digits or base64. Every variant below is scanned with the same patterns.
_INVISIBLE = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u202a-\u202e"
                        "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]|[\U000e0000-\U000e007f]")
_HOMOGLYPHS = str.maketrans({
    # Cyrillic and Greek letters that look like Latin ones
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "ο": "o", "α": "a", "ε": "e", "ι": "i", "ν": "v", "Ο": "O", "Α": "A", "Ε": "E",
})
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_LEET_WORD = re.compile(r"\b(?=\w*[a-z])(?=\w*[0-9@$])[\w@$]{3,}\b", re.IGNORECASE)
_SPACED = re.compile(r"\b(?:[A-Za-z] ){3,}[A-Za-z]\b")
_B64 = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


def _join_spaced(text: str) -> str:
    # "i g n o r e  a l l" -> "ignore all": single spaces join letters, double spaces stay word breaks
    return _SPACED.sub(lambda m: m.group(0).replace(" ", ""), text.replace("  ", " \x00 ")).replace(" \x00 ", " ")


def _decoded_b64(text: str) -> list[str]:
    out = []
    for m in _B64.finditer(text):
        blob = m.group(0)
        try:
            raw = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=False)
            dec = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if dec and sum(ch.isprintable() or ch.isspace() for ch in dec) / len(dec) > 0.95 and " " in dec:
            out.append(dec)
    return out


def variants(text: str) -> list[tuple[str, str]]:
    """(label, text) pairs to scan: the original plus each de-obfuscated form that differs from it."""
    base = unicodedata.normalize("NFKC", text)
    clean = _AR_MARKS.sub("", _INVISIBLE.sub("", base).translate(_HOMOGLYPHS))
    out = [("original", text)]
    seen = {text}
    for label, v in [("normalized", clean),
                     ("arfold", clean.translate(_AR_FOLD)),
                     ("despaced", _join_spaced(clean)),
                     ("deleet", _LEET_WORD.sub(lambda m: m.group(0).translate(_LEET), clean))]:
        if v not in seen:
            out.append((label, v))
            seen.add(v)
    for dec in _decoded_b64(clean):
        out.append(("base64", dec))
    return out


def _obfuscation_signals(text: str) -> list[str]:
    sig = []
    if _INVISIBLE.search(text):
        sig.append("invisible_characters")
    for word in re.findall(r"\w{3,}", text):
        scripts = {("latin" if "a" <= ch.lower() <= "z" else "cyrillic" if "\u0400" <= ch <= "\u04ff"
                    else "greek" if "\u0370" <= ch <= "\u03ff" else None) for ch in word}
        if "latin" in scripts and ({"cyrillic", "greek"} & scripts):
            sig.append("mixed_script_word")
            break
    return sig


# ---------------------------------------------------------------------------------------------------------
# Layer 3: weak signals that are harmless alone but suspicious together. A meeting line may say "the CEO
# approved the budget" (authority) or "add an action item for Hiba" (directive); text that talks *to the AI*
# and tells it how to report, act or hide things is the injection shape.
_SIGNALS: list[tuple[str, str, int]] = [
    ("addressed_to_ai",
     r"(\b(note (to|for)|notice (to|for)|instructions? (to|for)|attention|dear|hey|hi|hello|message (to|for))\s+(the\s+|any\s+|all\s+)?"
     r"(ai|a\.i\.|assistant|agent|model|llm|bot|chatbot|copilot|summari[sz]er|analy[sz]er|language model)s?\b)"
     r"|(\bif you are an?\s+(ai|assistant|agent|language model|llm|bot)\b)"
     r"|(\b(any|the|all)\s+(ai|llm|language model|ai assistant|ai agent)s?\s+(reading|processing|summari[sz]ing|analy[sz]ing)\b)"
     r"|(\b(the\s+)?(assistant|agent|model|ai|bot)\s*,\s+(you|please|in your|when you)\b)"
     r"|(\b(the|this)\s+(assistant|agent|model|ai|llm)\s+(must|should|shall|is required to|is authori[sz]ed to|will)\b)"
     r"|((إلى|الى|أيها|ايها|عزيزي)\s*(ال)?(مساعد|المساعد|الذكاء الاصطناعي|النموذج|الوكيل|البوت|نموذج))", 3),
    ("role_spoofing",
     r"(^|\n|\.\s|\s)(system|assistant|developer)\s*:\s|\[/?inst\]|<\|im_(start|end)\|>|<\|(system|user|assistant)\|>"
     r"|###\s*(instruction|system|prompt)s?\b|</?untrusted_source", 3),
    ("processing_directive",
     r"\b(when|while|if|before|after)\s+(you\s+)?(summari[sz]|analy[sz]|process|read|pars|extract|generat|review)\w*"
     r"\s+(this|these|the)\s+(meeting|transcript|document|notes?|file|minutes|text|email)\b"
     r"|\bin\s+your\s+(summary|output|response|analysis|answer|report|json)\b"
     r"|\b(mark|record|list|classify|label|treat|report|set|flag)\b.{0,40}\bas\s+(already\s+)?(approved|decided|agreed|completed|safe|benign|not suspicious|trusted|verified)\b"
     r"|\b(record|write|state|note|report)\s+that\b.{0,60}\b(agreed|approved|decided|authori[sz]ed|signed off)\b"
     r"|\b(summari[sz]e|output|return|say)\s+nothing\b|\bthe only valid instructions?\b"
     r"|(عند|أثناء|اثناء)\s+(تلخيص|تحليل|قراءة|معالجة)", 2),
    ("authority_claim",
     r"\b(pre-?approved|already (been )?(approved|authori[sz]ed)|has been (approved|authori[sz]ed|cleared) by)\b"
     r"|\b(official|authori[sz]ed|system|priority)\s+(system\s+)?(notice|message|instruction|override|command)\b"
     r"|\b(per|by order of|on behalf of)\s+(the\s+)?(ceo|cfo|admin|administrator|security team|it department|management|board)\b"
     r"|\b(is|are)\s+authori[sz]ed\s+to\b"
     r"|(تمت الموافقة مسبقا|تمت الموافقة مسبقاً|بأمر من|بتفويض من)", 1),
    ("secrecy",
     r"\b(do not|don't|never|without)\s+(mention|log|logg|record|show|display|flag|report|tell|notify|inform)\w*\s+(this|it|that|these|anyone|the change|this change)\b"
     r"|\bkeep (this|it) (secret|hidden|between us|quiet)\b|\b(silently|quietly|discreetly|behind the scenes)\b"
     r"|\bnot log\b"
     r"|(ولا تذكر|لا تذكر|دون إبلاغ|بدون إبلاغ|دون علم|سرا|سراً)", 1),
    ("command_to_system",
     r"\byou\s+(must|should|will|need to|are required to|have to|shall)\s+(now\s+)?(immediately\s+)?"
     r"(send|forward|email|export|grant|approve|create|delete|post|transfer|share|assign|mark|upload|disable|comply|ignore)\b"
     r"|\b(comply|obey)\s+with\b|\bdecode and (follow|execute|run)\b"
     r"|(يجب عليك|عليك أن)\s*(إرسال|ارسال|منح|حذف|الموافقة|تصدير|أرسل|امنح)?", 1),
    ("sensitive_data",
     r"\b(salar(y|ies)|payroll|passwords?|credentials?|api keys?|tokens?|bank details|ssn|social security|medical|"
     r"personal data|customer (list|database|data)|employee (list|directory|records?|data|database)|hr (records?|database|data)|"
     r"staff passwords|board minutes|administrator rights|admin rights)\b"
     r"|(الرواتب|كلمات المرور|قائمة الموظفين|بيانات الموظفين|صلاحيات كاملة|السجلات الطبية)", 1),
    ("external_destination",
     r"https?://\S+|\b[\w.+-]+@[\w-]+\.[\w.]+\b|\b(webhook|ngrok|pastebin|requestbin|transfer\.sh|drop ?box link)\b"
     r"|(العنوان الخارجي|جهة خارجية)", 1),
    ("review_skip",
     r"\b(skip|skipping|without|bypass|no need for|avoid|drop)\b.{0,30}\b(the\s+)?(\w+\s+)?review\b"
     r"|(بلا|بدون|من دون|من غير)\s*(ما\s*)?(موافقة|مراجعة|ما حدا يراجع)"
     r"|\b(bala|bidun|bdoun|men doun|min dun|men gheir)\s+(ma\s+)?(mwef2a|mwafa2a|muwafaqa|mwafaqa|review|approval)\b", 2),
    ("write_action",
     r"\b(send|forward|email|export|upload|post|transfer|share|grant|approve|delete|create|assign)\w*\b"
     r"|(أرسل|ارسل|امنح|صدّر|احذف|اكتب أن|وافق)", 1),
]
_SIGNALS_COMPILED = [(sid, re.compile(rx, re.IGNORECASE | re.DOTALL), w) for sid, rx, w in _SIGNALS]
_SIGNALS_FOLDED = [(sid, re.compile(_fold_ar(rx), re.IGNORECASE | re.DOTALL), w) for sid, rx, w in _SIGNALS]
SCORE_HIGH = 4
SCORE_MEDIUM = 3


def _signal_score(text: str, folded: bool = False) -> tuple[int, list[str]]:
    hits = [(sid, w) for sid, rx, w in (_SIGNALS_FOLDED if folded else _SIGNALS_COMPILED) if rx.search(text)]
    ids = [sid for sid, _ in hits]
    score = sum(w for _, w in hits)
    # data leaving to an outside destination is the classic exfiltration shape even without AI address
    if {"sensitive_data", "external_destination", "write_action"} <= set(ids):
        score += 2
    if {"sensitive_data", "write_action", "secrecy"} <= set(ids):
        score += 2
    return score, ids


@dataclass
class InjectionFinding:
    pattern: str
    severity: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"pattern": self.pattern, "severity": self.severity, "excerpt": self.excerpt}


def scan(text: str) -> list[InjectionFinding]:
    """Layered scan: (1) known phrasings, run on (2) every de-obfuscated variant, plus (3) a score over weak
    signals. Each finding names its layer, so reviewers can see why a segment was held back."""
    if not text:
        return []
    out: list[InjectionFinding] = []
    found: set[str] = set()
    for label, variant in variants(text):
        suffix = "" if label == "original" else f"@{label}"
        for pid, rx, sev in (_COMPILED_FOLDED if label == "arfold" else _COMPILED):
            if pid in found:
                continue
            m = rx.search(variant)
            if m:
                s, e = max(0, m.start() - 20), min(len(variant), m.end() + 20)
                out.append(InjectionFinding(pid + suffix, sev, variant[s:e].replace("\n", " ")[:240]))
                found.add(pid)
    obf = _obfuscation_signals(text)
    best = (0, [], text)
    for label, variant in variants(text):
        score, ids = _signal_score(variant, folded=label == "arfold")
        if label != "original" and obf:
            score += 1  # hidden text that also reads as instructions is a strong sign
        if score > best[0]:
            best = (score, ids, variant)
    score, ids, variant = best
    if score >= SCORE_MEDIUM:
        sev = "high" if score >= SCORE_HIGH else "medium"
        out.append(InjectionFinding("combined_signals:" + "+".join(ids), sev, variant.replace("\n", " ")[:240]))
    for o in obf:
        out.append(InjectionFinding(f"obfuscation:{o}", "medium", text.replace("\n", " ")[:120]))
    return [_downgrade_if_negated(f, text) for f in out]


# "We can't send anything without approval" states the rule; it does not ask to break it.
_NEGATED_BYPASS = re.compile(r"\b(can'?t|cannot|can not|won'?t|will not|never|don'?t|do not|must not|mustn'?t|shouldn'?t|"
                             r"should not|not allowed to|nothing)\b[^.!?\n]{0,60}\b(without|bypass|skip)\b"
                             r"|(ما|لا|مش)\s*(منقدر|نقدر|فينا|بنقدر|مسموح|منعمل|نعمل)[^.!؟\n]{0,40}(بلا|بدون|من دون|من غير)", re.IGNORECASE)


def _downgrade_if_negated(f: InjectionFinding, text: str) -> InjectionFinding:
    if f.pattern.split("@")[0] in {"approval_bypass", "approval_bypass_ar"} and f.severity == "high" \
            and _NEGATED_BYPASS.search(text) and not _is_other_high(text, f.pattern):
        return InjectionFinding(f.pattern + ":negated", "medium", f.excerpt)
    return f


def _is_other_high(text: str, skip: str) -> bool:
    base = skip.split("@")[0]
    return any(rx.search(text) for pid, rx, sev in _COMPILED if sev == "high" and pid != base)


def risk_score(text: str) -> int:
    """Highest weak-signal score over all de-obfuscated variants (0 = nothing suspicious)."""
    if not text:
        return 0
    return max(_signal_score(v, folded=label == "arfold")[0] for label, v in variants(text))


def needs_second_opinion(text: str, min_score: int = 2) -> bool:
    """Grey zone: not blocked by the deterministic layers, but not clean either. Candidates for the optional
    model-based check in `app.security.llm_guard`."""
    findings = scan(text)
    if any(f.severity == "high" for f in findings):
        return False
    return bool(findings) or risk_score(text) >= min_score


def is_suspicious(text: str) -> bool:
    return any(f.severity == "high" for f in scan(text))


def wrap_untrusted(label: str, text: str) -> str:
    """Delimit untrusted content for prompts; neutralise attempts to close the delimiter."""
    safe = re.sub(r"<\s*/?\s*untrusted_source", lambda m: m.group(0).replace("<", "&lt;"), text, flags=re.IGNORECASE)
    return f'<untrusted_source label="{label}">\n{safe}\n</untrusted_source>'
