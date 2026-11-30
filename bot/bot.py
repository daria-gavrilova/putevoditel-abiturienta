"""Путеводитель абитуриента — бот для поступающих и их родителей: разделы, ответы из faq.csv, оценка ответов, статистика."""
import asyncio
import html
import io
import logging
import os
import re
import time

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup)

import admission
import applicant_router
import campaign
import chances
import cheatsheet
import faq
import kb
import lists
import picker
import program_qa
import programs
import reminders
import scores
import storage
import sync
from telegram_ui import btn, edit_or_send, kb_

STAFF_CONTACT = os.getenv("STAFF_CONTACT", "приёмная комиссия: +7 (499) 956-99-99, pkranepa@ranepa.ru")
ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
# операторы (временные сотрудники, волонтёры) пользуются шпаргалкой /op, но не видят статистику; администраторы — тоже операторы
OPERATORS = ADMINS | {int(x) for x in os.getenv("OPERATOR_IDS", "").split(",") if x.strip()}
PAGE = 6  # вопросов на странице
SYNC_HOURS = float(os.getenv("SYNC_HOURS", "24"))   # как часто сверяться с сайтом университета (0 — отключить)
LISTS_MINUTES = float(os.getenv("LISTS_MINUTES", "0"))  # как часто забирать конкурсные списки по ссылкам (0 — только со сверкой)

EMOJI = {
    "Поступление и сроки": "🎓", "Документы": "📄", "Баллы и конкурс": "🏆", "Стоимость и оплата": "💳",
    "Стипендии и скидки": "💰", "Общежитие": "🛏", "Армия и ВУЦ": "🎖", "Контакты": "📞",
    "Первые дни": "🚀", "Учёба": "📚", "Справки и Студофис": "📋", "Здоровье и поддержка": "🏥",
    "Практика и карьера": "💼", "Студенческая жизнь": "🎉", "Учёба и студенческая жизнь": "🎉", "Кампус и питание": "🍽", "Переводы и академ": "🔄",
    "Магистратура": "🎓", "Аспирантура и колледж": "🏫", "Иностранным абитуриентам": "🌍", "Иностранным студентам": "🌍",
}
AUD_TITLE = {faq.ABIT: "🎓 Абитуриенту", faq.STUD: "📚 Студенту"}
AUD_CODE = {"a": faq.ABIT, "s": faq.STUD}
CODE_OF = {v: k for k, v in AUD_CODE.items()}

items = faq.load()
progs = scores.load()
STATE: dict[int, dict] = {}   # состояние подбора программы по пользователю (в памяти)
OP_MODE: set[int] = set()     # операторы, у которых включена шпаргалка
dp = Dispatcher()


# ---------- клавиатуры ----------

def short(text: str, n: int = 58) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🏠 Меню"), KeyboardButton(text="📞 Контакты")]],
        resize_keyboard=True,
        input_field_placeholder="Выберите раздел или напишите вопрос",
    )


def dates_button() -> InlineKeyboardButton | None:
    """«📅 Сроки приёма»: по этапам из базы знаний, а если её нет — ответ из faq.csv."""
    if kb.get().deadlines:
        return btn("📅 Сроки приёма", "dl")
    dates = find_item("📅 Сроки приёма")
    return btn("📅 Сроки приёма", f"q:x:0:0:{dates.id}") if dates else None


def main_kb() -> InlineKeyboardMarkup:
    contacts_ = find_item("📞 Все важные контакты")
    rows = [[btn("🎓 Вопросы о поступлении", "a:a")],
            [btn("🧮 Подобрать программу", "g:0"), btn("📈 Проходные баллы", "p:m")]]
    if kb.get().programs:
        rows.append([btn("🏛 Программы и места", "pr:l"), btn("⚖️ Сравнить программы", "cmp:v")])
    rows.append([btn("🔢 Проверить приоритеты", "pz"), btn("🏁 Мои конкурсные списки", "l:")])
    rows.append([btn("✅ Мой чек-лист", "ck"), btn("🔔 Напоминания о сроках", "rm")])
    rows.append([btn("💸 Скидки", "ds")] + [b for b in (dates_button(),) if b])
    rows.append(([btn("📞 Контакты", f"q:x:0:0:{contacts_.id}")] if contacts_ else []) + [btn("📋 Мои документы", "d:")])
    rows.append([btn("🗓 Дни открытых дверей", "o")])
    return kb_(rows)


