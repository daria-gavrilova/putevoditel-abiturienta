"""Напоминания о сроках приёма и пошаговый чек-лист поступающего.

Напоминания строятся из листа «Сроки» базы знаний (kb.deadlines) и года кампании (campaign.year()): когда сотрудник
вносит сроки нового года, расписание пересчитывается само. Какие сроки нужны человеку, зависит от трёх ответов:
бюджет / платное / оба, сдаёт ли он внутренние экзамены Академии, поступает ли по квоте или без экзаменов (БВИ).

Чек-лист — четыре этапа со страницы правил приёма https://www.ranepa.ru/pravila-priema-bakalavriat/.
"""
import datetime
import re
import time
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import campaign
import kb
import storage

MSK = ZoneInfo("Europe/Moscow")
MONTHS = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8,
          "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}
SEND_HOUR = 10          # напоминания приходят в 10:00 МСК
LATE = 12 * 3600        # опоздавшее (бот был выключен) напоминание шлём, если прошло не больше 12 часов


# ---------- подписка ----------

REMINDER_SCHEMAS = (
    "CREATE TABLE IF NOT EXISTS remind_subs (chat INTEGER PRIMARY KEY, basis TEXT, exams INTEGER, quota INTEGER, ts INTEGER)",
    "CREATE TABLE IF NOT EXISTS remind_sent (chat INTEGER, key TEXT, PRIMARY KEY (chat, key))",
    "CREATE TABLE IF NOT EXISTS checklist (user TEXT, item TEXT, PRIMARY KEY (user, item))",
)


@dataclass
class Sub:
    chat: int
    basis: str       # "бюджет" | "платное" | "оба"
    exams: bool      # сдаёт внутренние вступительные испытания Академии
    quota: bool      # квота или поступление без вступительных испытаний (приоритетный этап)


def subscribe(chat: int, basis: str, exams: bool, quota: bool) -> None:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        con.execute("INSERT OR REPLACE INTO remind_subs VALUES (?,?,?,?,?)",
                    (chat, basis, int(exams), int(quota), int(time.time())))


def unsubscribe(chat: int) -> bool:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        con.execute("DELETE FROM remind_sent WHERE chat=?", (chat,))
        return con.execute("DELETE FROM remind_subs WHERE chat=?", (chat,)).rowcount > 0


def subscription(chat: int) -> Sub | None:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        r = con.execute("SELECT chat, basis, exams, quota FROM remind_subs WHERE chat=?", (chat,)).fetchone()
    return Sub(r[0], r[1], bool(r[2]), bool(r[3])) if r else None


def subscribers() -> list[Sub]:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        rows = con.execute("SELECT chat, basis, exams, quota FROM remind_subs").fetchall()
    return [Sub(c, b, bool(e), bool(q)) for c, b, e, q in rows]


def was_sent(chat: int, key: str) -> bool:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        return con.execute("SELECT 1 FROM remind_sent WHERE chat=? AND key=?", (chat, key)).fetchone() is not None


def mark_sent(chat: int, key: str) -> None:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        con.execute("INSERT OR IGNORE INTO remind_sent VALUES (?,?)", (chat, key))


# ---------- события кампании ----------

@dataclass
class Event:
    key: str            # уникальный ключ: год + раздел + событие
    title: str          # что произойдёт
    when: datetime.datetime   # срок (МСК)
    kind: str           # "start" | "deadline" | "consent" | "info"
    hint: str = ""      # что сделать


def parse_date(text: str, year: int) -> datetime.date | None:
    """«25 июля» → дата; для «12–21 августа» берётся последний день."""
    m = re.search(r"(\d{1,2})\s+([а-я]+)\s*$", text.strip().lower())
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return datetime.date(year, MONTHS[m.group(2)], int(m.group(1)))
    except ValueError:
        return None


def _at(d: datetime.date, hm: str) -> datetime.datetime:
    m = re.search(r"(\d{1,2}):(\d{2})", hm or "")
    h, mi = (int(m.group(1)), int(m.group(2))) if m else (23, 59)
    return datetime.datetime(d.year, d.month, d.day, h, mi, tzinfo=MSK)


