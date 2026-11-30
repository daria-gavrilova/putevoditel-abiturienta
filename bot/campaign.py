"""Приёмная кампания, к которой относятся сроки в боте: год, дата окончания и ключевые даты (data/campaign.json).

Перед новой кампанией сотрудник обновляет два места: data/campaign.json и ответ «📅 Сроки приёма» в faq.csv.
Сверка (sync.py) проверяет, что они совпадают, и сообщает, когда на сайте появились документы следующего года.
Пока сроки не обновлены, а кампания уже закончилась, бот помечает ответы с датами приёма как прошлогодние.
"""
import datetime
import json
import re

import kb
import scores

FILE = scores.DATA / "campaign.json"
DATES_ITEM = "📅 Сроки приёма"  # начало вопроса в faq.csv со всеми датами кампании
# сроки, которые бот подставляет в список документов: строки с этими ключами на листе «Сроки» базы знаний
KEYS = {"начало приёма", "бюджет: заявление с внутренними испытаниями", "бюджет: документы",
        "платное: заявление с внутренними испытаниями", "платное: документы", "согласие", "оплата"}


def from_kb() -> dict | None:
    """Кампания из базы знаний (листы «Сроки» и «Настройки»), если там заполнены все нужные даты."""
    k = kb.get()
    year, end = k.settings.get("год кампании", ""), k.settings.get("кампания завершается", "")
    if not (year and end and k.deadlines):
        return None
    d: dict = {}
    for x in k.deadlines:
        if x.key == "согласие":
            d.setdefault("согласие", []).append(x.date)
        elif x.key:
            d[x.key] = x.date
    if not KEYS <= d.keys():
        return None
    try:
        datetime.date.fromisoformat(end)
        return {"year": int(year), "end": end, "deadlines": d}
    except ValueError:
        return None


def load() -> dict:
    """Год, дата окончания и сроки кампании: из базы знаний, а если её нет — из data/campaign.json."""
    return from_kb() or json.loads(FILE.read_text(encoding="utf-8"))


def year() -> int:
    return int(load()["year"])


def deadline(key: str) -> str:
    return load()["deadlines"][key]


def consent_text() -> str:
    """«1, 5 или 9 августа (до 12:00 МСК, по этапу зачисления)» из списка дат согласия."""
    dates = deadline("согласие")
    months = {d.split()[1] for d in dates}
    if len(months) == 1:
        days = [d.split()[0] for d in dates]
        joined = ", ".join(days[:-1]) + " или " + days[-1] if len(days) > 1 else days[0]
        text = f"{joined} {months.pop()}"
    else:
        text = ", ".join(dates[:-1]) + " или " + dates[-1]
    return f"{text} (до 12:00 МСК, по этапу зачисления)"


def all_dates() -> list[str]:
    out = []
    for v in load()["deadlines"].values():
        out += v if isinstance(v, list) else [v]
    return list(dict.fromkeys(out))


def has_date(text: str, date: str) -> bool:
    return re.search(rf"(?<!\d){re.escape(date)}", text.replace("\xa0", " ")) is not None


def is_past(today: datetime.date | None = None) -> bool:
    """Кампания из data/campaign.json закончилась, а новые сроки ещё не внесены."""
    return (today or datetime.date.today()) > datetime.date.fromisoformat(load()["end"])


def mentions_dates(answer: str) -> bool:
    """Ответ называет даты приёма текущей кампании (его нужно пометить, когда кампания прошла)."""
    return any(has_date(answer, d) for d in all_dates())


def stale_note() -> str:
    y = year()
    return (f"⚠️ <i>Даты в этом ответе — приёмной кампании {y} года. Сроки {y + 1} года Академия ещё не опубликовала "
            "или они пока не внесены в бота: сверяйте даты на сайте.</i>")


def missing_in_faq(items: list) -> list[str]:
    """Даты из data/campaign.json, которых нет в ответе «📅 Сроки приёма» (значит, обновили только одно место)."""
    it = next((i for i in items if i.question.startswith(DATES_ITEM)), None)
    if it is None:
        return all_dates()
    return [d for d in all_dates() if not has_date(it.answer, d)]


def next_year_urls(urls: list[str]) -> list[str]:
    """Адреса документов следующего года по образцу текущих: …/pk/2026/min_ball_2026.pdf → …/pk/2027/min_ball_2027.pdf."""
    y = str(year())
    return [u.replace(y, str(int(y) + 1)) for u in urls if y in u]
