"""Parse natural-language due hints (EN/AR) relative to a meeting date. Returns None when unsure."""
from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
AR_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "مايو": 5, "يونيو": 6, "يوليو": 7,
             "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}
# Levantine (Syriac) month names used in Lebanon, Syria, Jordan, Palestine and Iraq. Two-word names first.
LEVANT_MONTHS = [("كانون الثاني", 1), ("كانون الأول", 12), ("كانون الاول", 12), ("تشرين الأول", 10),
                 ("تشرين الاول", 10), ("تشرين الثاني", 11), ("تشرين التاني", 11), ("شباط", 2), ("آذار", 3),
                 ("اذار", 3), ("نيسان", 4), ("أيار", 5), ("ايار", 5), ("حزيران", 6), ("تموز", 7), ("أيلول", 9),
                 ("ايلول", 9), ("آب", 8)]
AR_WEEKDAYS = {"اثنين": 0, "إثنين": 0, "تنين": 0, "ثلاثاء": 1, "تلاتا": 1, "أربعاء": 2, "اربعاء": 2, "أربعا": 2,
               "اربعا": 2, "خميس": 3, "جمعة": 4, "جمعه": 4, "سبت": 5, "أحد": 6, "احد": 6}
_NEXT_AR = re.compile(r"(الجاي|الجاية|الجايي|القادم|المقبل|القادمة|المقبلة)")
_AR_MARKS = re.compile(r"[\u064b-\u065f\u0670\u0640]")
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "six": 6, "أسبوع": 1, "أسبوعين": 2, "شهر": 1, "شهرين": 2}


def _end_of_month(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _end_of_quarter(d: date, q: int | None = None) -> date:
    q = q or (d.month - 1) // 3 + 1
    year = d.year
    if q < (d.month - 1) // 3 + 1:
        year += 1
    m = q * 3
    return _end_of_month(date(year, m, 1))


def next_business_day(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def parse_due(hint: str | None, ref: date) -> date | None:
    if not hint:
        return None
    h = hint.lower().strip(" .،")
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", h)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})", h)
    if m:
        mon, day = MONTHS.index(m.group(1)) + 1, int(m.group(2))
        y = ref.year + (1 if mon < ref.month or (mon == ref.month and day < ref.day) else 0)
        try:
            return date(y, mon, day)
        except ValueError:
            return None
    for i, wd in enumerate(WEEKDAYS):
        if wd in h:
            delta = (i - ref.weekday()) % 7 or 7
            if "next" in h:
                delta += 7 if delta < 3 else 0
            return ref + timedelta(days=delta)
    m = re.search(r"\b(?:within|in)\s+(\d+|one|two|three|four|six)\s+(day|week|month)", h)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUM[m.group(1)]
        return ref + timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m.group(2)])
    m = re.search(r"\bq([1-4])\b", h)
    if m:
        return _end_of_quarter(ref, int(m.group(1)))
    if "end of" in h:
        if "week" in h:
            return ref + timedelta(days=(4 - ref.weekday()) % 7 or 7)
        if "month" in h:
            return _end_of_month(ref)
        if "quarter" in h:
            return _end_of_quarter(ref)
        if "year" in h:
            return date(ref.year, 12, 31)
    if "next week" in h:
        return ref + timedelta(days=7)
    if "next month" in h:
        return _end_of_month(_end_of_month(ref) + timedelta(days=1))
    if "next sprint" in h:
        return ref + timedelta(days=14)
    # Arabic (marks stripped, Arabic-Indic digits work with int())
    hint = _AR_MARKS.sub("", hint)
    if "بعد بكرا" in hint or "بعد بكرة" in hint:
        return ref + timedelta(days=2)
    if re.search(r"بكرا|بكرة|غدا|غداً", hint):
        return ref + timedelta(days=1)
    for name, wd in AR_WEEKDAYS.items():
        if re.search(rf"(^|\s|ال){name}(\s|$)", hint):
            delta = (wd - ref.weekday()) % 7 or 7
            if _NEXT_AR.search(hint) and delta < 3:
                delta += 7
            return ref + timedelta(days=delta)
    for name, mon in LEVANT_MONTHS + list(AR_MONTHS.items()):
        if name in hint:
            y = ref.year + (1 if mon < ref.month else 0)
            dm = re.search(r"(\d{1,2})\s*" + name, hint)
            if dm:
                try:
                    return date(y, mon, int(dm.group(1)))
                except ValueError:
                    return None
            if re.search(r"(آخر|اخر|نهاية)", hint):
                return _end_of_month(date(y, mon, 1))
            if re.search(r"(نص|نصف)", hint):
                return date(y, mon, 15)
            if re.search(r"(أول|اول)", hint):
                return date(y, mon, 1)
            return date(y, mon, 1) + timedelta(days=14)
    if re.search(r"(أسبوع|اسبوع)", hint) and _NEXT_AR.search(hint):
        return ref + timedelta(days=7)
    if re.search(r"(آخر|اخر|نهاية)\s+(ال)?(أسبوع|اسبوع)", hint):
        return ref + timedelta(days=(4 - ref.weekday()) % 7 or 7)
    if re.search(r"شهر", hint) and _NEXT_AR.search(hint):
        return _end_of_month(_end_of_month(ref) + timedelta(days=1))
    if re.search(r"(آخر|اخر|نهاية)\s+(ال)?شهر", hint):
        return _end_of_month(ref)
    for name, mon in AR_MONTHS.items():
        if name in hint:
            y = ref.year + (1 if mon < ref.month else 0)
            d0 = date(y, mon, 1)
            dm = re.search(r"(\d{1,2})\s*" + name, hint)
            if dm:
                return date(y, mon, int(dm.group(1)))
            return _end_of_month(d0) if "نهاية" in hint else d0 + timedelta(days=14)
    m = re.search(r"خلال\s+(\d+|أسبوعين|أسبوع|شهرين|شهر)\s*(يوم|أيام|أسابيع|أسبوع|شهر|أشهر)?", hint)
    if m:
        tok = m.group(1)
        if tok.isdigit():
            unit = m.group(2) or "أيام"
            mult = 7 if "أسب" in unit else 30 if "شهر" in unit or "أشهر" in unit else 1
            return ref + timedelta(days=int(tok) * mult)
        return ref + timedelta(days=NUM[tok] * (7 if "أسبوع" in tok else 30))
    if "الربع الأول" in hint:
        return _end_of_quarter(ref, 1)
    return None