def events(sub: Sub, k: kb.KB | None = None) -> list[Event]:
    """События кампании, нужные этому человеку, по времени."""
    k = k or kb.get()
    year = campaign.year()
    out: list[Event] = []
    budget, paid = sub.basis in ("бюджет", "оба"), sub.basis in ("платное", "оба")
    for x in k.deadlines:
        d = parse_date(x.date, year)
        if not d:
            continue
        sec, ev = x.section.lower(), x.event.lower()
        when = _at(d, x.time)
        key = f"{year}:{x.section}:{x.event}"
        if sec == "бюджет" and not budget or sec.startswith("платн") and not paid:
            continue
        if sec.startswith("дополнительный") or sec == "скидки":
            continue
        tag = "" if sub.basis != "оба" else (" (бюджет)" if sec == "бюджет" else " (платное)")
        # «Начало приёма» общее для бюджета и платного: при обоих берём его из раздела «Бюджет»
        if "начало приёма" in ev:
            if sec.startswith("платн") and budget:
                continue
            out.append(Event(key, "Начало приёма документов", when.replace(hour=0, minute=0), "start",
                             "Подать заявление можно на Госуслугах, в личном кабинете на сайте Академии или лично."))
        elif "внутренними испытаниями" in ev:
            if sub.exams:
                out.append(Event(key, f"Последний день подачи документов для сдающих внутренние экзамены{tag}", when,
                                 "deadline", "После этого срока подать заявление с внутренними экзаменами нельзя."))
        elif "по результатам егэ" in ev:
            if not sub.exams:
                out.append(Event(key, f"Последний день подачи документов по результатам ЕГЭ{tag}", when, "deadline",
                                 "Проверьте приоритеты: менять их можно только до конца приёма документов."))
        elif "конкурсных списков" in ev:
            out.append(Event(key, f"Публикация конкурсных списков{tag}", when.replace(hour=SEND_HOUR, minute=0),
                             "info", "Проверьте своё место и высший проходной приоритет по уникальному коду."))
        elif ev.startswith("согласие"):
            priority = "приоритетный" in ev
            extra = "дополнительный" in ev
            if priority and not sub.quota:   # приоритетный этап — только для квот и БВИ
                continue
            stage = "приоритетный этап" if priority else "дополнительный этап" if extra else "основной этап"
            hint = ("Если вас ещё не зачислили и остались места — последний шанс подать согласие на бюджет."
                    if extra else "Без согласия не зачислят, даже если вы первый в списке. Подать его можно на "
                                  "Госуслугах, в личном кабинете или лично.")
            out.append(Event(key, f"Согласие на зачисление — {stage}", when, "consent",
                             hint))
        elif "оплата договора" in ev or "заключение и оплата" in ev:
            out.append(Event(key, "Последний день заключения и оплаты договора (платное)", when, "deadline",
                             x.note or "Без оплаченного договора на платное не зачислят."))
        elif "приказ" in ev and ("основной" in ev or sec.startswith("платн") or sub.quota and "приоритетный" in ev):
            out.append(Event(key, f"Приказ о зачислении{tag}", when.replace(hour=SEND_HOUR, minute=0), "info",
                             "Проверьте, в каком приказе вы есть, — и что делать дальше, в чек-листе «После зачисления»."))
    out.sort(key=lambda e: e.when)
    return out


def moments(e: Event) -> list[tuple[str, datetime.datetime]]:
    """Когда напоминать о событии: (метка, время отправки)."""
    day = e.when.date()

    def at(days_before: int, hour: int = SEND_HOUR) -> datetime.datetime:
        d = day - datetime.timedelta(days=days_before)
        return datetime.datetime(d.year, d.month, d.day, hour, 0, tzinfo=MSK)

    if e.kind == "start":
        return [("d1", at(1)), ("d0", at(0, 9))]
    if e.kind == "deadline":
        return [("d3", at(3)), ("d1", at(1))]
    if e.kind == "consent":
        return [("d2", at(2)), ("d1", at(1)), ("d0", at(0, 8))]
    return [("d0", at(0))]


def due(sub: Sub, now: datetime.datetime | None = None) -> list[tuple[str, Event, str]]:
    """Напоминания, которые пора отправить: (ключ отправки, событие, метка)."""
    now = now or datetime.datetime.now(MSK)
    out = []
    for e in events(sub):
        for label, t in moments(e):
            key = f"{e.key}:{label}"
            if t <= now < t + datetime.timedelta(seconds=LATE) and now < e.when + datetime.timedelta(hours=1) \
                    and not was_sent(sub.chat, key):
                out.append((key, e, label))
    # из нескольких напоминаний об одном событии (бот был выключен) шлём только последнее
    last: dict[str, tuple] = {}
    for item in out:
        last[item[1].key] = item
    return list(last.values())


