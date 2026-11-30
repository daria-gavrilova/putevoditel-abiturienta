"""Шпаргалка для операторов приёмной комиссии (/op, /f)."""
import json

import pytest
from test_bot_flow import USER, buttons, callback_update, run, text_update
from test_sync import make_fetcher, page_without_facts, sandbox

import bot as botmod
import cheatsheet
import storage
import sync


@pytest.fixture
def operator(monkeypatch, tmp_path):
    monkeypatch.setattr(botmod, "OPERATORS", {USER.id})
    monkeypatch.setattr(botmod, "OP_MODE", set())
    monkeypatch.setattr(sync, "STATE_FILE", tmp_path / "sync_state.json")


def test_ordinary_user_has_no_cheatsheet(tmp_path, monkeypatch):
    monkeypatch.setattr(botmod, "OP_MODE", set())
    assert run(text_update("/op"), tmp_path).sent == []
    assert run(text_update("/f общежитие"), tmp_path).sent == []
    assert run(callback_update("op:2:90"), tmp_path).sent == []


def test_op_mode_gives_copyable_answer_with_source(tmp_path, operator):
    s = run(text_update("/op"), tmp_path)
    assert "Режим оператора включён" in s.sent[0].text
    s = run(text_update("можно ли подать документы почтой"), tmp_path)
    m = s.sent[0]
    assert "Шпаргалка оператора" in m.text and "<pre>" in m.text and "**" not in m.text
    assert "Источник: https://" in m.text
    assert any(b.url for b in buttons(m))
    s = run(text_update("/op"), tmp_path)
    assert "выключен" in s.sent[0].text
    s = run(text_update("можно ли подать документы почтой"), tmp_path)
    assert "Шпаргалка" not in s.sent[0].text                         # снова обычный ответ абитуриенту


def test_find_command_and_other_variants(tmp_path, operator):
    s = run(text_update("/f общага"), tmp_path)
    m = s.sent[0]
    others = [b.callback_data for b in buttons(m) if (b.callback_data or "").startswith("op:")]
    assert others
    s = run(callback_update(others[0]), tmp_path)
    assert "Шпаргалка оператора" in s.sent[0].text
    assert "Напишите вопрос после команды" in run(text_update("/f"), tmp_path).sent[0].text


def test_operator_miss_goes_to_misses_not_to_user_stats(tmp_path, operator):
    s = run(text_update("/f какая погода завтра"), tmp_path)
    assert "Не отвечайте по памяти" in s.sent[0].text
    run(text_update("/f как подать документы"), tmp_path)
    n, data = storage.unanswered_csv()
    assert n == 1 and "спросил оператор" in data.decode("utf-8-sig")
    st = storage.stats()
    assert "Обращений: 0" in st and "Шпаргалка операторов: запросов 2, без ответа в базе 1" in st


def test_flagged_answer_is_marked(tmp_path, operator):
    sync.STATE_FILE.write_text(json.dumps({"перепроверить": [2]}), encoding="utf-8")
    s = run(callback_update("op:2:90"), tmp_path)
    assert "пометила этот ответ для перепроверки" in s.sent[0].text
    s = run(callback_update("op:3:90"), tmp_path)
    assert "перепроверки" not in s.sent[0].text


def test_sync_saves_answers_to_recheck(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    sync.run_sync_blocking(make_fetcher(page=page_without_facts()))
    assert cheatsheet.flagged_ids(sync._load_state())
    sync.run_sync_blocking(make_fetcher())
    assert cheatsheet.flagged_ids(sync._load_state()) == set()


def test_plain_strips_bold():
    assert cheatsheet.plain("**Важно:** до 25 июля") == "Важно: до 25 июля"
