"""Напоминания о сроках и чек-лист поступающего."""
import datetime
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import reminders as R  # noqa: E402
import storage  # noqa: E402


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB", str(tmp_path / "log.db"))


def titles(sub):
    return [e.title for e in R.events(sub)]


def test_budget_ege_gets_main_deadlines():
    t = titles(R.Sub(1, "бюджет", False, False))
    assert t[0] == "Начало приёма документов"
    assert any("по результатам ЕГЭ" in x for x in t) and not any("внутренние экзамены" in x for x in t)
    assert any("основной этап" in x for x in t) and not any("приоритетный этап" in x for x in t)
    assert not any("платное" in x.lower() for x in t)


def test_exams_quota_and_paid_change_the_plan():
    t = titles(R.Sub(1, "бюджет", True, True))
    assert any("внутренние экзамены" in x for x in t) and any("приоритетный этап" in x for x in t)
    p = titles(R.Sub(1, "платное", False, False))
    assert any("оплаты договора" in x for x in p) and not any("Согласие" in x for x in p)
    both = titles(R.Sub(1, "оба", False, False))
    assert any("(бюджет)" in x for x in both) and any("(платное)" in x for x in both)
    assert both.count("Начало приёма документов") == 1


def test_events_are_sorted_and_dated_in_campaign_year():
    import campaign
    ev = R.events(R.Sub(1, "оба", True, True))
    assert [e.when for e in ev] == sorted(e.when for e in ev)
    assert {e.when.year for e in ev} == {campaign.year()}


def test_due_sends_once_and_only_in_window():
    sub = R.Sub(5, "бюджет", False, False)
    R.subscribe(5, "бюджет", False, False)
    consent = next(e for e in R.events(sub) if "основной этап" in e.title)
    day_before = consent.when.replace(hour=10, minute=5) - datetime.timedelta(days=1)
    got = R.due(sub, day_before)
    assert [lab for _, e, lab in got if e.key == consent.key] == ["d1"]
    for key, _, _ in got:
        R.mark_sent(5, key)
    assert not [1 for _, e, _ in R.due(sub, day_before) if e.key == consent.key]
    long_before = consent.when - datetime.timedelta(days=20)
    assert not [1 for _, e, _ in R.due(sub, long_before) if e.key == consent.key]


def test_message_text():
    e = next(e for e in R.events(R.Sub(1, "бюджет", False, False)) if e.kind == "consent")
    msg = R.message(e, "d1")
    assert msg.startswith("⏰ <b>Завтра: согласие на зачисление") and "до 12:00 МСК" in msg


def test_subscribe_roundtrip():
    R.subscribe(9, "оба", True, False)
    assert R.subscription(9) == R.Sub(9, "оба", True, False)
    assert R.unsubscribe(9) and R.subscription(9) is None


def test_year_change_detected_once(monkeypatch):
    import campaign
    monkeypatch.setattr(campaign, "year", lambda: 2026)
    assert R.year_changed() is None
    monkeypatch.setattr(campaign, "year", lambda: 2027)
    assert R.year_changed() == 2027
    assert R.year_changed() is None


def test_past_campaign_plan_promises_new_dates():
    text = R.plan(R.Sub(1, "бюджет", False, False), datetime.datetime(2026, 11, 24, tzinfo=R.MSK))
    assert "ещё не опубликовала" in text


def test_checklist_toggle_and_stage():
    assert R.current_stage(3) == 0
    for k, *_ in R.STAGES[0][1]:
        assert R.toggle(3, k)
    assert R.current_stage(3) == 1
    assert not R.toggle(3, "b1") and R.current_stage(3) == 0
    assert "Следующий шаг:</b> Выберите направления" in R.stage_text(3, 0)


def test_every_item_has_action():
    keys = [k for _, items in R.STAGES for k, *_ in items]
    assert len(keys) == len(set(keys)) and set(keys) <= R.ACTION.keys()
