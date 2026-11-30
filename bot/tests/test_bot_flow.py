"""Прогон обработчиков бота на поддельных обновлениях Telegram, без сети и без токена."""
import asyncio
import datetime
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from aiogram import Bot  # noqa: E402
from aiogram.client.session.base import BaseSession  # noqa: E402
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendChatAction, SendDocument, SendMessage  # noqa: E402
from aiogram.types import CallbackQuery, Chat, Message, Update, User  # noqa: E402

import bot as botmod  # noqa: E402
import faq  # noqa: E402
import storage  # noqa: E402


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []      # SendMessage и EditMessageText
        self.toasts = []    # ответы на нажатия

    async def close(self):
        pass

    async def stream_content(self, *a, **k):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, (SendMessage, EditMessageText)):
            self.sent.append(method)
            return Message(message_id=len(self.sent), date=datetime.datetime.now(),
                           chat=Chat(id=1, type="private"), text=method.text)
        if isinstance(method, AnswerCallbackQuery):
            self.toasts.append(method)
            return True
        if isinstance(method, SendChatAction):
            return True
        if isinstance(method, SendDocument):
            self.sent.append(method)
            return Message(message_id=len(self.sent), date=datetime.datetime.now(), chat=Chat(id=1, type="private"))
        raise AssertionError(f"unexpected {method}")


USER = User(id=42, is_bot=False, first_name="Тест")
CHAT = Chat(id=1, type="private")


def run(update, tmp_path):
    storage.DB = str(tmp_path / "log.db")
    session = FakeSession()
    bot = Bot("123456:TEST", session=session)
    asyncio.run(botmod.dp.feed_update(bot, update))
    return session


def text_update(text):
    msg = Message(message_id=1, date=datetime.datetime.now(), chat=CHAT, from_user=USER, text=text)
    return Update(update_id=1, message=msg)


def callback_update(data):
    msg = Message(message_id=1, date=datetime.datetime.now(), chat=CHAT, text="x")
    cb = CallbackQuery(id="1", from_user=USER, chat_instance="1", data=data, message=msg)
    return Update(update_id=1, callback_query=cb)


def buttons(method):
    return [b for row in method.reply_markup.inline_keyboard for b in row]


def test_start_shows_menu_and_reply_keyboard(tmp_path):
    s = run(text_update("/start"), tmp_path)
    assert len(s.sent) == 2
    assert s.sent[0].reply_markup.keyboard                       # нижняя клавиатура «Меню / Контакты»
    data = {b.callback_data for b in buttons(s.sent[1])}
    assert {"a:a", "g:0", "p:m"} <= data and "a:s" not in data   # поступление (раздела для студентов нет), подбор, баллы
    assert "dl" in data                                         # «Сроки приёма» по этапам из базы знаний
    assert sum(d.startswith("q:x:0:0:") for d in data) == 1   # «Контакты»
    assert {"pr:l", "cmp:v", "l:", "ds"} <= data              # программы, сравнение, конкурсные списки, скидки


def test_audience_lists_topics_in_two_columns(tmp_path):
    s = run(callback_update("a:a"), tmp_path)
    m = s.sent[0]
    assert "Выберите раздел" in m.text
    assert all(len(row) <= 2 for row in m.reply_markup.inline_keyboard)
    texts = [b.text for b in buttons(m)]
    assert any("Поступление и сроки" in t for t in texts) and not any("Первые дни" in t for t in texts)


def test_old_student_button_leads_to_admission(tmp_path):
    s = run(callback_update("a:s"), tmp_path)   # кнопка из старых сообщений
    texts = [b.text for b in buttons(s.sent[0])]
    assert any("Поступление и сроки" in t for t in texts) and not any("Первые дни" in t for t in texts)


def test_topic_lists_questions_and_back(tmp_path):
    s = run(callback_update("t:a:0:0"), tmp_path)
    m = s.sent[0]
    data = [b.callback_data for b in buttons(m)]
    assert any(d.startswith("q:a:0:0:") for d in data) and "a:a" in data and "m" in data


def test_topic_header_has_no_count_in_brackets(tmp_path):
    s = run(callback_update("t:a:0:0"), tmp_path)
    assert "Выберите вопрос 👇" in s.sent[0].text and "(" not in s.sent[0].text


def test_pagination_for_long_topic(tmp_path):
    names = faq.topics(botmod.items, faq.STUD)
    ti = names.index("Учёба")
    s = run(callback_update(f"t:s:{ti}:0"), tmp_path)
    data = [b.callback_data for b in buttons(s.sent[0])]
    assert f"t:s:{ti}:1" in data                                  # есть «Вперёд»


