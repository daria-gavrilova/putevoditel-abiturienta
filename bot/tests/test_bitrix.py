"""База вопросов из Битрикс24: разбор ответов REST API, защита от пустого списка, обновление faq.csv."""
import csv
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bitrix  # noqa: E402
import faq  # noqa: E402
import sync  # noqa: E402

FIELDS = {  # как отвечает lists.field.get: ID поля → описание с символьным кодом
    "NAME": {"FIELD_ID": "NAME", "CODE": ""},
    "PROPERTY_11": {"FIELD_ID": "PROPERTY_11", "CODE": "AUDIENCE"},
    "PROPERTY_12": {"FIELD_ID": "PROPERTY_12", "CODE": "TOPIC"},
    "PROPERTY_13": {"FIELD_ID": "PROPERTY_13", "CODE": "KEYWORDS"},
    "PROPERTY_14": {"FIELD_ID": "PROPERTY_14", "CODE": "ANSWER"},
    "PROPERTY_15": {"FIELD_ID": "PROPERTY_15", "CODE": "SOURCE"},
    "PROPERTY_16": {"FIELD_ID": "PROPERTY_16", "CODE": "FAQ_ID"},
}


def element(eid, question, answer, faq_id="", topic="Общежитие", audience="все", active="Y"):
    return {"ID": str(eid), "NAME": question, "ACTIVE": active,
            "PROPERTY_11": {"1": audience}, "PROPERTY_12": {"2": topic}, "PROPERTY_13": {"3": "общага"},
            "PROPERTY_14": {"4": answer}, "PROPERTY_15": {"5": "https://www.ranepa.ru/obshchezhitiya/"},
            "PROPERTY_16": {"6": faq_id} if faq_id else {}}


def fake_api(elements, fields=FIELDS, page=2):
    """Поддельный портал: отдаёт элементы страницами по `page` штук, как lists.element.get."""
    calls = []

    def api(method, params):
        calls.append(method)
        if method == "lists.field.get":
            return {"result": fields}
        if method == "lists.element.get":
            start = params.get("start", 0)
            data = {"result": elements[start:start + page], "total": len(elements)}
            if start + page < len(elements):
                data["next"] = start + page
            return data
        raise AssertionError(method)
    api.calls = calls
    return api


def test_rows_read_all_pages_and_map_fields():
    els = [element(1, "Где общежития?", "Ответ 1", faq_id="68"), element(2, "Вопрос 2", "Ответ 2"),
           element(3, "Вопрос 3", "Ответ 3")]
    api = fake_api(els)
    rows = bitrix.rows(api)
    assert [r["вопрос"] for r in rows] == ["Где общежития?", "Вопрос 2", "Вопрос 3"]
    assert rows[0]["id"] == "68" and rows[1]["id"] == str(bitrix.NEW_ID_BASE + 2)   # без номера — по ID элемента
    assert rows[0]["тема"] == "Общежитие" and rows[0]["ключевые слова"] == "общага"
    assert api.calls.count("lists.element.get") == 2


def test_html_answer_becomes_bot_markup():
    el = element(1, "Вопрос", "x")
    el["PROPERTY_14"] = {"4": {"TEXT": "<b>Важно:</b> строка 1<br>строка 2", "TYPE": "html"}}
    assert bitrix.rows(fake_api([el]))[0]["ответ"] == "**Важно:** строка 1\nстрока 2"


def test_inactive_and_incomplete_elements_skipped():
    els = [element(1, "Ок", "Ответ"), element(2, "Выключен", "Ответ", active="N"),
           element(3, "Без ответа", ""), element(4, "Чужая аудитория", "Ответ", audience="родитель")]
    assert [r["вопрос"] for r in bitrix.rows(fake_api(els))] == ["Ок"]


def test_missing_required_fields_is_error():
    fields = {k: v for k, v in FIELDS.items() if v["CODE"] != "ANSWER"}
    with pytest.raises(ValueError, match="ANSWER"):
        bitrix.rows(fake_api([], fields=fields))


