"""Служебные реплики в чате: меню, просьба позвать человека, «я абитуриент», код из конкурсных списков, жалоба."""
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

bot = pytest.importorskip("bot")


def norm(t):
    return " ".join(t.lower().replace("ё", "е").split()).strip(" .!?,)")


@pytest.mark.parametrize("q", ["меню", "Назад", "помощь", "help", "главное меню"])
def test_menu_words(q):
    assert bot.SRV_MENU.fullmatch(norm(q))


@pytest.mark.parametrize("q", ["позовите оператора", "хочу поговорить с человеком", "мне нужен живой человек", "оператор"])
def test_human_requests(q):
    assert bot.SRV_HUMAN.search(norm(q))


@pytest.mark.parametrize("q", ["хочу стать менеджером", "сколько человек на место", "оператор связи стипендия"])
def test_not_human_requests(q):
    assert not bot.SRV_HUMAN.search(norm(q)) or len(norm(q).split()) > 6


@pytest.mark.parametrize("q", ["я абитуриент", "я родитель", "хочу поступить", "поступление", "хочу учиться в ранхигс"])
def test_applicant_role(q):
    assert bot.SRV_ABIT.fullmatch(norm(q))


@pytest.mark.parametrize("q", ["хочу поступить на юрфак", "поступление на бюджет", "абитуриент из другого города"])
def test_applicant_role_needs_whole_message(q):
    assert not bot.SRV_ABIT.fullmatch(norm(q))


@pytest.mark.parametrize("q, code", [("мой код 1234567", "1234567"), ("уникальный код 123-456-789, какое место", "123456789"),
                                     ("мой снилс 123-456-789 01", "12345678901")])
def test_codes_in_text(q, code):
    m = bot.SRV_CODE.search(norm(q))
    assert m and re.sub(r"\D", "", m.group(2)) == code


@pytest.mark.parametrize("q", ["код направления 38.03.01", "код специальности 380301"])
def test_program_codes_are_not_applicant_codes(q):
    assert not bot.SRV_CODE.search(norm(q))


@pytest.mark.parametrize("q", ["не работает лк", "не работает личный кабинет"])
def test_technical_problem_is_not_a_complaint(q):
    assert not bot.SRV_BAD.search(norm(q))


@pytest.mark.parametrize("q, n", [("Сколько стоит общежитие? И когда начинается приём документов?", 2),
                                  ("Есть ли военная кафедра? Дают ли отсрочку? Какая стипендия у первокурсников?", 3),
                                  ("Есть ли военная кафедра? Дают ли отсрочку от армии? Какая стипендия у первокурсников?", 3),
                                  ("Пройду ли я на юрфак? У меня 260", 0), ("а если не пройду? что тогда делать?", 0),
                                  ("Здравствуйте! Есть ли общежитие?", 0)])
def test_split_questions(q, n):
    assert len(bot.split_questions(q)) == n


@pytest.mark.parametrize("q", ["а проходной?", "а экзамены", "стоимость", "а скидки есть?"])
def test_follow_up_shapes(q):
    assert bot.FOLLOW_START.match(q) or bot.FOLLOW_ONLY.match(q)


@pytest.mark.parametrize("q", ["а на платное?", "на заочку", "а если на бюджет"])
def test_follow_up_basis(q):
    assert bot.FOLLOW_BASIS.match(q)


def test_scores_saved_and_forgotten(tmp_path, monkeypatch):
    import storage
    monkeypatch.setattr(storage, "DB", str(tmp_path / "log.db"))
    storage.save_scores(1, {"Русский язык": 80, "Обществознание": 75}, None)
    assert storage.load_scores(1)["scores"]["Обществознание"] == 75
    storage.save_scores(1, {}, 250)
    assert storage.load_scores(1) == {"scores": {}, "total": 250, "base_math": False}
    storage.forget_scores(1)
    assert storage.load_scores(1) is None


def test_weekly_report_lists_unanswered(tmp_path, monkeypatch):
    import storage
    monkeypatch.setattr(storage, "DB", str(tmp_path / "log.db"))
    for uid, kind, q in [(1, "answer", "сколько стоит"), (2, "miss", "можно ли готовить в общежитии"),
                         (3, "miss", "Можно ли  готовить в общежитии"), (2, "dislike", "проходной на гму")]:
        storage.write(uid, kind, q)
    text = storage.weekly()
    assert "Пользователей: 3" in text and "готовить в общежитии — 2 раза (нет ответа)" in text and "👎" in text


def test_next_report_is_monday_morning():
    import time
    t = time.mktime((2026, 11, 24, 9, 0, 0, 0, 0, -1))   # вторник
    nxt = time.localtime(bot.next_report(t))
    assert (nxt.tm_wday, nxt.tm_hour, nxt.tm_mday) == (0, 10, 30)


@pytest.mark.parametrize("q", ["забудь мои баллы", "удали мои результаты", "сбрось баллы"])
def test_forget_scores_phrases(q):
    assert bot.SRV_FORGET.search(norm(q))


@pytest.mark.parametrize("q, yes", [("пройду ли я на юрфак", True), ("куда я поступлю", True),
                                    ("проходной на юрфак", False), ("как поступить без егэ", False)])
def test_saved_scores_questions(q, yes):
    assert bool(bot.SAVED_ASK.search(q)) is yes


@pytest.mark.parametrize("q, kind", [("напоминай о сроках", "on"), ("включи уведомления", "on"),
                                     ("отключи напоминания", "off"), ("хватит напоминаний", "off"),
                                     ("чек-лист", "check"), ("что дальше делать", "check")])
def test_reminder_and_checklist_phrases(q, kind):
    low = norm(q)
    if kind == "off":
        assert bot.SRV_REMIND_OFF.search(low)
    elif kind == "on":
        assert bot.SRV_REMIND.search(low) and not bot.SRV_REMIND_OFF.search(low)
    else:
        assert bot.SRV_CHECK.fullmatch(low)