def test_answer_has_source_button_feedback_and_back(tmp_path):
    s = run(callback_update("q:a:0:0:2"), tmp_path)
    m = s.sent[0]
    assert "Госуслуг" in m.text
    b = buttons(m)
    assert any(x.url for x in b)
    assert {"f:+:2", "f:-:2", "t:a:0:0", "m"} <= {x.callback_data for x in b if x.callback_data}


def test_feedback_is_logged(tmp_path):
    s = run(callback_update("f:-:2"), tmp_path)
    assert s.toasts and "👎" in storage.stats()


def test_free_text_answer(tmp_path):
    s = run(text_update("где расписание"), tmp_path)
    assert "личном кабинете" in s.sent[0].text


def test_documents_paraphrase_gives_direct_answer(tmp_path):
    s = run(text_update("какие нужны документы"), tmp_path)
    assert "Какие документы нужны для поступления?" in s.sent[0].text


def test_unknown_question_logged_and_contact_given(tmp_path):
    s = run(text_update("расскажи анекдот"), tmp_path)
    assert "956-99-99" in s.sent[0].text
    assert "расскажи анекдот" in storage.stats()


def test_stats_only_for_admins(tmp_path):
    assert run(text_update("/stats"), tmp_path).sent == []


def test_all_answers_fit_telegram_limit():
    for it in botmod.items:
        assert len(botmod.answer_text(it)) < 4000
        assert it.audience in (faq.ABIT, faq.STUD, faq.ALL)


def test_bold_markup_rendered_and_html_escaped():
    assert botmod.rich("**важно** a<b") == "<b>важно</b> a&lt;b"


def test_long_answers_are_split_into_paragraphs():
    for it in botmod.items:
        if len(it.answer) > 180:
            assert "\n" in it.answer, f"нет абзацев: {it.id} {it.question}"


# ---------- проходные баллы и подбор программы ----------

def test_applicant_menu_has_scores_and_picker_buttons(tmp_path):
    s = run(callback_update("a:a"), tmp_path)
    data = {b.callback_data for b in buttons(s.sent[0])}
    assert {"p:m", "g:0"} <= data


def test_scores_menu_overall_and_direction(tmp_path):
    assert "Проходные баллы РАНХиГС" in run(callback_update("p:m"), tmp_path).sent[0].text
    overall = run(callback_update("p:o"), tmp_path).sent[0]
    assert "2025" in overall.text and any(b.url for b in buttons(overall))
    lst = run(callback_update("p:l"), tmp_path).sent[0]
    assert any(b.callback_data == "p:d:0" for b in buttons(lst))
    d = run(callback_update("p:d:0"), tmp_path).sent[0]
    assert "→" in d.text and len(d.text) < 4096


def test_all_direction_cards_fit_in_one_message(tmp_path):
    for i in range(len(botmod.scores.directions(botmod.progs))):
        assert len(botmod.scores.direction_text(botmod.progs, botmod.scores.directions(botmod.progs)[i])) < 4000


def test_picker_flow(tmp_path):
    botmod.STATE.clear()
    run(callback_update("g:0"), tmp_path)
    s = run(text_update("математика 80, русский 85, обществознание 75"), tmp_path)
    m = s.sent[0]
    assert "Подбор: бюджет" in m.text and "Математика 80" in m.text and len(m.text) < 4096
    assert {"g:b:d", "g:e"} <= {b.callback_data for b in buttons(m)}
    paid = run(callback_update("g:b:d"), tmp_path).sent[0]
    assert "Подбор: платное" in paid.text
    assert "Подбор" in run(callback_update("g:r:1"), tmp_path).sent[0].text


def test_picker_rejects_text_without_scores(tmp_path):
    botmod.STATE.clear()
    run(callback_update("g:0"), tmp_path)
    s = run(text_update("у меня 80 и 85"), tmp_path)                 # числа есть, предметов нет
    assert "Не нашёл баллов" in s.sent[0].text


def test_picker_does_not_swallow_questions(tmp_path):
    """После «Подобрать программу» обычный вопрос получает обычный ответ, а не «Не нашёл баллов»."""
    botmod.STATE.clear()
    run(callback_update("g:0"), tmp_path)
    s = run(text_update("как получить место в общежитии"), tmp_path)
    assert "Не нашёл баллов" not in s.sent[0].text and "Общежитие" in s.sent[0].text
    run(callback_update("g:0"), tmp_path)
    run(callback_update("m"), tmp_path)                               # ушёл в меню — подбор закрыт
    s = run(text_update("привет"), tmp_path)
    assert "Здравствуйте" in s.sent[0].text