WEEKDAY = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def fmt_when(e: Event) -> str:
    d = e.when
    month = next(k for k, v in MONTHS.items() if v == d.month)
    t = "" if e.kind in ("start", "info") or (d.hour, d.minute) == (23, 59) else f", до {d:%H:%M} МСК"
    return f"{d.day} {month} ({WEEKDAY[d.weekday()]}){t}"


def message(e: Event, label: str) -> str:
    lead = {"d3": "Через 3 дня", "d2": "Через 2 дня", "d1": "Завтра", "d0": "Сегодня"}[label]
    head = "⏰" if e.kind in ("deadline", "consent") else "🔔"
    return (f"{head} <b>{lead}: {e.title[0].lower() + e.title[1:]}</b>\n📅 {fmt_when(e)}\n\n{e.hint}\n\n"
            "<i>Сроки — из правил приёма; если на сайте Академии они изменятся, бот пересчитает напоминания.</i>")


def plan(sub: Sub, now: datetime.datetime | None = None) -> str:
    """Список ближайших напоминаний для подтверждения подписки."""
    now = now or datetime.datetime.now(MSK)
    year = campaign.year()
    evs = [e for e in events(sub) if e.when > now]
    who = {"бюджет": "бюджет", "платное": "платное", "оба": "бюджет и платное"}[sub.basis]
    lines = [f"🔔 <b>Напоминания включены</b>: {who}"
             + ("; внутренние экзамены Академии" if sub.exams else "; поступление по ЕГЭ")
             + ("; квота или БВИ" if sub.quota else ""), ""]
    if not evs:
        lines += [f"Приём {year} года закончился, а сроки {year + 1} года Академия ещё не опубликовала. Как только "
                  "они появятся в боте, пришлю их и буду напоминать по ним — ничего делать не нужно."]
        return "\n".join(lines)
    lines.append("Напомню заранее (обычно в 10:00 МСК):")
    lines += [f"• {fmt_when(e)} — {e.title}" for e in evs]
    return "\n".join(lines)


# ---------- новая кампания ----------

def year_changed() -> int | None:
    """Год кампании вырос с прошлой проверки → новый год (подписчикам пора прислать новые сроки)."""
    y = campaign.year()
    seen = storage.get_meta("remind_year")
    storage.set_meta("remind_year", str(y))
    if seen and int(seen) < y:
        return y
    return None


# ---------- чек-лист поступающего ----------

# (ключ, текст, подсказка: что нажать или спросить у бота; callback кнопки-помощника или пусто)
STAGES = [
    ("До подачи документов", [
        ("b1", "Выбраны направления и программы", "«🧮 Подобрать программу» и «⚖️ Сравнить программы»", "g:0"),
        ("b2", "Проверено, можно ли поступать без ЕГЭ", "спросите «кто может сдавать внутренние экзамены»", ""),
        ("b3", "Проверено, есть ли дополнительные испытания (ДВИ)", "экзамены — в карточке программы", "pr:l"),
        ("b4", "Собраны документы: аттестат, паспорт, СНИЛС", "«📋 Мои документы» составит список", "d:"),
        ("b5", "Собраны документы на льготы и достижения", "спросите «за что дают дополнительные баллы»", ""),
        ("b6", "Есть подтверждённый аккаунт на Госуслугах", "пошаговая инструкция — «как подать через Госуслуги»", "u:0"),
        ("b7", "Решено: бюджет, платное или оба", "на оба — два отдельных заявления", ""),
        ("b8", "Продуманы приоритеты", "«🔢 Проверить приоритеты»", "pz"),
    ]),
    ("После подачи", [
        ("a1", "Получен уникальный код поступающего", "он в личном кабинете или на Госуслугах", ""),
        ("a2", "Проверен статус заявления", "нужен статус «Участвует в конкурсе»", ""),
        ("a3", "Приоритеты выставлены верно и перепроверены", "менять — до конца приёма, раз в 2 часа", "pz"),
        ("a4", "Конкурсные списки отслеживаются", "«🏁 Мои конкурсные списки» — по коду", "l:"),
    ]),
    ("Перед подачей согласия", [
        ("c1", "Проверен высший проходной приоритет", "«🏁 Мои конкурсные списки»", "l:"),
        ("c2", "Посчитаны реальные конкуренты с согласием", "смотрите, кто выше вас подал согласие", "l:"),
        ("c3", "Принято решение о вузе и программе", "", ""),
        ("c4", "Согласие подано в Академию (в другом вузе отозвано)", "согласие — только в один вуз", ""),
        ("c5", "Согласие подаётся до 12:00 в день срока", "включите «🔔 Напоминания о сроках»", "rm"),
    ]),
    ("После зачисления", [
        ("z1", "Найден чат учебной группы", "", ""),
        ("z2", "Уточнены сроки пропуска и студенческого билета", "спросите «как получить студенческий»", ""),
        ("z3", "Готова медицинская справка", "нужна для физкультуры и общежития", ""),
        ("z4", "Подано заявление на общежитие (если нужно)", "спросите «как получить общежитие»", ""),
        ("z5", "Регистрация на Дни ориентиров", "", ""),
        ("z6", "Платникам: фото и документы переданы в деканат", "", ""),
    ]),
]
SOURCE = "https://www.ranepa.ru/pravila-priema-bakalavriat/"
ACTION = {'b1': 'выберите направления и программы',
          'b2': 'проверьте, можно ли вам поступать без ЕГЭ',
          'b3': 'проверьте, есть ли на программах дополнительные испытания (ДВИ)',
          'b4': 'соберите аттестат, паспорт и СНИЛС',
          'b5': 'соберите документы на льготы и достижения',
          'b6': 'заведите или подтвердите аккаунт на Госуслугах',
          'b7': 'решите: бюджет, платное или оба',
          'b8': 'продумайте приоритеты',
          'a1': 'найдите свой уникальный код поступающего',
          'a2': 'проверьте статус заявления',
          'a3': 'перепроверьте приоритеты',
          'a4': 'следите за конкурсными списками',
          'c1': 'проверьте высший проходной приоритет',
          'c2': 'посчитайте реальных конкурентов с согласием',
          'c3': 'примите решение о вузе и программе',
          'c4': 'подайте согласие в Академию (в другом вузе отзовите)',
          'c5': 'подайте согласие до 12:00 в день срока',
          'z1': 'найдите чат учебной группы',
          'z2': 'уточните сроки пропуска и студенческого билета',
          'z3': 'подготовьте медицинскую справку',
          'z4': 'подайте заявление на общежитие, если нужно',
          'z5': 'зарегистрируйтесь на Дни ориентиров',
          'z6': 'платникам: передайте фото и документы в деканат'}   # пункт как следующий шаг