def portal_from_faq(changed_id=None):
    """Портал, в котором лежит текущая база бота (как после python bitrix.py upload)."""
    els = []
    for i, it in enumerate(faq.load(str(ROOT / "faq.csv")), 1):
        answer = "Новый ответ" if it.id == changed_id else it.answer
        el = element(i, it.question, answer, faq_id=str(it.id), topic=it.topic, audience=it.audience)
        el["PROPERTY_13"], el["PROPERTY_15"] = {"3": it.keywords}, {"5": it.source}
        els.append(el)
    return els


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    shutil.copy(ROOT / "faq.csv", tmp_path / "faq.csv")
    monkeypatch.setattr(sync, "FAQ_CSV", tmp_path / "faq.csv")
    monkeypatch.setattr(sync, "DATA", tmp_path)
    return tmp_path


def test_update_replaces_faq_and_keeps_backup(sandbox):
    msg = sync.update_faq_from_bitrix(fake_api(portal_from_faq(changed_id=8), page=50))
    assert msg and "изменено 1" in msg and "удалено 0" in msg
    new = {r["id"]: r for r in csv.DictReader(open(sandbox / "faq.csv", encoding="utf-8-sig"))}
    assert new["8"]["ответ"] == "Новый ответ"
    assert list((sandbox / "backup").glob("faq.*.csv"))
    assert sync.update_faq_from_bitrix(fake_api(portal_from_faq(changed_id=8), page=50)) is None  # без изменений


def test_nearly_empty_list_does_not_wipe_base(sandbox):
    before = (sandbox / "faq.csv").read_bytes()
    with pytest.raises(ValueError, match="слишком мало"):
        sync.update_faq_from_bitrix(fake_api(portal_from_faq()[:5]))
    assert (sandbox / "faq.csv").read_bytes() == before


def test_sync_reports_bitrix_step(sandbox, monkeypatch):
    monkeypatch.setattr(bitrix, "WEBHOOK", "https://portal.example/rest/1/key")
    monkeypatch.setattr(bitrix, "LIST_ID", "7")
    monkeypatch.setattr(sync, "STATE_FILE", sandbox / "state.json")
    api = fake_api(portal_from_faq(changed_id=8), page=50)

    def fetch(url):
        raise OSError("сайт недоступен в тесте")
    text, attention = sync.run_sync_blocking(fetch, bitrix_api=api)
    assert attention and "база вопросов обновлена из Битрикс24" in text


def test_setup_and_upload_send_expected_requests(tmp_path):
    sent = []

    def api(method, params):
        sent.append((method, params))
        if method == "lists.add":
            return {"result": 7}
        if method == "lists.field.get":
            return {"result": FIELDS}
        return {"result": 1}
    assert bitrix.setup(api) == "7"
    codes = {p["FIELDS"]["CODE"] for m, p in sent if m == "lists.field.add"}
    assert codes == set(bitrix.FIELDS)
    sent.clear()
    n = bitrix.upload(str(ROOT / "faq.csv"), api)
    adds = [p for m, p in sent if m == "lists.element.add"]
    assert n == len(adds) == len(faq.load(str(ROOT / "faq.csv")))
    first = adds[0]["FIELDS"]
    assert first["NAME"] and first["PROPERTY_16"] == "1" and first["PROPERTY_14"]


def test_ping_reports_each_step(monkeypatch):
    monkeypatch.setattr(bitrix, "LIST_ID", "7")
    base = fake_api([element(1, "Есть ли общежитие?", "Да", faq_id="8")])

    def api(method, params):
        return {"result": ["lists", "crm"]} if method == "scope" else base(method, params)
    good, text = bitrix.ping(api)
    assert good and "пригодных вопросов 1" in text


def test_ping_explains_blocked_portal_and_missing_rights(monkeypatch):
    import urllib.error

    def blocked(method, params):
        raise urllib.error.HTTPError("https://crm.ranepa.ru/rest/1/x/scope.json", 403, "Forbidden", {}, None)
    good, text = bitrix.ping(blocked)
    assert not good and "VPN" in text

    monkeypatch.setattr(bitrix, "LIST_ID", "")
    good, text = bitrix.ping(lambda m, p: {"result": ["crm"]})
    assert not good and "Нет права «Списки»" in text