def test_picker_understands_full_subject_names(tmp_path):
    botmod.STATE.clear()
    run(callback_update("g:0"), tmp_path)
    s = run(text_update("русский язык 85, профильная математика 80, обществознание 75"), tmp_path)
    assert "Русский 85" in s.sent[0].text and "Математика 80" in s.sent[0].text


def test_checkpoint_is_not_passing_scores(tmp_path):
    botmod.STATE.clear()
    s = run(text_update("где проходная в первом корпусе"), tmp_path)
    assert "Проходные баллы" not in s.sent[0].text


def test_stale_buttons_do_not_crash(tmp_path):
    s = run(callback_update("q:x:0:0:99999"), tmp_path)
    assert s.toasts and "обновили" in s.toasts[0].text
    s = run(callback_update("f:+:99999"), tmp_path)
    assert s.toasts


def test_free_text_about_passing_scores_opens_direction(tmp_path):
    botmod.STATE.clear()
    s = run(text_update("проходной балл на менеджмент"), tmp_path)
    assert "Менеджмент" in s.sent[0].text and "→" in s.sent[0].text


# ---------- оформление и наполнение ----------

def test_answer_has_breadcrumb_and_related_questions(tmp_path):
    s = run(callback_update("q:a:0:0:2"), tmp_path)
    m = s.sent[0]
    assert "Поступление и сроки" in m.text.splitlines()[0]
    assert sum(bool(b.callback_data) and b.callback_data.startswith("q:x:0:0:") for b in buttons(m)) == 2   # «↳ похожие вопросы»


def test_popular_questions_resolve_for_both_audiences(tmp_path):
    for aud in botmod.POPULAR:
        for prefix in botmod.POPULAR[aud]:
            assert botmod.find_item(prefix), f"нет вопроса: {prefix}"
    s = run(callback_update("h:a"), tmp_path)
    assert "Частые вопросы" in s.sent[0].text and len(buttons(s.sent[0])) >= 8
    s = run(callback_update("q:s:h:0:" + str(botmod.find_item("Как подключиться к Wi-Fi?").id)), tmp_path)
    assert "h:s" in {b.callback_data for b in buttons(s.sent[0]) if b.callback_data}      # «назад» ведёт к частым вопросам


def test_dates_card_is_complete_and_in_menu(tmp_path):
    it = botmod.find_item("📅 Сроки приёма")
    for d in ("20 июня", "25 июля", "27 июля", "1 августа", "3, 7 и 11 августа", "21 августа", "26 августа", "28 августа"):
        assert d in it.answer
    s = run(callback_update(f"q:x:0:0:{it.id}"), tmp_path)
    assert "Сроки приёма 2026" in s.sent[0].text and len(s.sent[0].text) < 4096


def test_every_topic_has_questions_for_its_audience():
    for aud in (botmod.faq.ABIT, botmod.faq.STUD):
        for topic in botmod.faq.topics(botmod.items, aud):
            assert botmod.faq.in_topic(botmod.items, aud, topic)


def test_small_talk_gets_reply_and_is_not_logged_as_miss(tmp_path):
    botmod.STATE.clear()
    s = run(text_update("Привет!"), tmp_path)
    assert "Здравствуйте" in s.sent[0].text
    assert "Вопросов без ответа нет" in storage.stats()
    s = run(text_update("привет, когда начинается приём документов"), tmp_path)   # вопрос с приветствием ищется
    assert "Здравствуйте" not in s.sent[0].text


def test_misses_export_for_admins_only(tmp_path, monkeypatch):
    run(text_update("расскажи анекдот"), tmp_path)
    run(text_update("Расскажи анекдот"), tmp_path)
    assert run(text_update("/misses"), tmp_path).sent == []          # не администратор — молчим
    monkeypatch.setattr(botmod, "ADMINS", {USER.id})
    doc = run(text_update("/misses"), tmp_path).sent[0]
    assert "1" in doc.caption
    n, data = storage.unanswered_csv()
    text = data.decode("utf-8-sig")
    assert n == 1 and "расскажи анекдот;2;нет ответа" in text.lower() and str(USER.id) not in text


# ---------- программы, сравнение, скидки, сроки, конкурсные списки ----------

