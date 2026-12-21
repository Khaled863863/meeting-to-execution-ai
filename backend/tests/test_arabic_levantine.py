"""Lebanese / Levantine Arabic in the deterministic analyzer and due-date parser: harakat and tatweel do not
break matching, dialect cues are recognised, Syriac month names and Arabic weekdays become dates."""
import datetime
from pathlib import Path

import pytest

from app.ai.analyzer import rule_based_analyze
from app.ai.textutil import strip_ar_marks
from app.ingestion import parse_transcript
from app.planning.dates import parse_due

MUNICIPALITY = (Path(__file__).resolve().parents[2] / "demo-data" / "municipality_meeting_lebanese.txt").read_text(encoding="utf-8")
# Written after the cues were added, as a check that they generalise beyond the demo file.
CAMPAIGN = """منى: قرّرنا نطلّع الحملة بنص شباط بدل أول الشهر.
جاد: تمام، أنا بجهّز الصور والفيديوهات قبل الخميس الجاي.
منى: لازم حدا يحكي مع المطبعة عن الفلايرز.
رامي: أنا بتكفّل بالمطبعة.
جاد: بس المشكلة إنو المصوّر ممكن يتأخّر إذا ما دفعنالو العربون.
رامي: ليش ما منجرّب نعمل ريلز قصيرة بدل الفيديو الطويل؟
منى: ما حدّدنا لسّا الميزانية النهائية للإعلانات.
منى: منرجع منشوف الأرقام الأسبوع الجاي."""

CATS = ["decisions", "commitments", "action_items", "risks", "ideas", "questions", "follow_ups"]


def counts(text):
    a = rule_based_analyze(parse_transcript(text), "اجتماع").analysis
    return a, {c: len(getattr(a, c)) for c in CATS}


def test_municipality_meeting_is_fully_extracted():
    a, n = counts(MUNICIPALITY)
    assert n == {"decisions": 1, "commitments": 2, "action_items": 1, "risks": 1, "ideas": 1, "questions": 1,
                 "follow_ups": 1}
    assert a.topics[0].text.startswith("صيانة شبكة المياه")
    assert {c.owner_hint for c in a.commitments} == {"سامر", "ريم"}
    assert a.action_items[0].due_hint == "قبل 15 آذار"            # Arabic-Indic digits normalised
    assert a.commitments[0].due_hint == "قبل الجمعة الجاية"
    assert len(a.insights) == 1                                    # ٤٠٪ counts as a figure


def test_unseen_lebanese_meeting():
    a, n = counts(CAMPAIGN)
    assert all(n[c] >= 1 for c in CATS), n
    assert a.decisions[0].due_hint == "نص شباط"
    assert {c.owner_hint for c in a.commitments} == {"جاد", "رامي"}


def test_items_keep_the_original_wording():
    a, _ = counts(MUNICIPALITY)
    assert "اتّفقنا" in a.decisions[0].text  # shadda kept in what people see; stripped only for matching


def test_strip_marks():
    assert strip_ar_marks("قَرَّرْنا ٤٠٪ تـجـاهـل") == "قررنا 40% تجاهل"


REF = datetime.date(2027, 1, 10)  # a Sunday


@pytest.mark.parametrize("hint,expected", [
    ("قبل الجمعة الجاية", datetime.date(2027, 1, 15)),
    ("يوم التلاتا", datetime.date(2027, 1, 12)),
    ("قبل ١٥ آذار", datetime.date(2027, 3, 15)),
    ("أول شهر شباط", datetime.date(2027, 2, 1)),
    ("نهاية شباط", datetime.date(2027, 2, 28)),
    ("نص نيسان", datetime.date(2027, 4, 15)),
    ("15 تشرين الثاني", datetime.date(2027, 11, 15)),
    ("آخر كانون الأول", datetime.date(2027, 12, 31)),
    ("الأسبوع الجاي", datetime.date(2027, 1, 17)),
    ("بكرا", datetime.date(2027, 1, 11)),
    ("بعد بكرا", datetime.date(2027, 1, 12)),
    ("بحلول 20 مارس", datetime.date(2027, 3, 20)),  # MSA month names still work
])
def test_levantine_due_dates(hint, expected):
    assert parse_due(hint, REF) == expected


def test_lebanese_meeting_runs_through_the_whole_pipeline(client_for):
    from tests.conftest import create_processed_meeting
    organizer = client_for("organizer@nahda.example")
    mid = create_processed_meeting(organizer, title="اجتماع البلدية", transcript=MUNICIPALITY)
    detail = organizer.get(f"/api/meetings/{mid}").json()
    assert detail["run"]["status"] in ("awaiting_approval", "completed_no_plan"), detail["run"]
    cats = {i["category"] for i in detail["items"]}
    assert {"decision", "commitment", "action_item", "risk", "idea", "question"} <= cats
    assert detail["analysis"]["language"] == "ar"
    assert all(i["source_refs"] for i in detail["items"])
