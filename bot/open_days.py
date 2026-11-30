"""Анонсы дней открытых дверей с сайта РАНХиГС.

Бот при сверке (sync.py) читает страницу https://www.ranepa.ru/dni-otkrytykh-dverey/ (мероприятия институтов:
дни открытых дверей, консультации, мастер-классы) и дату общего дня открытых дверей с https://www.ranepa.ru/openweek/,
сохраняет их в data/open_days.json и показывает абитуриентам ближайшие мероприятия со ссылкой на регистрацию.
"""
import datetime
import html
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import scores

LIST_URL = "https://www.ranepa.ru/dni-otkrytykh-dverey/"
MAIN_URL = "https://www.ranepa.ru/openweek/"
FILE = scores.DATA / "open_days.json"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
          "декабря"]
SHOW = 8  # сколько мероприятий показывать


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ")).strip() if node else ""


def event_date(text: str, today: datetime.date) -> datetime.date | None:
    """«05 ноября, 19:00» → дата. Год на сайте не пишут: берём ближайший, чтобы анонс не оказался в прошлом году."""
    m = re.match(r"(\d{1,2})\s+([а-я]+)", text.lower())
    if not m or m.group(2) not in MONTHS:
        return None
    day, month = int(m.group(1)), MONTHS.index(m.group(2)) + 1
    try:
        d = datetime.date(today.year, month, day)
    except ValueError:
        return None
    return d.replace(year=d.year + 1) if (today - d).days > 180 else d


def parse_list(page: bytes, today: datetime.date) -> list[dict]:
    soup = BeautifulSoup(page.decode("utf-8", "ignore"), "html.parser")
    if not soup.find(string=re.compile("Дни открытых дверей")):
        raise ValueError("страница дней открытых дверей не похожа на прежнюю")
    events = []
    for card in soup.select(".main_search__program"):
        when = _text(card.select_one(".main_search__date"))
        d = event_date(when, today)
        if not d:
            continue
        reg = card.select_one("a.r-button")
        more = card.select_one("a.main_search__details_button")
        events.append({
            "date": d.isoformat(),
            "when": when,
            "format": _text(card.select_one(".main_search__type")),
            "direction": _text(card.select_one(".main_search__grey-title")),
            "title": _text(card.select_one(".main_search__title")),
            "institute": _text(card.select_one(".main_search__institute")),
            "register": urljoin(LIST_URL, reg["href"].strip()) if reg and reg.get("href") else "",
            "url": urljoin(LIST_URL, more["href"].strip()) if more and more.get("href") else "",
        })
    if soup.select(".main_search__date") and not events:
        raise ValueError("не удалось разобрать даты мероприятий")
    events.sort(key=lambda e: (e["date"], e["when"]))
    return events


def parse_main(page: bytes) -> str:
    """Дата общего дня открытых дверей Академии: «19 апреля 2026» или «Дата Дня открытых дверей будет объявлена»."""
    soup = BeautifulSoup(page.decode("utf-8", "ignore"), "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    lines = [x.strip() for x in soup.get_text("\n").splitlines() if x.strip()]
    for i, x in enumerate(lines[:-1]):
        if x == "Дата":
            return lines[i + 1]
    return ""


def update(list_page: bytes, main_page: bytes | None, today: datetime.date | None = None) -> int:
    """Сохраняет анонсы в data/open_days.json; возвращает число найденных мероприятий."""
    today = today or datetime.date.today()
    events = parse_list(list_page, today)
    main = parse_main(main_page) if main_page else load().get("main", "")
    FILE.write_text(json.dumps({"updated": today.isoformat(), "main": main, "events": events},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    return len(events)


def load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def upcoming(data: dict, today: datetime.date | None = None) -> list[dict]:
    today = (today or datetime.date.today()).isoformat()
    return [e for e in data.get("events", []) if e["date"] >= today]


def text(data: dict, today: datetime.date | None = None) -> str:
    out = ["🗓 <b>Дни открытых дверей и консультации</b>", ""]
    main = data.get("main", "")
    if main:
        when = "дата будет объявлена на сайте" if "объявлен" in main.lower() else html.escape(main)
        out += [f"<b>Общий день открытых дверей Академии:</b> {when}",
                "Пр-т Вернадского, 84с1, 1 учебный корпус, 10:00–14:00. Регистрация обязательна для каждого гостя.", ""]
    events = upcoming(data, today)
    if not events:
        out.append("Ближайших мероприятий институтов на сайте пока нет. Загляните позже или откройте страницу на сайте.")
    for e in events[:SHOW]:
        head = f"<b>{html.escape(e['when'])}</b>" + (f" · {html.escape(e['format'])}" if e["format"] else "")
        line = html.escape(e["title"])
        if e["direction"] and e["direction"].lower() not in e["title"].lower():
            line = f"{html.escape(e['direction'])}: {line}"
        tail = html.escape(e["institute"])
        if e["register"]:
            tail += f" · <a href=\"{html.escape(e['register'], quote=True)}\">регистрация</a>"
        out += [head, line, f"<i>{tail}</i>", ""]
    if len(events) > SHOW:
        out.append(f"И ещё {len(events) - SHOW} — на сайте.")
    if data.get("updated"):
        out.append(f"<i>По данным сайта РАНХиГС на {datetime.date.fromisoformat(data['updated']).strftime('%d.%m.%Y')}.</i>")
    return "\n".join(out).rstrip()