def test_programs_browse_card_compare_and_price(tmp_path):
    botmod.STATE.clear()
    s = run(callback_update("pr:l"), tmp_path)
    assert "Направления и программы" in s.sent[0].text and "pr:d:38.03.02" in {b.callback_data for b in buttons(s.sent[0])}
    s = run(callback_update("pr:d:38.03.02"), tmp_path)
    assert "pr:p:010266" in {b.callback_data for b in buttons(s.sent[0])}
    card = run(callback_update("pr:p:010266"), tmp_path).sent[0]
    assert "Маркетинг" in card.text and "670 000 ₽" in card.text and "Места 2026" in card.text and len(card.text) < 4096
    assert {"cmp:+:010266", "dc:010266:0"} <= {b.callback_data for b in buttons(card)}
    run(callback_update("cmp:+:010266"), tmp_path)
    run(callback_update("cmp:+:010272"), tmp_path)
    cmp_ = run(callback_update("cmp:v"), tmp_path).sent[0]
    assert "Сравнение программ" in cmp_.text and "A:" in cmp_.text and "B:" in cmp_.text
    price = run(callback_update("dc:010266:4"), tmp_path).sent[0]
    assert "402 000 ₽" in price.text                                   # 670 000 − 40%


def test_discounts_and_deadlines(tmp_path):
    assert "Программа лояльности" in run(callback_update("ds"), tmp_path).sent[0].text
    t = run(callback_update("dl"), tmp_path).sent[0].text
    assert "Сроки приёмной кампании 2026" in t and "25 июля" in t and "Публикация конкурсных списков" in t


def test_lists_offseason_then_upload_and_status(tmp_path, monkeypatch):
    botmod.STATE.clear()
    monkeypatch.setattr(botmod.lists, "DIR", tmp_path / "lists")
    botmod.lists.reload()
    assert "Сейчас конкурсных списков в боте нет" in run(callback_update("l:"), tmp_path).sent[0].text
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "m.csv").write_text("Всего мест: 1\nОснование поступления - Бюджетная основа\n"
                                              "№;Уникальный код;Сумма баллов;Приоритет;Согласие\n1;1234567;290;1;да\n"
                                              "2;7654321;280;1;нет\n", encoding="utf-8")
    botmod.lists.reload()
    assert "уникальный код" in run(callback_update("l:"), tmp_path).sent[0].text
    t = run(text_update("1234567"), tmp_path).sent[0].text
    assert "сейчас проходите" in t and "место 1 из 2" in t
    botmod.lists.reload()


def test_free_text_program_questions(tmp_path):
    botmod.STATE.clear()
    m = run(text_update("сколько стоит юрфак"), tmp_path).sent[0]
    assert "Юриспруденция" in m.text and "₽" in m.text and any(b.callback_data.startswith("pr:p:") for b in buttons(m))
    m = run(text_update("какие экзамены на бизнес-информатику"), tmp_path).sent[0]
    assert "Экзамены" in m.text and "pr:p:010256" in {b.callback_data for b in buttons(m)}


def test_picker_results_link_cards_and_filters(tmp_path):
    botmod.STATE.clear()
    run(callback_update("g:0"), tmp_path)
    m = run(text_update("русский 85, математика 82, обществознание 80"), tmp_path).sent[0]
    data = [b.callback_data for b in buttons(m)]
    assert "₽ в год" in m.text and any(d.startswith("pr:p:") and d.endswith(":g0") for d in data)
    assert {"g:f:a", "g:f:oz", "g:c:450", "g:c:0"} <= set(data)
    m = run(callback_update("g:c:450"), tmp_path).sent[0]
    assert "до 450 тыс." in m.text
    card = run(callback_update(next(d for d in data if d.startswith("pr:p:"))), tmp_path).sent[0]
    assert "g:r:0" in {b.callback_data for b in buttons(card)}          # «⬅ К подбору»


def test_free_text_chance_question(tmp_path):
    botmod.STATE.clear()
    m = run(text_update("у меня 293 балла, пройду ли я на платное на маркетинг"), tmp_path).sent[0]
    assert "✅ проходите" in m.text and "pr:p:010266" in {b.callback_data for b in buttons(m)}
    m = run(text_update("пройду ли я на маркетинг?"), tmp_path).sent[0]
    assert "Беру сохранённые баллы" in m.text
    run(text_update("забудь мои баллы"), tmp_path)
    m = run(text_update("пройду ли я на маркетинг?"), tmp_path).sent[0]
    assert "Напишите свои баллы" in m.text
