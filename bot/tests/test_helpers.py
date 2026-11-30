"""Помощники абитуриента: список документов, подача через Госуслуги, дни открытых дверей."""
import datetime
import itertools

from test_bot_flow import ROOT, buttons, callback_update, run

import documents
import guide
import open_days

OPEN_DAYS = (ROOT / "tests" / "fixtures" / "open_days.html").read_bytes()
NOV1 = datetime.date(2026, 11, 1)
ALL = (1 << len(documents.FLAGS)) - 1


def all_answers():
    for combo in itertools.product(*[[code for code, _ in s[3]] for s in documents.STEPS]):
        yield "".join(combo)


# ---------- список документов ----------

def test_every_combination_builds_and_fits_telegram():
    for ans in all_answers():
        for mask in (0, ALL):
            text = documents.build(ans, mask)
            assert len(text) < 4096 and "**" not in text


def test_basic_budget_list():
    t = documents.build("brrea", 0)
    assert "паспорт гражданина РФ" in t and "СНИЛС" in t and "согласие на зачисление" in t
    assert "договор об образовании" not in t and "фотография" not in t and "25 июля" in t


def test_paid_minor_gets_three_party_contract():
    t = documents.build("prrem", 0)
    assert "трёхсторонний договор подписывает родитель" in t and "согласие на зачисление" not in t
    assert "21 августа" in t and "26 августа" in t


def test_both_bases_need_two_applications():
    t = documents.build("2rrea", 0)
    assert "два отдельных заявления" in t and "согласие на зачисление" in t and "договор об образовании" in t


def test_foreigner_with_foreign_diploma():
    t = documents.build("bffia", 0)
    assert "заверенным переводом" in t and "признание образования" in t and "вид на жительство" in t
    assert "фотография 3×4" in t and "10 июля" in t


def test_flags_add_documents():
    svo, target, name, dorm = (1 << i for i, (c, _, _) in enumerate(documents.FLAGS) if c in ("svo", "target", "name", "dorm"))
    t = documents.build("brrem", svo | target | name | dorm)
    assert "справка об участии в СВО" in t and "Работа в России" in t
    assert "с согласия родителя" in t and "смене ФИО" in t and "086/у" in t


def test_quotas_hidden_for_paid_only():
    codes = {c for _, c, _ in documents.flags_for("prrea")}
    assert not codes & {"svo", "osob", "target"} and {"olymp", "ach", "dorm"} <= codes


def test_docs_flow_in_bot(tmp_path):
    s = run(callback_update("d:"), tmp_path)
    assert "вопрос 1 из" in s.sent[0].text
    assert {"d:b", "d:p", "d:2", "a:a"} <= {b.callback_data for b in buttons(s.sent[0])}
    s = run(callback_update("d:brre"), tmp_path)
    assert "18 лет" in s.sent[0].text
    s = run(callback_update("d:brrea"), tmp_path)
    data = [b.callback_data for b in buttons(s.sent[0])]
    assert "dd:brrea:0" in data and "dt:brrea:1" in data
    s = run(callback_update("dt:brrea:1"), tmp_path)
    assert any(b.text.startswith("✅") for b in buttons(s.sent[0]))
    s = run(callback_update("dd:brrea:1"), tmp_path)
    assert "ваш список" in s.sent[0].text and "СВО" in s.sent[0].text
    assert any(b.url == documents.RULES_URL for b in buttons(s.sent[0]))
    assert all(len(b.callback_data or "") <= 64 for b in buttons(s.sent[0]))


def test_documents_answer_links_to_helpers(tmp_path):
    for qid, data in ((3, "d:"), (2, "u:0"), (98, "o")):
        s = run(callback_update(f"q:x:0:0:{qid}"), tmp_path)
        assert data in {b.callback_data for b in buttons(s.sent[0])}


def test_menus_have_helper_buttons(tmp_path):
    for data in ("m", "a:a"):
        s = run(callback_update(data), tmp_path)
        got = {b.callback_data for b in buttons(s.sent[0])}
        assert {"d:", "o"} <= got
    assert "u:0" in {b.callback_data for b in buttons(run(callback_update("a:a"), tmp_path).sent[0])}


# ---------- подача через Госуслуги ----------

def test_gosuslugi_steps_navigate(tmp_path):
    last = len(guide.STEPS) - 1
    s = run(callback_update("u:0"), tmp_path)
    assert "шаг 1 из" in s.sent[0].text and "u:1" in {b.callback_data for b in buttons(s.sent[0])}
    s = run(callback_update("u:1"), tmp_path)
    assert any(b.url == guide.GOSUSLUGI_URL for b in buttons(s.sent[0]))
    s = run(callback_update("u:3"), tmp_path)
    assert "d:" in {b.callback_data for b in buttons(s.sent[0])}
    s = run(callback_update(f"u:{last}"), tmp_path)
    data = {b.callback_data for b in buttons(s.sent[0])}
    assert f"u:{last - 1}" in data and f"u:{last + 1}" not in data and "приёмн" in s.sent[0].text


# ---------- дни открытых дверей ----------

def test_event_year_is_nearest_future():
    assert open_days.event_date("05 ноября, 19:00", NOV1) == datetime.date(2026, 11, 5)
    assert open_days.event_date("20 марта, 11:00", NOV1) == datetime.date(2027, 3, 20)
    assert open_days.event_date("25 октября", NOV1) == datetime.date(2026, 10, 25)   # недавнее — прошло, не следующий год
    assert open_days.event_date("скоро", NOV1) is None


def test_parse_and_show_upcoming(tmp_path, monkeypatch):
    monkeypatch.setattr(open_days, "FILE", tmp_path / "open_days.json")
    assert open_days.update(OPEN_DAYS, OPEN_DAYS, NOV1) == 2
    data = open_days.load()
    assert data["main"] == "19 апреля 2027"
    ev = data["events"][0]
    assert ev["register"] == "https://ion.ranepa.ru/open-day/sociology/"
    assert ev["url"] == "https://www.ranepa.ru/dni-otkrytykh-dverey/sociology/"
    t = open_days.text(data, NOV1)
    assert "05 ноября, 19:00" in t and "регистрация" in t and "19 апреля 2027" in t
    later = open_days.text(data, datetime.date(2026, 12, 1))
    assert "05 ноября" not in later and "20 марта" in later                          # прошедшие не показываются


def test_changed_page_raises_and_keeps_data(tmp_path, monkeypatch):
    monkeypatch.setattr(open_days, "FILE", tmp_path / "open_days.json")
    open_days.update(OPEN_DAYS, None, NOV1)
    try:
        open_days.update(b"<html>maintenance</html>", None, NOV1)
        assert False, "ожидалась ошибка"
    except ValueError:
        pass
    assert len(open_days.load()["events"]) == 2


def test_no_data_message_and_bot_view(tmp_path, monkeypatch):
    monkeypatch.setattr(open_days, "FILE", tmp_path / "none.json")
    assert "пока нет" in open_days.text(open_days.load())
    s = run(callback_update("o"), tmp_path)
    assert "Дни открытых дверей" in s.sent[0].text
    assert any(b.url == open_days.LIST_URL for b in buttons(s.sent[0]))


def test_invalid_helper_buttons_are_acknowledged(tmp_path):
    for data in ("d:z", "dt:brrea:extra:1", "dd:br:0", "dd:prrea:1", "u:unknown"):
        session = run(callback_update(data), tmp_path)
        assert session.toasts and not session.sent, data
