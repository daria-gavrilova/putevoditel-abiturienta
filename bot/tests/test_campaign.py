"""Переход на новую приёмную кампанию: единые сроки, документы следующего года, пометка прошлогодних дат."""
import datetime
import json

from test_bot_flow import callback_update, run
from test_sync import make_fetcher, sandbox

import bot as botmod
import campaign
import cheatsheet
import documents
import faq
import sync

DURING = datetime.date(2026, 7, 1)
AFTER = datetime.date(2026, 11, 1)


def test_campaign_dates_match_faq_answer():
    assert campaign.missing_in_faq(faq.load()) == []


def test_documents_use_campaign_dates(tmp_path, monkeypatch):
    data = campaign.load()
    data["deadlines"]["бюджет: документы"] = "24 июля"
    f = tmp_path / "campaign.json"
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(campaign, "FILE", f)
    monkeypatch.setattr(campaign, "from_kb", lambda: None)            # проверяем запасной вариант: data/campaign.json
    assert "24 июля" in documents.build("brrea", 0)
    assert campaign.missing_in_faq(faq.load()) == ["24 июля"]          # обновили одно место — сверка заметит


def test_consent_text():
    assert campaign.consent_text().startswith("1, 5 или 9 августа")


def test_is_past_and_marked_answers(monkeypatch):
    assert not campaign.is_past(DURING) and campaign.is_past(AFTER)
    items = faq.load()
    marked = {it.id for it in items if campaign.mentions_dates(it.answer)}
    assert {1, 13, 79} <= marked and 9 not in marked                     # расписание занятий — не про приём
    assert not campaign.has_date("до 26 августа", "6 августа")


def test_stale_note_in_answers_only_after_campaign(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "is_past", lambda today=None: True)
    s = run(callback_update("q:x:0:0:79"), tmp_path)
    assert "кампании 2026 года" in s.sent[0].text
    s = run(callback_update("q:x:0:0:9"), tmp_path)
    assert "кампании 2026" not in s.sent[0].text
    assert "в этом списке" in documents.build("brrea", 0)
    it = next(i for i in botmod.items if i.id == 79)
    assert "кампании 2026 года" in cheatsheet.card(it, 90, True, set())
    monkeypatch.setattr(campaign, "is_past", lambda today=None: False)
    s = run(callback_update("q:x:0:0:79"), tmp_path)
    assert "Даты в этом ответе" not in s.sent[0].text


def test_next_year_urls():
    assert campaign.next_year_urls([f"https://x/pk/2026/min_ball_2026.pdf", "https://x/other.pdf"]) == \
        ["https://x/pk/2027/min_ball_2027.pdf"]


def test_sync_reports_new_year_documents_once(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    text, _ = sync.run_sync_blocking(make_fetcher())
    assert "кампании 2027" not in text
    new = campaign.next_year_urls([sync.WATCH_URLS["Правила приёма"]])[0]
    text, attention = sync.run_sync_blocking(make_fetcher(published=(new,)))
    assert attention and "опубликованы документы кампании 2027 года" in text and new in text
    text, _ = sync.run_sync_blocking(make_fetcher(published=(new,)))
    assert "опубликованы документы" not in text                           # второй раз не напоминаем


def test_sync_warns_when_dates_differ_and_shows_status(tmp_path, monkeypatch):
    d = sandbox(tmp_path, monkeypatch)
    data = json.loads((d / "campaign.json").read_text(encoding="utf-8"))
    data["deadlines"]["оплата"] = "27 августа"
    (d / "campaign.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(campaign, "from_kb", lambda: None)
    monkeypatch.setattr(campaign, "is_past", lambda today=None: True)
    text, attention = sync.run_sync_blocking(make_fetcher())
    assert attention and "расходятся" in text and "27 августа" in text
    assert "кампания 2026 завершилась" in sync.status_text()