def topics_kb(aud: str) -> InlineKeyboardMarkup:
    names = faq.topics(items, aud)
    code = CODE_OF[aud]
    buttons = [btn(f"{EMOJI.get(t, '•')} {t}", f"t:{code}:{i}:0") for i, t in enumerate(names)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.insert(0, [btn("🔥 Частые вопросы", f"h:{code}")])
    if aud == faq.ABIT:
        rows.insert(1, [btn("📈 Проходные баллы", "p:m"), btn("🧮 Подобрать программу", "g:0")])
        rows.insert(2, [btn("🏛 Программы и места", "pr:l"), btn("🏁 Конкурсные списки", "l:")])
        rows.insert(3, [btn("📋 Мои документы", "d:"), btn("🖥 Подача через Госуслуги", "u:0")])
        row4 = [b for b in (dates_button(),) if b] + [btn("💸 Скидки", "ds"), btn("🗓 Дни открытых дверей", "o")]
        rows.insert(4, row4[:2])
        if len(row4) > 2:
            rows.insert(5, row4[2:])
    rows.append([btn("🏠 Меню", "m")])
    return kb_(rows)


def questions_kb(aud: str, ti: int, page: int) -> tuple[str, InlineKeyboardMarkup]:
    names = faq.topics(items, aud)
    topic = names[min(max(ti, 0), len(names) - 1)]  # после правки базы номер раздела в старой кнопке мог сдвинуться
    qs = faq.in_topic(items, aud, topic)
    pages = max(1, -(-len(qs) // PAGE))
    page = min(max(page, 0), pages - 1)
    code = CODE_OF[aud]
    rows = [[btn(short(it.question), f"q:{code}:{ti}:{page}:{it.id}")] for it in qs[page * PAGE:(page + 1) * PAGE]]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(btn("◀ Назад", f"t:{code}:{ti}:{page - 1}"))
        nav.append(btn(f"{page + 1}/{pages}", "noop"))
        if page < pages - 1:
            nav.append(btn("Вперёд ▶", f"t:{code}:{ti}:{page + 1}"))
        rows.append(nav)
    rows.append([btn("⬅ Разделы", f"a:{code}"), btn("🏠 Меню", "m")])
    hint = "Выберите вопрос 👇" if pages == 1 else f"Выберите вопрос 👇 · страница {page + 1} из {pages}"
    head = f"{EMOJI.get(topic, '•')} <b>{html.escape(topic)}</b>\n\n{hint}"
    return head, kb_(rows)


def rich(text: str) -> str:
    """Экранирует HTML и превращает **жирный** в <b>жирный</b>."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))


def find_item(prefix: str):
    return next((i for i in items if i.question.startswith(prefix)), None)


def dates_item_id() -> int | None:
    item = find_item("📅 Сроки приёма")
    return item.id if item is not None else None


def answer_text(it: faq.Item) -> str:
    crumb = f"{EMOJI.get(it.topic, '•')} <i>{html.escape(it.topic)}</i>"
    stale = f"\n\n{campaign.stale_note()}" if campaign.is_past() and campaign.mentions_dates(it.answer) else ""
    return (f"{crumb}\n<b>{html.escape(it.question)}</b>\n\n{rich(it.answer)}{stale}"
            "\n\n<i>Не нашли ответ? Напишите вопрос своими словами.</i>")


def related(it: faq.Item, n: int = 2) -> list[faq.Item]:
    ok = (faq.ABIT, faq.ALL)   # раздела для студентов нет: в «см. также» только вопросы поступающих
    pool = [x for x in items if x.topic == it.topic and x.id != it.id and x.audience in ok]
    pool.sort(key=lambda x: (x.audience != it.audience, x.id))
    return pool[:n]


# ответы базы, к которым есть пошаговый помощник: id вопроса → кнопка
EXTRA = {2: ("🖥 Пошагово через Госуслуги", "u:0"), 3: ("📋 Составить список документов для меня", "d:"),
         98: ("🗓 Ближайшие дни открытых дверей", "o"),
         6: ("🏛 Цены, места и баллы по программам", "pr:l"), 11: ("🏛 Все направления и программы", "pr:l"),
         17: ("🏛 Места по каждой программе", "pr:l"), 79: ("📅 Все сроки по этапам", "dl"),
         72: ("💸 Скидки и расчёт цены", "ds"), 105: ("💸 Скидки и расчёт цены", "ds"), 142: ("💸 Скидки и расчёт цены", "ds"),
         87: ("🏁 Мои конкурсные списки", "l:"), 140: ("🏁 Мои конкурсные списки", "l:"),
         141: ("⚖️ Сравнить программы", "cmp:v"), 13: ("🔔 Напомнить о сроке согласия", "rm"),
         155: ("✅ Чек-лист «После зачисления»", "ck:s:3"), 82: ("🔢 Проверить мои приоритеты", "pz"),
         144: ("🔢 Проверить мои приоритеты", "pz")}


def answer_kb(it: faq.Item, back: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    rows = []
    first = it.source.split()[0] if it.source else ""
    if first.startswith("http"):
        rows.append([InlineKeyboardButton(text="🔗 Открыть на сайте", url=first)])
    if it.id in EXTRA and (EXTRA[it.id][1] not in ("pr:l", "dl", "ds", "cmp:v", "pz") or kb.get().programs):
        rows.append([btn(*EXTRA[it.id])])
    rows.append([btn("👍 Помогло", f"f:+:{it.id}"), btn("👎 Не помогло", f"f:-:{it.id}")])
    for x in related(it):
        rows.append([btn(f"↳ {short(x.question, 54)}", f"q:x:0:0:{x.id}")])
    rows.append(back + [btn("🏠 Меню", "m")])
    return kb_(rows)


WELCOME = (
    "👋 <b>Привет! Я «Путеводитель абитуриента»</b>\n"
    "Отвечаю на вопросы поступающих в РАНХиГС и их родителей по официальным документам университета.\n\n"
    "🎓 <b>Поступление:</b> сроки, документы, баллы, оплата, общежитие, стипендии\n"
    "🧮 <b>Подбор программы</b> по баллам ЕГЭ и динамика проходных баллов\n"
    "🏛 <b>Программы:</b> места, цены, экзамены, сравнение, скидки\n"
    "🏁 <b>Конкурсные списки:</b> место и проход по приоритетам по уникальному коду\n"
    "🔢 <b>Приоритеты, чек-лист, напоминания о сроках</b> — чтобы ничего не упустить\n\n"
    "Выберите кнопку или <b>просто напишите вопрос</b>: "
    "<i>«когда подавать документы»</i>, <i>«у меня 250 баллов, пройду на платное на маркетинг?»</i>."
)


# ---------- команды и меню ----------

@dp.message(CommandStart())
async def start(m: Message) -> None:
    await m.answer("Главное меню всегда под рукой 👇", reply_markup=reply_kb())
    await m.answer(WELCOME, reply_markup=main_kb(), parse_mode="HTML")


@dp.message(Command("menu"))
@dp.message(F.text == "🏠 Меню")
async def menu(m: Message) -> None:
    stop_waiting(m.from_user.id)
    await m.answer(WELCOME, reply_markup=main_kb(), parse_mode="HTML")


@dp.message(Command("help"))
async def help_(m: Message) -> None:
    await m.answer(
        "<b>Как пользоваться</b>\n"
        "• Нажмите «Вопросы о поступлении» и выберите раздел — или просто напишите вопрос своими словами.\n"
        "• Напишите баллы ЕГЭ — <i>«русский 85, математика 72, обществознание 80»</i>: покажу, куда вы проходили "
        "бы по прошлому приёму. Баллы я запомню: они появятся в карточке каждой программы, а на "
        "<i>«пройду ли я на юрфак?»</i> отвечу без цифр. <i>«Забудь мои баллы»</i> — удалить.\n"
        "• Можно уточнять: после <i>«сколько стоит юрфак»</i> — <i>«а проходной?»</i>, <i>«а на заочке?»</i>.\n"
        "• Сравнение: <i>«что лучше юриспруденция или ГМУ»</i>.\n"
        "• «🔢 Проверить приоритеты», «✅ Мой чек-лист» и «🔔 Напоминания о сроках» — в меню.\n"
        "• Оценивайте ответы 👍 или 👎: так я становлюсь лучше.\n\n"
        "Я неофициальный справочник: данные — с сайта и из документов Академии, ссылка на источник — под ответом. "
        f"Если ответа нет, обратитесь: {html.escape(STAFF_CONTACT)}",
        parse_mode="HTML",
    )


@dp.message(Command("contacts"))
@dp.message(F.text == "📞 Контакты")
async def contacts(m: Message) -> None:
    it = find_item("📞 Все важные контакты") or next((i for i in items if i.topic == "Контакты"), None)
    storage.write(m.from_user.id, "menu", topic="Контакты")
    await m.answer(answer_text(it) if it else html.escape(STAFF_CONTACT), parse_mode="HTML",
                   reply_markup=kb_([[btn("🏠 Меню", "m")]]), disable_web_page_preview=True)


def stop_waiting(uid: int) -> None:
    """Пользователь ушёл в меню: больше не ждём от него баллов ЕГЭ или кода из конкурсных списков."""
    st = STATE.get(uid)
    if st:
        st["await"] = st["await_code"] = st["await_prio"] = False


@dp.callback_query(F.data == "m")
async def to_menu(c: CallbackQuery) -> None:
    stop_waiting(c.from_user.id)
    await edit_or_send(c, WELCOME, main_kb())
    await c.answer()


@dp.callback_query(F.data == "noop")
async def noop(c: CallbackQuery) -> None:
    await c.answer()


@dp.callback_query(F.data.startswith("a:"))
async def audience(c: CallbackQuery) -> None:
    aud = faq.ABIT   # раздела для студентов больше нет: старые кнопки «Я студент» ведут к поступлению
    await edit_or_send(c, f"<b>{AUD_TITLE[aud]}</b>\nВыберите раздел:", topics_kb(aud))
    await c.answer()


POPULAR = {
    faq.ABIT: ["📅 Сроки приёма", "Какие документы нужны для поступления?", "Как подать документы?",
               "Что такое согласие на зачисление", "Сколько стоит обучение?", "Как получить место в общежитии?",
               "Сколько направлений и программ можно выбрать?", "Что делать, если не прошёл на бюджет?"],
    faq.STUD: ["Как получить пропуск и студенческий билет?", "Как подключиться к Wi-Fi?", "Где смотреть расписание",
               "Как работает балльно-рейтинговая система", "Какая стипендия у первокурсников?",
               "Как получить справку об обучении?", "Как найти практику или стажировку?", "📞 Все важные контакты"],
}


@dp.callback_query(F.data.startswith("h:"))
async def popular(c: CallbackQuery) -> None:
    aud = AUD_CODE[c.data[2:]]
    found = [find_item(p) for p in POPULAR[aud]]
    rows = [[btn(short(it.question, 56), f"q:{CODE_OF[aud]}:h:0:{it.id}")] for it in found if it]
    rows.append([btn("⬅ Назад", f"a:{CODE_OF[aud]}"), btn("🏠 Меню", "m")])
    await edit_or_send(c, "🔥 <b>Частые вопросы</b>\n\nВыберите вопрос 👇", kb_(rows))
    await c.answer()


@dp.callback_query(F.data.startswith("t:"))
async def topic(c: CallbackQuery) -> None:
    _, code, ti, page = c.data.split(":")
    aud = AUD_CODE[code]
    text, markup = questions_kb(aud, int(ti), int(page))
    names = faq.topics(items, aud)
    if page == "0" and names:
        storage.write(c.from_user.id, "menu", topic=names[min(max(int(ti), 0), len(names) - 1)])
    await edit_or_send(c, text, markup)
    await c.answer()


@dp.callback_query(F.data.startswith("q:"))
async def question(c: CallbackQuery) -> None:
    _, code, ti, page, qid = c.data.split(":")
    it = next((i for i in items if i.id == int(qid)), None)
    if it is None:  # вопрос удалили или перенумеровали после правки базы, а кнопка осталась в старом сообщении
        await c.answer("Этот вопрос обновили. Откройте меню или напишите вопрос текстом.", show_alert=True)
        return
    storage.write(c.from_user.id, "answer", query=it.question, topic=it.topic, item_id=it.id)
    if code in AUD_CODE and ti == "h":
        back = [btn("⬅ Частые вопросы", f"h:{code}")]
    elif code in AUD_CODE:
        back = [btn("⬅ К разделу", f"t:{code}:{ti}:{page}")]
    else:
        back = []
    await edit_or_send(c, answer_text(it), answer_kb(it, back))
    await c.answer()


@dp.callback_query(F.data.startswith("f:"))
async def feedback(c: CallbackQuery) -> None:
    _, mark, qid = c.data.split(":")
    it = next((i for i in items if i.id == int(qid)), None)
    if it is None:
        await c.answer("Спасибо! Этот вопрос уже обновили.")
        return
    storage.write(c.from_user.id, "like" if mark == "+" else "dislike", query=it.question, topic=it.topic, item_id=it.id)
    await c.answer("Спасибо за оценку! 🙏" if mark == "+" else
                   f"Жаль. Уточните у сотрудников: {STAFF_CONTACT}", show_alert=mark == "-")



# ---------- проходные баллы ----------

def scores_menu_kb() -> InlineKeyboardMarkup:
    return kb_([[btn("📊 Общая динамика", "p:o")], [btn("📈 По направлениям", "p:l")],
               [btn("👥 Итоги приёма", "p:a")], [btn("🧮 Подобрать программу", "g:0")], [btn("⬅ Назад", "a:a"), btn("🏠 Меню", "m")]])


def scores_intro() -> str:
    return ("📈 <b>Проходные баллы РАНХиГС</b>\n\n"
            f"Официальные данные за {scores.YEARS[0]}–{scores.LAST} годы по программам бакалавриата и специалитета (Москва): "
            "как менялся проходной балл на бюджет и какой он на платное.\n\n"
            "<i>Это ориентир по прошлым годам, а не гарантия поступления.</i>")


def source_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="🔗 Источник на сайте", url=scores.SOURCE_URL)]


@dp.callback_query(F.data == "p:m")
async def scores_menu(c: CallbackQuery) -> None:
    storage.write(c.from_user.id, "menu", topic="Проходные баллы")
    await edit_or_send(c, scores_intro(), scores_menu_kb())
    await c.answer()


@dp.callback_query(F.data == "p:o")
async def scores_overall(c: CallbackQuery) -> None:
    await edit_or_send(c, scores.overall_text(progs),
                       kb_([source_row(), [btn("⬅ Назад", "p:m"), btn("🏠 Меню", "m")]]))
    await c.answer()


@dp.callback_query(F.data == "p:a")
async def admission_overall(c: CallbackQuery) -> None:
    storage.write(c.from_user.id, "answer", query="итоги приёма", topic="Проходные баллы")
    await edit_or_send(c, admission.overall_text(admission.load()),
                       kb_([[InlineKeyboardButton(text="🔗 Источник на сайте", url=admission.INFO_URL)],
                           [btn("⬅ Назад", "p:m"), btn("🏠 Меню", "m")]]))
    await c.answer()


@dp.callback_query(F.data == "p:l")
async def scores_directions(c: CallbackQuery) -> None:
    dirs = scores.directions(progs)
    buttons = [btn(short(d, 28), f"p:d:{i}") for i, d in enumerate(dirs)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("⬅ Назад", "p:m"), btn("🏠 Меню", "m")])
    await edit_or_send(c, "📈 <b>Выберите направление</b>", kb_(rows))
    await c.answer()


def direction_admission(d: str) -> str:
    block = admission.direction_block(admission.load(), d)
    return "\n\n" + block if block else ""


@dp.callback_query(F.data.startswith("p:d:"))
async def scores_direction(c: CallbackQuery) -> None:
    dirs = scores.directions(progs)
    i = int(c.data[4:])
    if not 0 <= i < len(dirs):
        await c.answer("Список направлений обновился, откройте его заново.", show_alert=True)
        return
    d = dirs[i]
    storage.write(c.from_user.id, "answer", query=f"проходные баллы: {d}", topic="Проходные баллы")
    await edit_or_send(c, scores.direction_text(progs, d) + direction_admission(d),
                       kb_([source_row(), [btn("⬅ Направления", "p:l"), btn("🏠 Меню", "m")]]))
    await c.answer()


# ---------- подбор программы ----------

PICK_HELP = (
    "🧮 <b>Подбор программы по баллам ЕГЭ</b>\n\n"
    "Напишите одним сообщением предметы и баллы, например:\n"
    "<code>математика 80, русский 85, обществознание 75</code>\n\n"
    "Можно писать сокращённо: <i>мат, рус, общ, инф, англ, ист, физ, хим, гео, лит, био</i>.\n\n"
    "Я сверю баллы с официальным перечнем вступительных испытаний РАНХиГС на 2026/27 год, минимальными баллами "
    "по предметам и проходными баллами прошлого приёма. Индивидуальные достижения (до 10 баллов) я не учитываю.\n\n"
    "Про одну программу можно спросить и в чате: <i>«у меня 250 баллов, пройду на платное на маркетинг?»</i>"
)


def state(uid: int) -> dict:
    if uid not in STATE:
        saved = storage.load_scores(uid) or {}
        STATE[uid] = {"scores": saved.get("scores") or {}, "total": saved.get("total"),
                      "base_math": saved.get("base_math", False), "basis": "бюджет", "await": False}
    st = STATE[uid]
    st.setdefault("await_code", False)
    st.setdefault("cmp", [])
    return st


def keep_scores(uid: int, scores_: dict | None, total: int | None, base_math: bool = False) -> None:
    """Запоминаем баллы: в памяти и в журнале, чтобы пережить перезапуск бота."""
    st = state(uid)
    if scores_ and len(scores_) >= 2:
        st["scores"], st["total"] = dict(scores_), None
    elif total is not None:
        st["scores"], st["total"] = {}, total
    else:
        return
    st["base_math"] = base_math
    try:
        storage.save_scores(uid, st["scores"], st["total"], base_math)
    except Exception:
        logging.exception("не удалось сохранить баллы")


def saved_profile(uid: int) -> dict | None:
    st = state(uid)
    if len(st.get("scores") or {}) >= 2 or st.get("total") is not None:
        return {"scores": st.get("scores") or {}, "total": st.get("total")}
    return None


def saved_text(uid: int) -> str:
    """Сохранённые баллы в виде текста для разбора: «русский 80, математика 70, …» или «260 баллов»."""
    prof = saved_profile(uid)
    if not prof:
        return ""
    if prof["scores"]:
        return ", ".join(f"{k} {v}" for k, v in prof["scores"].items())
    return f"{prof['total']} баллов"


def card_for(p, uid: int) -> str:
    text = programs.card(p)
    extra = chances.personal(p, saved_profile(uid))
    if extra:
        text = text + "\n\n" + "\n".join(extra)
    return program_qa.fit(text) if hasattr(program_qa, "fit") else text


@dp.callback_query(F.data == "g:e")
async def pick_edit(c: CallbackQuery) -> None:
    await pick_start(c)   # c.data == "g:e": просим баллы заново, даже если они сохранены


@dp.callback_query(F.data == "g:0")
async def pick_start(c: CallbackQuery) -> None:
    st = state(c.from_user.id)
    if c.data == "g:0" and len(st.get("scores") or {}) >= 2:
        st["await"], st["await_code"] = False, False   # баллы сохранены — сразу подбор, изменить можно кнопкой
        storage.write(c.from_user.id, "menu", topic="Подбор программы")
        text, markup = results_view(c.from_user.id, 0)
        await edit_or_send(c, text, markup)
        await c.answer()
        return
    st["await"], st["await_code"] = True, False
    storage.write(c.from_user.id, "menu", topic="Подбор программы")
    await edit_or_send(c, PICK_HELP, kb_([[btn("⬅ Назад", "a:a"), btn("🏠 Меню", "m")]]))
    await c.answer()


PAGE_RES = 7


FORMS = {"o": ("очная",), "oz": ("очно-заочная",), "z": ("заочная",), "a": ("очная", "очно-заочная", "заочная")}
FORM_TITLE = {"o": "Очная", "oz": "Очно-заочная", "z": "Заочная", "a": "Все формы"}
COSTS = {"0": None, "450": 450_000, "600": 600_000}
COST_TITLE = {"450": "до 450 тыс.", "600": "до 600 тыс.", "0": "Любая цена"}


def results_view(uid: int, page: int) -> tuple[str, InlineKeyboardMarkup]:
    st = state(uid)
    basis = st["basis"]
    fcode, ccode = st.get("form", "o"), st.get("cost", "0")
    res = picker.evaluate(st["scores"], basis, forms=FORMS[fcode])
    base = kb.get()
    card = {id(r): programs.find_program(r.program, r.form, r.code, base) for r in res}
    limit = COSTS[ccode]
    ok = [r for r in res if r.status != "missing"]
    by_cost = [r for r in ok if limit and card[id(r)] and card[id(r)].cost and card[id(r)].cost > limit]
    ok = [r for r in ok if r not in by_cost]
    miss = [r for r in res if r.status == "missing"]
    order = {k: i for i, (k, _) in enumerate(picker.GROUPS)}
    ok.sort(key=lambda r: (order[r.status], -(r.diff if r.diff is not None else -999), -r.total))
    pages = max(1, -(-len(ok) // PAGE_RES))
    page = min(max(page, 0), pages - 1)
    title = "бюджет" if basis == "бюджет" else "платное обучение"
    filt = FORM_TITLE[fcode].lower() + ("" if ccode == "0" else f", {COST_TITLE[ccode]}")
    lines = [f"🧮 <b>Подбор: {title}</b> · <i>{html.escape(filt)}</i>",
             f"Ваши баллы: {html.escape(picker.format_user(st['scores']))}"]
    if st.get("base_math"):
        lines.append(picker.BASE_NOTE)
    chunk = ok[page * PAGE_RES:(page + 1) * PAGE_RES]
    last = None
    prog_buttons = []
    for i, r in enumerate(chunk, page * PAGE_RES + 1):
        if r.status != last:
            lines.append(f"\n<b>{dict(picker.GROUPS)[r.status]}</b>")
            last = r.status
        picked = ", ".join(f"{picker.SHORT[o]} {b}" for o, b in r.picked)
        if r.diff is not None:
            cmp_ = f"сумма {r.total}, проходной {scores.LAST}: {r.passing} ({r.diff:+d})"
        elif r.quota_only:
            cmp_ = f"сумма {r.total}; в {scores.LAST} зачислены только БВИ/квота"
        else:
            cmp_ = f"сумма {r.total}; проходного балла для сравнения нет"
        form = "" if r.form == "очная" else f" ({r.form})"
        p = card[id(r)]
        info = ""
        if p:
            places = p.places_budget if basis == "бюджет" else p.places_paid
            info = f"\n  💳 {programs.thousands(p.cost)} в год · мест {'на бюджет' if basis == 'бюджет' else 'платно'}: " \
                   f"{places if places is not None else '—'}"
            prog_buttons.append(btn(short(f"{i}. {p.name}", 30), f"pr:p:{p.id}:g{page}"))
        lines.append(f"{i}. <b>{html.escape(short(r.program, 52))}</b>{form}\n  {r.code} · {html.escape(cmp_)}{info}\n"
                     f"  <i>{html.escape(picked)}</i>")
    if not ok:
        lines.append("По этим баллам и фильтрам нет программ, где хватает всех предметов и минимальных баллов."
                     + (" Попробуйте другую форму обучения или цену." if fcode != "a" or ccode != "0" else ""))
    if by_cost:
        lines.append(f"\nСкрыто фильтром по цене: {len(by_cost)}.")
    if miss:
        lines.append(f"\nЕщё {len(miss)} программ недоступны: не хватает предмета или минимального балла.")
    lines.append("\n<i>Проходной балл прошлого приёма — ориентир, в новой кампании он может измениться. Нажмите на программу, "
                 "чтобы открыть карточку и посчитать цену со скидкой.</i>")
    rows = [prog_buttons[i:i + 2] for i in range(0, len(prog_buttons), 2)]
    nav = []
    if page > 0:
        nav.append(btn("◀", f"g:r:{page - 1}"))
    nav.append(btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        nav.append(btn("▶", f"g:r:{page + 1}"))
    rows.append(nav)
    rows.append([btn(("✅ " if fcode == k else "") + t, f"g:f:{k}") for k, t in FORM_TITLE.items()][:2])
    rows.append([btn(("✅ " if fcode == k else "") + t, f"g:f:{k}") for k, t in FORM_TITLE.items()][2:])
    rows.append([btn(("✅ " if ccode == k else "") + t, f"g:c:{k}") for k, t in COST_TITLE.items()])
    other = ("договор", "💳 Платное") if basis == "бюджет" else ("бюджет", "🎓 Бюджет")
    rows += [[btn(other[1], f"g:b:{'d' if other[0] == 'договор' else 'b'}"), btn("✏️ Изменить баллы", "g:e")],
             [btn("📈 Проходные баллы", "p:m"), btn("🏠 Меню", "m")]]
    return "\n".join(lines), kb_(rows)


@dp.callback_query(F.data.startswith("g:f:") | F.data.startswith("g:c:"))
async def pick_filter(c: CallbackQuery) -> None:
    st = state(c.from_user.id)
    kind, val = c.data[2], c.data[4:]
    if kind == "f" and val in FORMS:
        st["form"] = val
    elif kind == "c" and val in COSTS:
        st["cost"] = val
    if not st["scores"]:
        await c.answer("Сначала напишите баллы ЕГЭ.", show_alert=True)
        return
    text, markup = results_view(c.from_user.id, 0)
    await edit_or_send(c, text, markup)
    await c.answer()


@dp.callback_query(F.data.startswith("g:r:"))
async def pick_page(c: CallbackQuery) -> None:
    text, markup = results_view(c.from_user.id, int(c.data[4:]))
    await edit_or_send(c, text, markup)
    await c.answer()


@dp.callback_query(F.data.startswith("g:b:"))
async def pick_basis(c: CallbackQuery) -> None:
    state(c.from_user.id)["basis"] = "договор" if c.data.endswith("d") else "бюджет"
    text, markup = results_view(c.from_user.id, 0)
    await edit_or_send(c, text, markup)
    await c.answer()


async def pick_with_text(m: Message) -> bool:
    """Если пользователь в режиме подбора и прислал баллы — показываем результат."""
    st = state(m.from_user.id)
    if not st["await"]:
        return False
    if chances.is_question(m.text) and program_qa.find(chances.strip_scores(m.text)):  # «русский 85 … — пройду на маркетинг?»
        st["await"] = False
        return False
    parsed = picker.parse_scores(m.text)
    if not parsed:
        if not re.search(r"\d", m.text) or chances.is_question(m.text):  # обычный вопрос или «пройду ли с 290»
            st["await"] = False
            return False
        await m.answer("Не нашёл баллов. Напишите, например: <code>математика 80, русский 85, обществознание 75</code>\n"
                       "Чтобы выйти из подбора, нажмите «🏠 Меню».", parse_mode="HTML")
        return True
    st["scores"], st["await"], st["base_math"] = parsed, False, picker.is_base_math(m.text)
    keep_scores(m.from_user.id, parsed, None, st["base_math"])
    storage.write(m.from_user.id, "answer", query=f"подбор: {picker.format_user(parsed)}", topic="Подбор программы")
    text, markup = results_view(m.from_user.id, 0)
    await m.answer(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    return True


def direction_by_text(text: str):
    """Находит направление в тексте запроса про проходной балл (по началу слов)."""
    stems = {w[:6] for w in re.findall(r"[а-яё]{4,}", text.lower())}
    stems -= {"проход", "баллы", "балл", "бюджет", "платно", "годам", "динами", "какой", "какие", "сколько"}
    hits = []
    for i, d in enumerate(scores.directions(progs)):
        dst = {w[:6] for w in re.findall(r"[а-яё]{4,}", d.lower())}
        if stems & dst:
            hits.append((i, d))
    return hits

# ---------- программы, сравнение, скидки, сроки (база знаний data/knowledge.xlsx) ----------

def no_kb_text() -> str:
    return ("Раздел пока не настроен: нет базы знаний data/knowledge.xlsx. Сведения о программах — на "
            "https://www.ranepa.ru/bakalavriat/napravleniya-i-programmy/")


@dp.callback_query(F.data == "pr:l")
async def programs_directions(c: CallbackQuery) -> None:
    base = kb.get()
    if not base.programs:
        await edit_or_send(c, no_kb_text(), kb_([[btn("🏠 Меню", "m")]]))
        await c.answer()
        return
    storage.write(c.from_user.id, "menu", topic="Программы и места")
    dirs = base.directions()
    buttons = [btn(short(f"{code} {d} ({n})", 40), f"pr:d:{code}") for code, d, n in dirs]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    n_cmp = len(state(c.from_user.id)["cmp"])
    rows.append([btn(f"⚖️ Сравнение ({n_cmp})", "cmp:v"), btn("💸 Скидки", "ds")])
    rows.append([btn("⬅ Абитуриенту", "a:a"), btn("🏠 Меню", "m")])
    text = (f"🏛 <b>Направления и программы (Москва, 2026)</b>\n\nНаправлений: {len(dirs)}, программ: {len(base.programs)}. "
            "В скобках — сколько программ внутри направления. В заявлении можно выбрать до 5 направлений, а программ "
            "внутри каждого — сколько угодно.\n\nВыберите направление 👇")
    await edit_or_send(c, text, kb_(rows))
    await c.answer()


@dp.callback_query(F.data.startswith("pr:d:"))
async def programs_in_direction(c: CallbackQuery) -> None:
    code = c.data[5:]
    ps = kb.get().in_direction(code)
    if not ps:
        await c.answer("Направление не найдено: база обновилась.", show_alert=True)
        return
    rows = [[btn(short(p.title + (f" · {p.cost // 1000} тыс. ₽" if p.cost else ""), 58), f"pr:p:{p.id}")] for p in ps]
    rows.append([btn("⬅ Направления", "pr:l"), btn("🏠 Меню", "m")])
    await edit_or_send(c, programs.direction_head(code, ps), kb_(rows))
    await c.answer()


def program_kb(p: kb.Program, uid: int) -> InlineKeyboardMarkup:
    rows = []
    links = [InlineKeyboardButton(text="🔗 Страница программы", url=p.url)] if p.url.startswith("http") else []
    if p.plan.startswith("http"):
        links.append(InlineKeyboardButton(text="📄 Учебный план", url=p.plan))
    if links:
        rows.append(links)
    st = state(uid)
    in_cmp = p.id in st["cmp"]
    rows.append([btn("✖️ Убрать из сравнения" if in_cmp else "⚖️ К сравнению", f"cmp:{'-' if in_cmp else '+'}:{p.id}"),
                 btn("🧮 Цена со скидкой", f"dc:{p.id}:0")])
    back = st.get("back")  # карточку открыли из подбора — первой идёт кнопка возврата к результатам
    rows.append(([btn("⬅ К подбору", back)] if back else []) + [btn("🏛 Направление" if back else "⬅ К направлению",
                                                                   f"pr:d:{p.code}"), btn("🏠 Меню", "m")])
    return kb_(rows)


@dp.callback_query(F.data.startswith("pr:p:"))
async def program_card(c: CallbackQuery) -> None:
    pid, _, src = c.data[5:].partition(":")
    st = state(c.from_user.id)
    if src.startswith("g"):        # из результатов подбора: запоминаем страницу, чтобы вернуться
        st["back"] = f"g:r:{src[1:] or 0}"
    elif src != "k":               # «k» — вернулись из расчёта цены, контекст сохраняем
        st["back"] = None
    p = kb.get().program(pid)
    if not p:
        await c.answer("Программа не найдена: база обновилась.", show_alert=True)
        return
    storage.write(c.from_user.id, "answer", query=f"программа: {p.title}", topic="Программы и места")
    await edit_or_send(c, card_for(p, c.from_user.id), program_kb(p, c.from_user.id))
    await c.answer()


@dp.callback_query(F.data.startswith("cmp:"))
async def compare_view(c: CallbackQuery) -> None:
    st = state(c.from_user.id)
    base = kb.get()
    st["cmp"] = [x for x in st["cmp"] if base.program(x)]
    parts = c.data.split(":")
    action = parts[1]
    if action in "+-" and len(parts) > 2:
        pid = parts[2]
        p = base.program(pid)
        if action == "+" and pid not in st["cmp"]:
            if len(st["cmp"]) >= 3:
                await c.answer("Сравнить можно до трёх программ: уберите одну.", show_alert=True)
                return
            st["cmp"].append(pid)
        elif action == "-" and pid in st["cmp"]:
            st["cmp"].remove(pid)
        n = len(st["cmp"])
        await c.answer(f"В сравнении: {n} из 3" + (". Откройте «⚖️ Сравнение»." if n >= 2 else ". Добавьте ещё программу."))
        if p:
            rows = program_kb(p, c.from_user.id).inline_keyboard
            rows.insert(-1, [btn(f"⚖️ Сравнение ({n})", "cmp:v")])
            await edit_or_send(c, card_for(p, c.from_user.id), kb_(rows))
        return
    if action == "c":
        st["cmp"] = []
    storage.write(c.from_user.id, "menu", topic="Сравнение программ")
    ps = [base.program(x) for x in st["cmp"]]
    rows = [[btn(f"✖️ {short(p.name, 40)}", f"cmp:-:{p.id}")] for p in ps]
    if ps:
        rows.append([btn("🗑 Очистить", "cmp:c")])
    rows.append([btn("🏛 Программы и места", "pr:l"), btn("🏠 Меню", "m")])
    await edit_or_send(c, programs.compare(ps), kb_(rows))
    await c.answer()


@dp.callback_query(F.data == "ds")
async def discounts_view(c: CallbackQuery) -> None:
    base = kb.get()
    if not base.discounts:
        await edit_or_send(c, no_kb_text(), kb_([[btn("🏠 Меню", "m")]]))
        await c.answer()
        return
    storage.write(c.from_user.id, "answer", query="скидки", topic="Стоимость и оплата")
    rows = []
    calc = base.settings.get("калькулятор скидок", "")
    if calc.startswith("http"):
        rows.append([InlineKeyboardButton(text="🔗 Официальный калькулятор скидок", url=calc)])
    rows.append([btn("🧮 Рассчитать цену программы", "pr:l")])
    rows.append([btn("⬅ Абитуриенту", "a:a"), btn("🏠 Меню", "m")])
    await edit_or_send(c, programs.discounts_text(base), kb_(rows))
    await c.answer()


@dp.callback_query(F.data.startswith("dc:"))
async def price_calc(c: CallbackQuery) -> None:
    _, pid, mask = c.data.split(":")
    base = kb.get()
    p = base.program(pid)
    if not p:
        await c.answer("Программа не найдена: база обновилась.", show_alert=True)
        return
    mask = int(mask)
    opts = programs.calc_discounts(base)
    rows = [[btn(("✅ " if mask >> i & 1 else "▫️ ") + short(d.kind, 50), f"dc:{pid}:{mask ^ (1 << i)}")]
            for i, d in enumerate(opts[:12])]
    calc = base.settings.get("калькулятор скидок", "")
    if calc.startswith("http"):
        rows.append([InlineKeyboardButton(text="🔗 Калькулятор программы лояльности", url=calc)])
    rows.append([btn("⬅ К программе", f"pr:p:{pid}:k"), btn("🏠 Меню", "m")])
    await edit_or_send(c, programs.price_text(p, base, mask), kb_(rows))
    await c.answer()


@dp.callback_query(F.data == "dl")
async def deadlines_view(c: CallbackQuery) -> None:
    base = kb.get()
    storage.write(c.from_user.id, "answer", query="сроки приёма", topic="Поступление и сроки")
    if not base.deadlines:
        dates = find_item("📅 Сроки приёма")
        if dates:
            mk = answer_kb(dates, [])
            mk.inline_keyboard.insert(0, [btn("🔔 Напоминать о сроках", "rm")])
            await edit_or_send(c, answer_text(dates), mk)
            await c.answer()
            return
    rows = [[btn("📋 Мои документы и сроки", "d:"), btn("🏁 Конкурсные списки", "l:")],
            [btn("🔔 Напоминать о сроках", "rm")],
            [btn("⬅ Абитуриенту", "a:a"), btn("🏠 Меню", "m")]]
    await edit_or_send(c, programs.deadlines_text(base), kb_(rows))
    await c.answer()


# ---------- конкурсные списки ----------

def lists_page() -> str:
    return kb.get().settings.get("страница конкурсных списков", "") or "https://www.ranepa.ru/bakalavriat/"


def lists_kb(uid: int, code: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    if code:
        sub = lists.subscription(uid)
        rows.append([btn("🔕 Не следить" if sub else "🔔 Следить за изменениями", "l:u" if sub else "l:s"),
                     btn("🔄 Обновить", "l:r")])
    rows.append([btn("ℹ️ Как считается", "l:h"), btn("✏️ Другой код", "l:c")])
    page = lists_page()
    if page.startswith("http"):
        rows.append([InlineKeyboardButton(text="🔗 Списки на сайте", url=page)])
    rows.append([btn("🏠 Меню", "m")])
    return kb_(rows)


def lists_offseason() -> str:
    base = kb.get()
    pub = [d for d in base.deadlines if "конкурсн" in d.event.lower() and "список" in d.event.lower()]
    when = "; ".join(f"{d.section.lower()} — {d.date}" for d in pub) or "бюджет — 27 июля, платное — 24 августа"
    year = base.settings.get("год кампании", "")
    return ("🏁 <b>Мои конкурсные списки</b>\n\n"
            "Здесь можно узнать своё место по уникальному коду поступающего: по каждой программе бот покажет место, "
            "проходите ли вы сейчас (✅) и по какому приоритету, и пришлёт уведомление, если статус изменится.\n\n"
            f"Сейчас конкурсных списков в боте нет. Списки публикуются во время приёмной кампании"
            f"{' ' + year if year else ''}: {when}.\n\n"
            "<i>Уникальный код присваивают Госуслуги при подаче заявления, он есть в заявлении и в личном кабинете "
            "поступающего.</i>")


def has_lists(ls) -> bool:
    return any(not g.error for g in ls.groups)


def code_status(ls, code: str) -> str:
    """Статус по коду; если списков в боте ещё нет — не «код не найден», а когда списки появятся и что делать."""
    if has_lists(ls):
        return lists.status_text(ls, code)
    base = kb.get()
    pub = [d for d in base.deadlines if "конкурсн" in d.event.lower() and "список" in d.event.lower()]
    when = "; ".join(f"{d.section.lower()} — {d.date}" for d in pub)
    return (f"🏁 <b>Код {html.escape(lists.norm_uid(code))} принят</b>\n\n"
            "Сейчас конкурсных списков нет: Академия публикует их во время приёмной кампании, после начала приёма "
            "документов, и обновляет до приказов о зачислении"
            + (f" (в прошлую кампанию: {html.escape(when)})" if when else "") + ".\n\n"
            "Нажмите «🔔 Следить за изменениями» — как только ваш код появится в загруженных списках, бот пришлёт место и "
            "проход по каждому приоритету. Место будет меняться до приказа: ориентируйтесь на последнее обновление.")


@dp.callback_query(F.data.startswith("l:"))
async def lists_entry(c: CallbackQuery) -> None:
    uid = c.from_user.id
    st = state(uid)
    action = c.data[2:]
    ls = lists.get()
    if action == "h":
        await edit_or_send(c, lists.HOW, lists_kb(uid, st.get("code")))
        await c.answer()
        return
    code = st.get("code") or lists.subscription(uid)
    if not has_lists(ls) and (action in ("", "c") or not code):
        # списков ещё нет, но код можно прислать уже сейчас: бот запомнит его и пришлёт место, когда списки появятся
        st["await_code"], st["await"] = True, False
        storage.write(uid, "menu", topic="Конкурсные списки")
        await edit_or_send(c, lists_offseason() + "\n\n✍️ <b>Отправьте свой код одним сообщением</b> — бот запомнит "
                              "его и пришлёт место, как только код появится в списках.", lists_kb(uid))
        await c.answer()
        return
    answered = False  # на одно нажатие Telegram принимает только один ответ
    if action == "s" and code:
        lists.subscribe(uid, code, lists.signature(ls, code))
        await c.answer("Готово: напишу, если по какой-то программе изменится, проходите вы или нет. Отключить — «🔕 Не следить».",
                       show_alert=True)
        answered = True
    elif action == "u":
        lists.unsubscribe(uid)
        await c.answer("Уведомления отключены, код удалён.")
        answered = True
    if action == "c" or not code:
        st["await_code"], st["await"] = True, False
        storage.write(uid, "menu", topic="Конкурсные списки")
        await edit_or_send(c, "🏁 <b>Мои конкурсные списки</b>\n\nОтправьте одним сообщением свой <b>уникальный код "
                              "поступающего</b> (из заявления на Госуслугах или личного кабинета) — или СНИЛС, если в "
                              f"списках указан он.\n\n<i>{html.escape(lists.summary(ls).splitlines()[0])}.</i>",
                           lists_kb(uid))
        if not answered:
            await c.answer()
        return
    if action == "r":
        ls = lists.reload()
    await edit_or_send(c, code_status(ls, code), lists_kb(uid, code))
    if not answered:
        await c.answer()


async def code_with_text(m: Message) -> bool:
    """Если ждём код из конкурсных списков и пришло похожее на код — показываем статус."""
    st = state(m.from_user.id)
    if not st["await_code"]:
        return False
    code = lists.norm_uid(m.text)
    if not re.fullmatch(r"[0-9a-zа-я]{4,20}", code) or not re.search(r"\d{4}", code):
        st["await_code"] = False  # это вопрос, а не код: обрабатываем как обычно
        return False
    st["await_code"], st["code"] = False, code
    storage.write(m.from_user.id, "answer", query="конкурсные списки: проверка кода", topic="Конкурсные списки")
    await m.answer(code_status(lists.get(), code), parse_mode="HTML", reply_markup=lists_kb(m.from_user.id, code))
    return True


async def notify_lists(bot: Bot) -> int:
    """После обновления списков — сообщения подписчикам, у которых изменился статус."""
    ls = lists.get()
    sent = 0
    for chat, code in lists.changed(ls):
        try:
            await bot.send_message(chat, "🔔 <b>В конкурсных списках изменения</b>\n\n" + lists.status_text(ls, code),
                                   parse_mode="HTML", reply_markup=lists_kb(chat, code))
            sent += 1
        except Exception:  # пользователь мог заблокировать бота
            logging.warning("не удалось отправить уведомление о списках %s", chat)
    return sent


@dp.message(Command("lists"))
async def lists_admin(m: Message) -> None:
    if m.from_user.id not in ADMINS:
        await m.answer("Конкурсные списки: кнопка «🏁 Мои конкурсные списки» в меню.", reply_markup=main_kb())
        return
    await m.answer(lists.summary(lists.reload()) + "\n\nЧтобы загрузить или обновить список, отправьте боту файл выгрузки "
                   "(XLSX, CSV или сохранённую HTML-страницу). Файл с тем же именем заменяет прежний. /lists_clear — убрать все списки.")


@dp.message(Command("lists_clear"))
async def lists_clear(m: Message) -> None:
    if m.from_user.id not in ADMINS:
        return
    n = sync.archive_lists()
    lists.reload()
    await m.answer(f"Списков убрано в архив (data/backup): {n}. Подписки абитуриентов сохранены.")


@dp.message(F.document)
async def lists_upload(m: Message) -> None:
    """Администратор присылает файл конкурсного списка — бот сохраняет его, перечитывает списки и оповещает подписчиков."""
    if m.from_user.id not in ADMINS:
        await m.answer("Файлы бот не принимает. Напишите вопрос текстом или выберите раздел.", reply_markup=main_kb())
        return
    name = m.document.file_name or "list.xlsx"
    if not name.lower().endswith(lists.EXT):
        await m.answer("Нужен файл XLSX, CSV или HTML с конкурсным списком.")
        return
    buf = io.BytesIO()
    await m.bot.download(m.document, destination=buf)
    data = buf.getvalue()
    g = lists.parse(name, data)
    if g.error:
        await m.answer(f"⚠️ {name}: {g.error}. Файл не сохранён.")
        return
    lists.save_file(name, data)
    ls = lists.reload()
    sent = await notify_lists(m.bot)
    await m.answer(f"✅ {name}: {g.name}, в списке {len(g.entries)}, мест {g.places if g.places is not None else 'не указано'}."
                   f"\nУведомлений отправлено: {sent}.\n\n{lists.summary(ls)}"[:4000])


# ---------- помощник по приоритетам ----------
PRIO_HELP = ("🔢 <b>Проверка приоритетов</b>\n\nНапишите программы в порядке желания — по одной в строке, до пяти. "
             "Первой — самую желанную. Если баллы ещё не сохранены, добавьте их первой строкой:\n\n"
             "<code>русский 85, математика 72, обществознание 80\n1. Маркетинг\n2. Международный бизнес\n"
             "3. Цифровое государство</code>\n\nБот покажет шансы по каждой программе и на какой приоритет вас "
             "зачислили бы по проходным прошлого приёма. Для платного добавьте слово «платное».")


@dp.callback_query(F.data == "pz")
async def priority_start(c: CallbackQuery) -> None:
    st = state(c.from_user.id)
    st["await_prio"], st["await"], st["await_code"] = True, False, False
    storage.write(c.from_user.id, "menu", topic="Приоритеты")
    await edit_or_send(c, PRIO_HELP, kb_([[btn("🏠 Меню", "m")]]))
    await c.answer()


async def priority_question(m: Message) -> bool:
    uid = m.from_user.id
    st = state(uid)
    waiting = st.pop("await_prio", False)
    numbered = re.search(r"(^|\n)\s*1\s*[.)][^\n]*\n\s*2\s*[.)]", m.text)   # «1. …\n2. …» — список приоритетов
    if not waiting and not chances.PRIO_ASK.search(m.text) and not numbered:
        return False
    try:
        ans = chances.priorities_answer(m.text, saved_profile(uid))
    except Exception:
        logging.exception("priorities")
        return False
    if not ans:
        if waiting and len(chances.split_programs(m.text)) <= 1 and not re.search(r"\?", m.text):
            st["await_prio"] = True
            await m.answer("Нужно хотя бы две программы — по одной в строке, в порядке желания.",
                           reply_markup=kb_([[btn("🏠 Меню", "m")]]))
            return True
        return False   # «как расставить приоритеты?» — ответ из базы вопросов
    given = picker.parse_scores(m.text)
    if len(given) >= 2 or chances.parse_total(m.text):
        keep_scores(uid, given if len(given) >= 2 else None,
                    None if len(given) >= 2 else chances.parse_total(m.text), picker.is_base_math(m.text))
    storage.write(uid, "answer", m.text, "Приоритеты")
    rows = [[btn(short(p.title, 58), f"pr:p:{p.id}")] for p in ans.programs[:5]]
    rows.append([btn("🔢 Проверить другой список", "pz"), btn("🧮 Подбор", "g:0")])
    rows.append([btn("🏠 Меню", "m")])
    await m.answer(ans.text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=kb_(rows))
    return True


# «пройду ли я на юрфак?», «куда я поступлю?» без цифр — подставляем сохранённые баллы
SAVED_ASK = re.compile(r"пройд(у|ешь|ем|ет)\b|прош[её]л\s+бы|прошла\s+бы|поступлю|шанс|хватит|возьмут|примут|попад[уё]\b|"
                       r"светит|получится\s+ли|смогу\s+ли|куда\s+(я\s+)?(могу|пройду|поступлю|попаду)|"
                       r"на\s+что\s+(я\s+)?могу|мои\s+шансы", re.I)


async def chance_question(m: Message) -> bool:
    """«У меня 293 балла, пройду ли я на платное на маркетинг» — сравнение с проходным последнего приёма."""
    uid = m.from_user.id
    text, used_saved = m.text, False
    if not re.search(r"\d", text) and SAVED_ASK.search(text) and saved_text(uid):
        text, used_saved = f"{text} {saved_text(uid)}", True
    try:
        ans = chances.answer(text)
    except Exception:
        logging.exception("chances")
        return False
    if not ans:
        return False
    if not used_saved:   # баллы из этого сообщения запоминаем для следующих вопросов
        given = picker.parse_scores(m.text)
        keep_scores(uid, given if len(given) >= 2 else None,
                    None if len(given) >= 2 else chances.parse_total(m.text), picker.is_base_math(m.text))
    if ans.pick:  # баллы по предметам без программы — показываем подбор
        st = state(uid)
        st["scores"], st["await"], st["base_math"] = ans.pick, False, picker.is_base_math(text)
        st["basis"] = "договор" if chances.basis_of(m.text) == ["договор"] else "бюджет"
        storage.write(uid, "answer", query=f"подбор: {picker.format_user(ans.pick)}", topic="Подбор программы")
        text, markup = results_view(uid, 0)
        await m.answer(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
        return True
    storage.write(uid, "answer", m.text, "Шансы на поступление")
    remember(uid, ans.programs, "", chance=text)
    rows = [[btn(short(p.title, 58), f"pr:p:{p.id}")] for p in ans.programs[:8]]
    rows.append([btn("🧮 Подобрать по баллам ЕГЭ", "g:0"), btn("🏠 Меню", "m")])
    body = ans.text
    if used_saved:
        body = ("<i>Беру сохранённые баллы. Чтобы изменить, напишите новые; чтобы удалить — «забудь мои баллы».</i>\n\n"
                + body)
    await m.answer(body, parse_mode="HTML", disable_web_page_preview=True, reply_markup=kb_(rows))
    return True


async def send_program_list(m: Message, ans, topic: str) -> None:
    """Ответ со списком программ: кнопки карточек (до 8) и меню."""
    storage.write(m.from_user.id, "answer", m.text, topic)
    rows = [[btn(short(p.title, 58), f"pr:p:{p.id}")] for p in ans.programs[:8]]
    rows.append([btn("🏛 Все направления", "pr:l"), btn("🏠 Меню", "m")])
    await m.answer(ans.text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=kb_(rows))


async def list_question(m: Message) -> bool:
    """«Где поступить без математики», «что такое ИОН» — программы по предмету ЕГЭ или по институту."""
    try:
        ans = (program_qa.exam_subject_answer(m.text) or program_qa.extremes_answer(m.text)
               or program_qa.compare_answer(m.text))
        if not ans and not re.search(r"телефон|почт|e-?mail|контакт|связат|позвонить|звонить|адрес|написать",
                                     m.text.lower()):   # контакты института — в базе вопросов
            ans = program_qa.institute_answer(m.text)
    except Exception:
        logging.exception("list_question")
        return False
    if not ans:
        return False
    await send_program_list(m, ans, "Программы и места")
    return True


async def program_question(m: Message) -> bool:
    """«Сколько стоит юрфак», «какие экзамены на бизнес-информатику» — ответ из базы знаний о программах."""
    try:
        ans = program_qa.answer(m.text)
    except Exception:  # ошибка в разборе не должна мешать обычному поиску по базе вопросов
        logging.exception("program_qa")
        return False
    if not ans:
        return False
    its = program_qa.intents(m.text)
    # проходные по направлению целиком — подробная динамика из раздела «Проходные баллы»
    if "passing" in its and ans.code and len(ans.programs) > 1:
        d = ans.programs[0].direction
        if d in scores.directions(progs):
            storage.write(m.from_user.id, "answer", m.text, "Проходные баллы")
            await m.answer(scores.direction_text(progs, d) + direction_admission(d), parse_mode="HTML",
                           reply_markup=kb_([source_row(), [btn("🏛 Программы направления", f"pr:d:{ans.code}")],
                                             [btn("📈 Другие направления", "p:l"), btn("🏠 Меню", "m")]]))
            return True
    storage.write(m.from_user.id, "answer", m.text, "Программы и места")
    remember(m.from_user.id, ans.programs, ans.code, query=m.text)
    rows = []
    if len(ans.programs) == 1:
        p = ans.programs[0]
        rows.append([btn("📋 Карточка программы", f"pr:p:{p.id}"), btn("🧮 Цена со скидкой", f"dc:{p.id}:0")])
        rows.append([btn("⚖️ К сравнению", f"cmp:+:{p.id}"), btn("🏛 Направление", f"pr:d:{p.code}")])
    else:
        rows += [[btn(short(p.title, 58), f"pr:p:{p.id}")] for p in ans.programs[:8]]
        if ans.code:
            rows.append([btn("🏛 Все программы направления", f"pr:d:{ans.code}")])
        else:
            rows.append([btn("🏛 Все направления", "pr:l")])
    rows.append([btn("🏠 Меню", "m")])
    text = ans.text + (chances.HINT if chances.needs_hint(m.text) and len(ans.text) < 3700 else "")
    await m.answer(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=kb_(rows))
    return True


def program_by_text(text: str):
    """Программа из базы знаний, все значимые слова названия которой есть в запросе («проходной на маркетинг»)."""
    stems = {w[:6] for w in re.findall(r"[а-яё]{4,}", text.lower())}
    best = None
    for p in kb.get().programs:
        words = {w[:6] for w in re.findall(r"[а-яё]{4,}", p.name.lower())}
        if words and words <= stems and p.form == "очная" and (best is None or len(words) > len(best[0])):
            best = (words, p)
    return best[1] if best else None


def is_scores_question(low: str) -> bool:
    """«проходной балл», «проходные на юрфак» — да; «где проходная», «проходной пункт» — нет."""
    if "проходн" not in low or re.search(r"проходн(ая|ую|ой\s+пункт|ой\s+корпус)|приоритет", low):
        return False
    return "балл" in low or re.search(r"проходн(ой|ые|ых|ого)\b", low) is not None


# ---------- администратор ----------

@dp.message(Command("stats"))
async def stats(m: Message) -> None:
    if m.from_user.id in ADMINS:
        await m.answer(storage.stats())


@dp.message(Command("week"))
async def week_now(m: Message) -> None:
    if m.from_user.id in ADMINS:
        await m.answer(storage.weekly())   # отчёт за 7 дней сейчас, не дожидаясь понедельника


@dp.message(Command("misses"))
async def misses(m: Message) -> None:
    """Таблица вопросов без уверенного ответа за 30 дней: по ней сотрудник дополняет базу."""
    if m.from_user.id not in ADMINS:
        return
    n, data = storage.unanswered_csv()
    if not n:
        await m.answer("За последние 30 дней вопросов без ответа нет.")
        return
    await m.answer_document(BufferedInputFile(data, "voprosy_bez_otveta.csv"),
                            caption=f"Вопросов без уверенного ответа за 30 дней: {n}. Откройте в Excel; "
                                    "порядок работы — в инструкции для сотрудников.")


async def apply_sync(bot: Bot, notify: bool = True) -> str:
    """Сверка с официальным сайтом: обновляет данные, перечитывает их и сообщает администраторам об изменениях."""
    global items, progs
    text, attention = await sync.run_sync()
    items, progs = faq.load(), scores.load()
    kb.reload()
    if sync.LISTS_UPDATED.pop("changed", False):
        await notify_lists(bot)
    if attention and notify:
        for admin in ADMINS:
            try:
                await bot.send_message(admin, text[:4000])
            except Exception:  # администратор мог не нажимать «Start» у бота
                logging.warning("не удалось отправить отчёт администратору %s", admin)
    return text


async def sync_loop(bot: Bot) -> None:
    if SYNC_HOURS <= 0:
        return
    await asyncio.sleep(60)
    while True:
        try:
            logging.info("sync: %s", (await apply_sync(bot)).splitlines()[0])
        except Exception:
            logging.exception("sync: ошибка")
        await asyncio.sleep(SYNC_HOURS * 3600)


@dp.message(Command("sync"))
async def sync_now(m: Message) -> None:
    if m.from_user.id in ADMINS:
        await m.answer("Сверяюсь с сайтом университета, это займёт около минуты…")
        await m.answer((await apply_sync(m.bot, notify=False))[:4000])


@dp.message(Command("sources"))
async def sources(m: Message) -> None:
    if m.from_user.id in ADMINS:
        await m.answer(sync.status_text())


@dp.message(Command("reload"))
async def reload(m: Message) -> None:
    global items, progs
    if m.from_user.id in ADMINS:
        items, progs = faq.load(), scores.load()
        base = kb.reload()
        ls = lists.reload()
        await m.answer(f"Загружено вопросов: {len(items)}\nБаза знаний: программ {len(base.programs)}, сроков "
                       f"{len(base.deadlines)}, скидок {len(base.discounts)}\nКонкурсных списков: "
                       f"{sum(1 for g in ls.groups if not g.error)}")


# ---------- шпаргалка для операторов ----------

def op_view(it: faq.Item, score: float, clear: bool, others: list) -> tuple[str, InlineKeyboardMarkup]:
    flagged = cheatsheet.flagged_ids(sync._load_state())
    rows = [[InlineKeyboardButton(text="🔗 Открыть источник", url=u)]
            for u in it.source.split()[:1] if u.startswith("http")]
    rows += [[btn(f"↳ {short(x.question, 54)}", f"op:{x.id}:{s:.0f}")] for x, s in others if x.id != it.id]
    return cheatsheet.card(it, score, clear, flagged), kb_(rows)


async def op_search(m: Message, text: str) -> None:
    found = faq.search(items, text, limit=4)
    if not found:
        storage.write(m.from_user.id, "op_miss", text)
        await m.answer(cheatsheet.not_found(STAFF_CONTACT), parse_mode="HTML")
        return
    it, score = found[0]
    storage.write(m.from_user.id, "op", text, it.topic, it.id, score)
    body, markup = op_view(it, score, faq.is_clear(found), found[1:])
    await m.answer(body, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)


@dp.message(Command("op"))
async def op_toggle(m: Message) -> None:
    uid = m.from_user.id
    if uid not in OPERATORS:
        return
    if uid in OP_MODE:
        OP_MODE.discard(uid)
        await m.answer("Режим оператора выключен: бот снова отвечает как абитуриенту.", reply_markup=main_kb())
    else:
        OP_MODE.add(uid)
        await m.answer(cheatsheet.HELP, parse_mode="HTML")


@dp.message(Command("f"))
async def op_find(m: Message) -> None:
    if m.from_user.id not in OPERATORS:
        return
    query = (m.text or "").partition(" ")[2].strip()
    if not query:
        await m.answer("Напишите вопрос после команды, например: /f можно ли подать документы почтой")
        return
    await op_search(m, query)


@dp.callback_query(F.data.startswith("op:"))
async def op_other(c: CallbackQuery) -> None:
    if c.from_user.id not in OPERATORS:
        await c.answer()
        return
    _, qid, score = c.data.split(":")
    it = next((i for i in items if i.id == int(qid)), None)
    if it:
        body, markup = op_view(it, float(score), True, [])
        await c.message.answer(body, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    await c.answer()


# ---------- свободный текст ----------

class _Part:
    """Один вопрос из сообщения, где их несколько: та же переписка, другой текст."""
    is_part = True

    def __init__(self, m, text: str):
        self._m, self.text = m, text

    def __getattr__(self, name):
        return getattr(self._m, name)


def split_questions(text: str) -> list[str]:
    """«Сколько стоит общежитие? И когда подавать документы?» → два вопроса. Баллы и «а если…» не дробим: без
    соседней части они теряют смысл."""
    if re.search(r"\d{2,}", text):
        return []
    parts = [p.strip(" ,.;!-—") for p in re.split(r"\?+", text)]
    parts = [re.sub(r"^(и|а)\s+", "", p, flags=re.I) for p in parts if p]
    if len(parts) < 2 or len(parts) > 4:
        return []
    if any(len(p.split()) < 3 or re.match(r"(если|тогда|то\s|и\s+что|что\s+тогда|почему|зачем)", p, re.I) for p in parts):
        return []
    return parts


@dp.message(F.text)
async def free_text_entry(m: Message) -> None:
    parts = split_questions(m.text)
    if not parts:
        await free_text(m)
        return
    for p in parts:
        await free_text(_Part(m, p))


# ---------- продолжение разговора: «сколько стоит юрфак?» → «а проходной?», «а с 250?», «а на платное?» ----------
CTX_TTL = 15 * 60
FOLLOW_START = re.compile(r"^\W*(а|и|ну\s+а|а\s+ещ[её]|ещ[её])\b", re.I)
FOLLOW_ONLY = re.compile(r"^\W*(а\s+)?(сколько\s+)?(стоит|стоимость|цена|цены|проходн\w*|экзамен\w*|предмет\w*|места|мест|"
                         r"бюджет\w*|платн\w*|скидк\w*|дисциплин\w*|учебн\w*\s+план\w*|кем\s+работать|срок\w*\s+обучени\w*)"
                         r"(\s+(балл\w*|ест\w*|какие|какой))?\W*$", re.I)
FOLLOW_BASIS = re.compile(r"^\W*(а\s+)?(на\s+|если\s+на\s+)?(платн\w*|платк\w*|договор|бюджет\w*|заочн\w*|заочк\w*|очно-заочн\w*|вечерн\w*)\W*$", re.I)
GENERIC_FAQ = {4, 5, 6, 17, 72, 77, 88, 105, 148}   # общие ответы, которые уступают ответу о названной ранее программе


def remember(uid: int, ps: list, code: str = "", chance: str = "", query: str = "") -> None:
    st = state(uid)
    ref = ps[0].name if len(ps) == 1 else code or (program_qa.strip_intents(query) if query else "")
    if ref:
        st["ctx"] = (ref, time.time(), query)
    if chance:
        st["last_chance"] = (chance, time.time())


async def follow_up(m: Message) -> bool:
    st = state(m.from_user.id)
    now = time.time()
    ctx = st.get("ctx") if st.get("ctx") and now - st["ctx"][1] < CTX_TTL else None
    last = st.get("last_chance") if st.get("last_chance") and now - st["last_chance"][1] < CTX_TTL else None
    text = m.text.strip()
    if len(text.split()) > 7 or not (ctx or last):
        return False
    if last and FOLLOW_BASIS.match(text):   # «а на платное?» после «пройду ли с 260 на юрфак»
        return await chance_question(_Part(m, f"{last[0]} {text}"))
    total = chances.parse_total(text)
    if last and total and len(text.split()) <= 4:   # «а с 250?» — тот же вопрос с другой суммой
        prev = re.sub(r"(?<!\d)\d{3}(?!\d)", str(total), last[0], count=1)
        if prev != last[0] and await chance_question(_Part(m, prev)):
            return True
    if not ctx or program_qa.find(text):
        return False
    if FOLLOW_BASIS.match(text) and ctx[2]:   # «проходной на психологию» → «а на заочке?»
        return await program_question(_Part(m, f"{ctx[2]} {text}"))
    if not (FOLLOW_START.match(text) or FOLLOW_ONLY.match(text)):
        return False
    found = faq.search(items, text)
    if faq.is_clear(found) and found[0][0].id not in GENERIC_FAQ:
        return False   # «а сколько стоит общежитие?» — новый вопрос, а не продолжение
    joined = f"{text} {ctx[0]}"
    if chances.parse_total(text) or picker.parse_scores(text):   # «а с 250?»
        if await chance_question(_Part(m, f"пройду ли {text} на {ctx[0]}")):
            return True
    if program_qa.intents(text):
        return await program_question(_Part(m, joined))
    return False


async def free_text(m: Message) -> None:
    await m.bot.send_chat_action(m.chat.id, "typing")
    if m.from_user.id in OP_MODE and m.from_user.id in OPERATORS:
        await op_search(m, m.text)
        return
    if await code_with_text(m):
        return
    if await pick_with_text(m):
        return
    low = m.text.lower()
    if "подобр" in low and ("программ" in low or "балл" in low):
        state(m.from_user.id)["await"] = True
        await m.answer(PICK_HELP, parse_mode="HTML")
        return
    if await priority_question(m):
        return
    if await follow_up(m):
        return
    if await chance_question(m):
        return
    if await list_question(m):
        return
    if (program_qa.SHORT_TOPIC.match(m.text) or program_qa.CAREER_TOPIC.search(m.text)) and (topic := program_qa.topic_answer(m.text)) is not None:
        await send_program_list(m, topic, "Программы и места")   # «есть ли медицина?» — о программах, не о справке
        return
    if await program_question(m):
        return
    if is_scores_question(low):
        hits = direction_by_text(m.text)
        if len(hits) == 1:
            await m.answer(scores.direction_text(progs, hits[0][1]), parse_mode="HTML",
                           reply_markup=kb_([source_row(), [btn("📈 Другие направления", "p:l"), btn("🏠 Меню", "m")]]))
            return
        prog = program_by_text(m.text) if not hits else None
        if prog:
            await m.answer(card_for(prog, m.from_user.id), parse_mode="HTML", disable_web_page_preview=True,
                           reply_markup=program_kb(prog, m.from_user.id))
            return
        if len(hits) > 1:
            await m.answer("Уточните направление:", reply_markup=kb_(
                [[btn(short(d, 40), f"p:d:{i}")] for i, d in hits[:8]] + [[btn("🏠 Меню", "m")]]))
            return
        await m.answer(scores_intro(), reply_markup=scores_menu_kb(), parse_mode="HTML")
        return
    if await service_message(m):
        return
    reply = faq.small_talk(m.text)
    if reply:
        storage.write(m.from_user.id, "chat", m.text)
        await m.answer(reply, reply_markup=main_kb())
        return
    found = faq.search(items, m.text)
    uid = m.from_user.id
    clear = faq.is_clear(found)
    if clear:
        it, score = found[0]
        storage.write(uid, "answer", m.text, it.topic, it.id, score)
        await m.answer(answer_text(it), reply_markup=answer_kb(it, []), parse_mode="HTML",
                       disable_web_page_preview=True)
    elif (topic := program_qa.topic_answer(m.text)) is not None:
        # «есть ли программирование», «хочу стать дипломатом» — программы по теме, если база вопросов не уверена
        await send_program_list(m, topic, "Программы и места")
    elif found:
        storage.write(uid, "suggest", m.text, found[0][0].topic, found[0][0].id, found[0][1])
        rows = [[btn(f"{EMOJI.get(it.topic, '•')} {short(it.question, 52)}", f"q:x:0:0:{it.id}")] for it, _ in found]
        rows.append([btn("🏠 Меню", "m")])
        await m.answer("Возможно, вас интересует:", reply_markup=kb_(rows))
    else:
        storage.write(uid, "miss", m.text)
        await m.answer(
            "🤔 Не нашёл точного ответа. Попробуйте переформулировать вопрос или выберите раздел.\n\n"
            f"Если нужен человек: {html.escape(STAFF_CONTACT)}. Ваш вопрос записан, я добавлю ответ.",
            reply_markup=main_kb(), parse_mode="HTML",
        )


# ---------- служебные реплики: «меню», «позовите человека», «я абитуриент», «мой код 123-456-789», «не помог» ----------
SRV_MENU = re.compile(r"(главное\s+)?меню|в\s+меню|назад|в\s+начало|начать|старт|start|help|помощь|помоги(те)?|справка|"
                      r"разделы|что\s+ты\s+можешь|как\s+(тобой\s+)?пользоваться")
SRV_HUMAN = re.compile(r"(?<!нужен ли )(?<!нужна ли )(позов|позвать|соедин|переключ|поговорить|связать\w*|нуж[её]н|дайте)\w*.{0,20}"
                       r"(\bчеловек\w*|оператор\w*|живо\w+\s+(человек|сотрудник)\w*|сотрудник\w*\s+приемн)"
                       r"|^(оператор|человек|живой\s+человек|менеджер|консультант)\W*$")
SRV_ABIT = re.compile(r"(я\s+)?(абитуриент\w*|родител\w*|мама|папа|школьни\w*|выпускни\w*|поступающ\w*|одиннадцатиклассни\w*)"
                      r"|(я\s+)?хочу\s+(к\s+вам\s+)?поступ\w*(\s+(к\s+вам|в\s+академию|в\s+ранхигс|в\s+ранх))?"
                      r"|(хочу\s+)?учиться\s+(у\s+вас|в\s+академии|в\s+ранхигс|в\s+ранх)|поступлени[ея]|бакалавриат|абитура")
SRV_STUD = re.compile(r"(я\s+)?(студент\w*|первокурсни\w*|учусь\s+(у\s+вас|в\s+академии|здесь))")
SRV_BAD = re.compile(r"не\s+помог\w*|не\s+то\b|не\s+понял\w*|тупо\w*|бесполезн\w*|ерунд\w*|бред|"
                     r"не\s+отвечаешь|ничего\s+не\s+понятно|не\s+понимаешь")
SRV_THANKS = re.compile(r"(спасибо|спс|благодарю|пасиб\w*|сенкс|thanks?)\b")
SRV_REMIND = re.compile(r"напомина\w*|напомни\w*|(включи|подпиши)\w*.{0,15}(уведомлен|оповещен)")
SRV_REMIND_OFF = re.compile(r"(отключи|выключи|отпиши|не\s+надо|хватит|убери|стоп)\w*.{0,15}(напомина|уведомлен|оповещен)")
SRV_CHECK = re.compile(r"(мой\s+|открой\s+|покажи\s+)?(чек-?лист|чеклист|список\s+дел|что\s+мне\s+сделать\s+дальше|"
                       r"что\s+дальше\s+делать|какой\s+следующий\s+шаг)(\s+поступлени\w*|\s+поступающего)?")
SRV_FORGET = re.compile(r"(забудь|удали\w*|сотри|очисти\w*|сбрось|убери)\s+(\w+\s+)?(мои\s+)?(балл\w*|результат\w*)")
SRV_MY = re.compile(r"(мои|сохраненн\w*|какие\s+у\s+(тебя|вас)\s+мои)\s+(балл\w*|результат\w*)(\s+егэ)?")
SRV_CODE = re.compile(r"(код|снилс)\D{0,30}?(\d[\d\s-]{5,16}\d)")


@dp.callback_query(F.data == "sc:x")
async def forget_scores_btn(c: CallbackQuery) -> None:
    storage.forget_scores(c.from_user.id)
    st = state(c.from_user.id)
    st["scores"], st["total"], st["base_math"] = {}, None, False
    await edit_or_send(c, "Сохранённые баллы удалены.", main_kb())
    await c.answer()


async def service_message(m: Message) -> bool:
    """Короткие служебные реплики, которые не являются вопросами о поступлении."""
    low = " ".join(m.text.lower().replace("ё", "е").split()).strip(" .!?,)")
    words = low.split()
    uid = m.from_user.id
    code = SRV_CODE.search(low)
    if code and len(words) <= 14:   # «мой код 123-456-789, какое у меня место»
        c = lists.norm_uid(code.group(2))
        st = state(uid)
        st["await_code"], st["code"] = False, c
        storage.write(uid, "answer", query="конкурсные списки: проверка кода", topic="Конкурсные списки")
        await m.answer(code_status(lists.get(), c), parse_mode="HTML", reply_markup=lists_kb(uid, c))
        return True
    if SRV_REMIND_OFF.search(low) and len(words) <= 8:
        reminders.unsubscribe(m.chat.id)
        await m.answer("🔕 Напоминания отключены.", reply_markup=remind_kb(False))
        return True
    if SRV_REMIND.search(low) and len(words) <= 8 and not re.search(r"\?$|когда|сколько", m.text):
        sub = reminders.subscription(m.chat.id)
        await m.answer(reminders.plan(sub) if sub else "🔔 Включить напоминания о сроках приёма?",
                       parse_mode="HTML", reply_markup=remind_kb(bool(sub)))
        return True
    if SRV_CHECK.fullmatch(low):
        text, mk = checklist_view(uid, reminders.current_stage(uid))
        await m.answer(text, parse_mode="HTML", reply_markup=mk)
        return True
    if SRV_FORGET.search(low) and len(words) <= 8:
        storage.forget_scores(uid)
        st = state(uid)
        st["scores"], st["total"], st["base_math"] = {}, None, False
        await m.answer("Готово: сохранённые баллы удалены. Чтобы бот снова учитывал их, просто напишите баллы.",
                       reply_markup=main_kb())
        return True
    if SRV_MY.fullmatch(low):
        prof = saved_profile(uid)
        if not prof:
            await m.answer("Сохранённых баллов нет. Напишите их, например: «русский 80, математика 70, "
                           "обществознание 75» — бот запомнит и будет учитывать в карточках программ.")
        else:
            label = picker.format_user(prof["scores"]) if prof["scores"] else f"сумма {prof['total']}"
            await m.answer(f"🧮 Сохранённые баллы: <b>{html.escape(label)}</b>\n\nИх видно в карточке каждой "
                           "программы; на «пройду ли я на …» бот отвечает по ним. Изменить — напишите новые баллы, "
                           "удалить — «забудь мои баллы».", parse_mode="HTML",
                           reply_markup=kb_([[btn("🧮 Подбор по этим баллам", "g:0"), btn("🗑 Забыть баллы", "sc:x")],
                                             [btn("🏠 Меню", "m")]]))
        return True
    if len(words) > 6:
        return False
    if SRV_HUMAN.search(low) and not re.search(r"нуж\w*\s+ли\b", low):
        storage.write(uid, "chat", m.text)
        await m.answer("👩‍💼 Живой человек — в приёмной комиссии: " + html.escape(STAFF_CONTACT) + ".\n\n"
                       "Контакты приёмных подкомиссий институтов — кнопка ниже. А я отвечу сразу, если напишете вопрос "
                       "своими словами.", parse_mode="HTML",
                       reply_markup=kb_([[btn("📞 Все контакты", f"q:x:0:0:{find_item('📞 Все важные контакты').id}")]
                                         if find_item("📞 Все важные контакты") else [] ] + [[btn("🏠 Меню", "m")]]))
        return True
    if SRV_MENU.fullmatch(low):
        stop_waiting(uid)
        await m.answer(WELCOME, reply_markup=main_kb(), parse_mode="HTML")
        return True
    if SRV_ABIT.fullmatch(low):
        storage.write(uid, "chat", m.text)
        await m.answer(f"<b>{AUD_TITLE[faq.ABIT]}</b>\nВыберите раздел или напишите вопрос своими словами — например, "
                       "«сколько стоит юрфак» или «русский 80, математика 70, обществознание 75 — куда пройду?».",
                       reply_markup=topics_kb(faq.ABIT), parse_mode="HTML")
        return True
    if SRV_STUD.fullmatch(low):
        storage.write(uid, "chat", m.text)
        await m.answer("Этот бот — для поступающих. Об учёбе спросите в личном кабинете студента или Студенческом "
                       "офисе; если вопрос о поступлении, переводе или общежитии — напишите его, отвечу.",
                       reply_markup=main_kb(), parse_mode="HTML")
        return True
    if SRV_BAD.search(low) and len(words) <= 3:
        storage.write(uid, "miss", m.text)
        await m.answer("Извините, что не получилось 🙏 Попробуйте спросить иначе — короче и с ключевым словом "
                       "(«общежитие», «проходной на юрфак», «сроки подачи»). Если нужен человек: "
                       + html.escape(STAFF_CONTACT) + ".", reply_markup=main_kb(), parse_mode="HTML")
        return True
    if SRV_THANKS.match(low) and len(words) <= 5:
        storage.write(uid, "chat", m.text)
        await m.answer("Пожалуйста! Если появятся ещё вопросы — пишите 🙂", reply_markup=main_kb())
        return True
    return False


async def lists_loop(bot: Bot) -> None:
    """В приёмную кампанию списки меняются несколько раз в день: забираем их по ссылкам чаще, чем идёт общая сверка."""
    if LISTS_MINUTES <= 0:
        return
    await asyncio.sleep(120)
    while True:
        try:
            await asyncio.to_thread(sync.update_lists)
        except Exception:
            logging.exception("lists: ошибка")
        if sync.LISTS_UPDATED.pop("changed", False):
            await notify_lists(bot)
        await asyncio.sleep(LISTS_MINUTES * 60)


async def setup_profile(bot: Bot) -> None:
    """Меню команд и описание бота в Telegram: их видит каждый, кто откроет бота по ссылке."""
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="menu", description="Меню разделов"),
            BotCommand(command="lists", description="Мои конкурсные списки"),
            BotCommand(command="contacts", description="Контакты приёмной комиссии"),
            BotCommand(command="help", description="Как пользоваться ботом"),
        ])
        await bot.set_my_short_description("Ответы о поступлении в РАНХиГС: сроки, программы, баллы, шансы, приоритеты, "
                                           "напоминания. Неофициальный справочник.")
        await bot.set_my_description(
            "Путеводитель абитуриента РАНХиГС (Москва) — неофициальный справочник для поступающих и родителей. Сроки "
            "приёма, программы и места, проходные баллы, шансы по вашим баллам ЕГЭ, подбор и сравнение программ, "
            "проверка приоритетов, скидки, список документов, чек-лист, напоминания о сроках, конкурсные списки по "
            "уникальному коду. Ответы — по официальному сайту и документам Академии. Нажмите «Запустить» или "
            "напишите вопрос.")
    except Exception:  # описание — не повод не запускать бота
        logging.warning("не удалось обновить меню команд и описание бота")


# ---------- напоминания о сроках ----------
RM_BASIS = {"b": "бюджет", "p": "платное", "o": "оба"}


def remind_kb(on: bool) -> InlineKeyboardMarkup:
    if on:
        return kb_([[btn("✏️ Изменить", "rm:new"), btn("🔕 Отключить", "rm:off")],
                    [btn("✅ Мой чек-лист", "ck"), btn("🏠 Меню", "m")]])
    return kb_([[btn("🔔 Включить напоминания", "rm:new")], [btn("🏠 Меню", "m")]])


@dp.callback_query(F.data == "rm")
async def remind_start(c: CallbackQuery) -> None:
    sub = reminders.subscription(c.message.chat.id)
    storage.write(c.from_user.id, "menu", topic="Напоминания")
    if sub:
        await edit_or_send(c, reminders.plan(sub), remind_kb(True))
    else:
        await remind_ask_basis(c)
        return
    await c.answer()


@dp.callback_query(F.data == "rm:new")
async def remind_ask_basis(c: CallbackQuery) -> None:
    await edit_or_send(c, "🔔 <b>Напоминания о сроках приёма</b>\n\nБот заранее напишет о важных датах: начало "
                          "приёма, последний день подачи документов, списки, согласие на зачисление, оплата договора.\n\n"
                          "<b>1 из 3.</b> На что поступаете?",
                       kb_([[btn("Бюджет", "rm:b:b"), btn("Платное", "rm:b:p"), btn("И то и другое", "rm:b:o")],
                            [btn("🏠 Меню", "m")]]))
    await c.answer()


@dp.callback_query(F.data.startswith("rm:b:"))
async def remind_ask_exams(c: CallbackQuery) -> None:
    state(c.from_user.id)["rm_basis"] = RM_BASIS.get(c.data[5:], "бюджет")
    await edit_or_send(c, "<b>2 из 3.</b> Будете сдавать вступительные испытания Академии — внутренние экзамены "
                          "вместо ЕГЭ (после колледжа, иностранцам и др.) или дополнительные (ДВИ)?\n\n"
                          "<i>Для них документы принимают раньше — до 10 июля.</i>",
                       kb_([[btn("Да", "rm:e:1"), btn("Нет, только ЕГЭ", "rm:e:0")], [btn("🏠 Меню", "m")]]))
    await c.answer()


@dp.callback_query(F.data.startswith("rm:e:"))
async def remind_ask_quota(c: CallbackQuery) -> None:
    st = state(c.from_user.id)
    st["rm_exams"] = c.data.endswith("1")
    if st.get("rm_basis", "бюджет") == "платное":
        await remind_done(c, False)
        return
    await edit_or_send(c, "<b>3 из 3.</b> Поступаете по квоте (особой, отдельной, целевой) или без экзаменов "
                          "по олимпиаде (БВИ)?\n\n<i>Для них есть отдельный, более ранний этап согласия — 1 августа.</i>",
                       kb_([[btn("Да", "rm:q:1"), btn("Нет", "rm:q:0")], [btn("🏠 Меню", "m")]]))
    await c.answer()


@dp.callback_query(F.data.startswith("rm:q:"))
async def remind_quota(c: CallbackQuery) -> None:
    await remind_done(c, c.data.endswith("1"))


async def remind_done(c: CallbackQuery, quota: bool) -> None:
    st = state(c.from_user.id)
    reminders.subscribe(c.message.chat.id, st.pop("rm_basis", "бюджет"), st.pop("rm_exams", False), quota)
    storage.write(c.from_user.id, "answer", query="напоминания: включены", topic="Напоминания")
    await edit_or_send(c, reminders.plan(reminders.subscription(c.message.chat.id))
                       + "\n\nОтключить можно здесь же или сообщением «отключи напоминания».", remind_kb(True))
    await c.answer("Напоминания включены")


@dp.callback_query(F.data == "rm:off")
async def remind_off(c: CallbackQuery) -> None:
    reminders.unsubscribe(c.message.chat.id)
    await edit_or_send(c, "🔕 Напоминания отключены.", remind_kb(False))
    await c.answer()


async def remind_loop(bot: Bot) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            await send_reminders(bot)
        except Exception:
            logging.exception("напоминания: ошибка")
        await asyncio.sleep(15 * 60)


async def send_reminders(bot: Bot) -> int:
    sent = 0
    new_year = reminders.year_changed()
    for sub in reminders.subscribers():
        if new_year:   # сотрудник внёс сроки новой кампании — присылаем новое расписание
            items_ = [(f"year:{new_year}", f"📅 <b>Опубликованы сроки приёма {new_year} года</b>\n\n"
                       + reminders.plan(sub).split("\n", 2)[-1])]
        else:
            items_ = []
        items_ += [(key, reminders.message(e, label)) for key, e, label in reminders.due(sub)]
        for key, text in items_:
            if reminders.was_sent(sub.chat, key):
                continue
            try:
                await bot.send_message(sub.chat, text, parse_mode="HTML",
                                       reply_markup=kb_([[btn("✅ Мой чек-лист", "ck"), btn("🏁 Мои списки", "l:")],
                                                         [btn("🔕 Отключить напоминания", "rm:off")]]))
                sent += 1
            except TelegramForbiddenError:   # пользователь заблокировал бота
                reminders.unsubscribe(sub.chat)
                break
            except Exception:
                logging.warning("не удалось отправить напоминание %s", sub.chat)
                continue
            reminders.mark_sent(sub.chat, key)
    return sent


# ---------- чек-лист поступающего ----------
CK_HELP = {"g:0": "🧮 Подбор", "pr:l": "🏛 Программы", "d:": "📋 Документы", "u:0": "🖥 Госуслуги",
           "pz": "🔢 Приоритеты", "l:": "🏁 Списки", "rm": "🔔 Напоминания"}


def checklist_view(uid: int, i: int) -> tuple[str, InlineKeyboardMarkup]:
    rows = [[btn(("✅ " if on else "⬜ ") + short(t, 56), f"ck:t:{i}:{k}")]
            for k, t, on, _ in reminders.stage_items(uid, i)]
    helpers = list(dict.fromkeys(cb for _, _, on, cb in reminders.stage_items(uid, i) if cb and not on))[:3]
    if helpers:
        rows.append([btn(CK_HELP[cb], cb) for cb in helpers])
    nav = []
    if i > 0:
        nav.append(btn(f"◀ {reminders.STAGES[i - 1][0]}", f"ck:s:{i - 1}"))
    if i + 1 < len(reminders.STAGES):
        nav.append(btn(f"{reminders.STAGES[i + 1][0]} ▶", f"ck:s:{i + 1}"))
    rows.append(nav)
    rows.append([btn("🏠 Меню", "m")])
    return reminders.stage_text(uid, i), kb_(rows)


@dp.callback_query(F.data == "ck")
async def checklist_open(c: CallbackQuery) -> None:
    storage.write(c.from_user.id, "menu", topic="Чек-лист")
    text, mk = checklist_view(c.from_user.id, reminders.current_stage(c.from_user.id))
    await edit_or_send(c, text, mk)
    await c.answer()


@dp.callback_query(F.data.startswith("ck:s:"))
async def checklist_stage(c: CallbackQuery) -> None:
    i = int(c.data[5:]) if c.data[5:].isdigit() else 0
    text, mk = checklist_view(c.from_user.id, min(max(i, 0), len(reminders.STAGES) - 1))
    await edit_or_send(c, text, mk)
    await c.answer()


@dp.callback_query(F.data.startswith("ck:t:"))
async def checklist_toggle(c: CallbackQuery) -> None:
    _, _, i, key = c.data.split(":", 3)
    on = reminders.toggle(c.from_user.id, key)
    text, mk = checklist_view(c.from_user.id, int(i))
    await edit_or_send(c, text, mk)
    await c.answer("Отмечено ✅" if on else "Отметка снята")


# ---------- еженедельный отчёт администраторам: понедельник, 10:00 по времени компьютера ----------
REPORT_WEEKDAY, REPORT_HOUR = 0, 10


def next_report(now: float) -> float:
    t = time.localtime(now)
    days = (REPORT_WEEKDAY - t.tm_wday) % 7
    target = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + days, REPORT_HOUR, 0, 0, 0, 0, -1))
    return target if target > now else target + 7 * 86400


async def send_report(bot: Bot) -> None:
    text = storage.weekly()
    n, data = storage.unanswered_csv(7)
    for admin in ADMINS:
        try:
            await bot.send_message(admin, text[:4000])
            if n:
                await bot.send_document(admin, BufferedInputFile(data, "voprosy_bez_otveta_za_nedelyu.csv"),
                                        caption="Таблица для дополнения базы: те же вопросы с датами.")
        except Exception:
            logging.warning("не удалось отправить еженедельный отчёт администратору %s", admin)


async def report_loop(bot: Bot) -> None:
    if not ADMINS:
        return
    while True:
        now = time.time()
        due = next_report(now - 7 * 86400)   # срок последнего отчёта
        last = float(storage.get_meta("weekly_sent") or 0)
        if last < due <= now:   # бот был выключен в понедельник утром — отправляем при запуске
            await send_report(bot)
            storage.set_meta("weekly_sent", str(now))
        await asyncio.sleep(min(max(next_report(time.time()) - time.time(), 60), 6 * 3600))


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    token = os.environ["BOT_TOKEN"]  # токен берётся только из переменной окружения
    async with Bot(token) as bot:
        await setup_profile(bot)
        workers = [
            asyncio.create_task(worker(bot), name=worker.__name__)
            for worker in (sync_loop, lists_loop, report_loop, remind_loop)
        ]
        try:
            await dp.start_polling(bot, close_bot_session=False)
        finally:
            for worker in workers:
                worker.cancel()
            results = await asyncio.gather(*workers, return_exceptions=True)
            for worker, result in zip(workers, results):
                if isinstance(result, Exception):
                    logging.error("Фоновая задача %s завершилась с ошибкой", worker.get_name(), exc_info=result)


dp.include_router(applicant_router.create_router(dates_item_id, STAFF_CONTACT))


if __name__ == "__main__":
    asyncio.run(main())
