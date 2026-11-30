"""Проверка автосверки с сайтом: обновление данных, защита от испорченных страниц, уведомления."""
import pathlib
import shutil
import sys
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import faq  # noqa: E402
import picker  # noqa: E402
import scores  # noqa: E402
import sync  # noqa: E402

PAGE = (ROOT / "tests" / "fixtures" / "passing_page.html").read_bytes()
OPEN_DAYS = (ROOT / "tests" / "fixtures" / "open_days.html").read_bytes()


def facts_page():
    """Поддельная страница, на которой есть все числа и даты из ответов."""
    items = faq.load()
    text = " ".join(f for it in items for f in sync.facts(it.answer))
    return f"<html><body><p>{text}</p></body></html>".encode()


def make_fetcher(scores_html=PAGE, exams=b"%PDF-1.4 broken", page=None, published=()):
    """published — адреса документов следующего года, которые «уже есть» на сайте; остальные отвечают 404."""
    page = page or facts_page()
    future = str(sync.campaign.year() + 1)

    def fetch(url):
        if future in url and url not in published:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if url == sync.SCORES_URL:
            return scores_html
        if url == sync.EXAMS_URL:
            return exams
        if url in (sync.open_days.LIST_URL, sync.open_days.MAIN_URL):
            return OPEN_DAYS
        return page if not url.endswith(".pdf") else b"%PDF-same"
    return fetch


def page_without_facts():
    return ("<html><body>" + "Обычный текст страницы без нужных чисел. " * 40 + "</body></html>").encode()


def sandbox(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "data", tmp_path / "data")
    d = tmp_path / "data"
    for name in ("_exams", "_mins", "_progs"):
        monkeypatch.setattr(picker, name, getattr(picker, name))
    for name in ("YEARS", "LAST"):
        monkeypatch.setattr(scores, name, getattr(scores, name))
    for mod in (sync, scores, picker):
        monkeypatch.setattr(mod, "DATA", d)
    monkeypatch.setattr(sync, "STATE_FILE", d / "sync_state.json")
    monkeypatch.setattr(sync.open_days, "FILE", d / "open_days.json")
    monkeypatch.setattr(sync.campaign, "FILE", d / "campaign.json")
    return d


def test_facts_extracts_dates_money_and_percents():
    f = sync.facts("Приём с 20 июня до 25 июля. Платёж 500 ₽ и 3 448 ₽, скидка 25% и 8,8%.")
    assert "20 июня" in f and "25 июля" in f and "500" in f and "3448" in f and "25%" in f and "8,8%" in f


def test_no_changes_when_site_matches(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    text, attention = sync.run_sync_blocking(make_fetcher())
    # перечень испытаний не разобрать из «битого» PDF: данные остаются прежними и об этом сообщается
    assert "не удалось обновить" in text and "Остались прежние данные" in text
    assert scores.load() and picker.evaluate({"Русский язык": 90, "Математика (профильная)": 90, "Обществознание": 90})


def test_new_score_on_site_updates_data_and_makes_backup(tmp_path, monkeypatch):
    d = sandbox(tmp_path, monkeypatch)
    sync.run_sync_blocking(make_fetcher())  # первый проход фиксирует эталон
    before = {p.name: p.b[2025] for p in scores.load() if p.b[2025] and not p.quota[2025]}
    name, val = next(iter(before.items()))
    changed = PAGE.replace(f">{val}<".encode(), b">299<", 1)
    assert changed != PAGE
    text, attention = sync.run_sync_blocking(make_fetcher(scores_html=changed))
    assert attention and "обновлены проходные баллы" in text
    assert any(p.b[2025] == 299 for p in scores.load())
    assert list((d / "backup").glob("passing_scores.*.csv"))


def test_broken_scores_page_keeps_old_data(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    sync.run_sync_blocking(make_fetcher())
    old = [(p.name, p.b[2025]) for p in scores.load()]
    text, attention = sync.run_sync_blocking(make_fetcher(scores_html="<html><body>Сайт на обслуживании</body></html>".encode()))
    assert attention and "проходные баллы: не удалось обновить" in text
    assert [(p.name, p.b[2025]) for p in scores.load()] == old


def test_missing_fact_on_source_page_is_reported(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    page = page_without_facts()
    text, attention = sync.run_sync_blocking(make_fetcher(page=page))
    assert attention and "не найдены числа и даты из ответов" in text and "№" in text
    assert text.count("🔄 На страницах-источниках") == 1               # одна сводная строка, а не по строке на страницу
    assert "не найдены на страницах-источниках" in sync.status_text().lower()
    # на следующий день то же самое — без повторного сообщения администраторам
    text, attention = sync.run_sync_blocking(make_fetcher(page=page))
    assert not attention and "нового с прошлого отчёта нет" in text


def test_blocked_source_pages_are_not_reported_as_wrong_answers(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    captcha = "<html><body>Подтвердите, что вы не робот</body></html>".encode()
    text, attention = sync.run_sync_blocking(make_fetcher(page=captcha))
    assert "не найдены числа" not in text and "Не открылись страниц-источников" in text
    assert sync.looks_blocked(captcha) and not sync.looks_blocked(make_fetcher()("https://www.ranepa.ru/x/"))


def test_changed_watched_document_is_reported(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    sync.run_sync_blocking(make_fetcher())
    base = make_fetcher()

    def fetch(url):
        return b"%PDF-NEW" if url.endswith("min_ball_2026.pdf") else base(url)
    text, attention = sync.run_sync_blocking(fetch)
    assert "изменился документ «Минимальные баллы»" in text


def test_new_page_format_and_old_years_kept(tmp_path, monkeypatch):
    """С 2026 года на странице «зачисление по квотам» вместо «300*», а показываются только три последних года."""
    import build_scores
    page = ("<table><tr><th>Направление</th><th>Программа</th><th>2024</th><th>2025</th><th>2026</th></tr>"
            "<tr><td>Менеджмент</td><td>Маркетинг (ИУ), очная, бюджет</td><td>295</td><td>300*</td><td>зачисление по квотам</td></tr>"
            "</table><table><tr><th>Направление</th><th>Программа</th><th>2024</th><th>2025</th><th>2026</th></tr>"
            "<tr><td>Экономика</td><td>Экономика топливно-энергетического комплекса (УИ), очная, договор</td><td>-</td><td>-</td>"
            "<td>210</td></tr></table>")
    rows, years = build_scores.parse(build_scores.page_tables(page))
    m = rows[0]
    assert years == [2024, 2025, 2026] and m["бюджет_2026"] == 300 and m["бюджет_2026_квота"] == 1
    assert rows[1]["институт"] == "ИУ" and rows[1]["договор_2026"] == 210
    sandbox(tmp_path, monkeypatch)
    assert sync.merge_old_years(rows, years) == [2023, 2024, 2025, 2026] and m["бюджет_2023"] == 279