def done(uid: int) -> set[str]:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        return {r[0] for r in con.execute("SELECT item FROM checklist WHERE user=?", (storage._uid(uid),))}


def toggle(uid: int, item: str) -> bool:
    """Переключает пункт; True — теперь отмечен."""
    u = storage._uid(uid)
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        if con.execute("DELETE FROM checklist WHERE user=? AND item=?", (u, item)).rowcount:
            return False
        con.execute("INSERT INTO checklist VALUES (?,?)", (u, item))
        return True


def reset(uid: int) -> None:
    with storage.transaction(*REMINDER_SCHEMAS) as con:
        con.execute("DELETE FROM checklist WHERE user=?", (storage._uid(uid),))


def current_stage(uid: int) -> int:
    """Первый этап, где не всё отмечено (или последний)."""
    d = done(uid)
    for i, (_, items) in enumerate(STAGES):
        if any(k not in d for k, *_ in items):
            return i
    return len(STAGES) - 1


def stage_text(uid: int, i: int) -> str:
    d = done(uid)
    title, items = STAGES[i]
    n = sum(k in d for k, *_ in items)
    total = sum(len(x) for _, x in STAGES)
    all_done = sum(k in d for _, x in STAGES for k, *_ in x)
    lines = [f"✅ <b>Чек-лист поступающего</b> · этап {i + 1} из {len(STAGES)}: <b>{title}</b>",
             f"Готово на этапе: {n} из {len(items)} · всего: {all_done} из {total}", ""]
    nxt = next(((k, h) for k, t, h, _ in items if k not in d), None)
    if nxt:
        act = ACTION.get(nxt[0], "")
        lines.append(f"👉 <b>Следующий шаг:</b> {act[:1].upper() + act[1:]}" + (f" — {nxt[1]}" if nxt[1] else ""))
    elif i + 1 < len(STAGES):
        lines.append(f"🎉 Этап пройден! Дальше — «{STAGES[i + 1][0]}».")
    else:
        lines.append("🎉 Всё готово — поздравляем с поступлением!")
    lines += ["", "Нажимайте на пункт, чтобы отметить его. Отметки видите только вы.",
              f"<i>Пункты — из чек-листов на странице правил приёма Академии.</i>"]
    return "\n".join(lines)


def stage_items(uid: int, i: int) -> list[tuple[str, str, bool, str]]:
    """(ключ, текст, отмечен, callback помощника) для кнопок."""
    d = done(uid)
    return [(k, t, k in d, cb) for k, t, _, cb in STAGES[i][1]]
