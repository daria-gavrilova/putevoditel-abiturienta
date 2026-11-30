"""Вопросы о программах свободным текстом: бот узнаёт программу или направление и тему вопроса и не трогает общие вопросы."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import program_qa as Q  # noqa: E402

# вопрос → (сколько программ в ответе или название единственной программы, фрагмент текста)
PROGRAM_QUESTIONS = {
    "сколько стоит юрфак": (10, "40.03.01 Юриспруденция"),
    "сколько бюджетных мест на гму": (9, "Места 2026"),
    "какие экзамены на бизнес-информатику": ("Бизнес-информатика", "Экзамены: Математика 60/40"),
    "сколько стоит маркетинг": ("Маркетинг", "670 000 ₽"),
    "проходной балл на маркетинг": ("Маркетинг", "2023 — 279 → 2024 — 295"),
    "сколько баллов нужно на экономику предприятий": ("Экономика предприятий и организаций", "2025 — 281"),
    "какие предметы изучают на маркетинге": ("Маркетинг", "Дисциплины по учебному плану"),
    "кем работать после международных отношений": (2, "Кем работать"),
    "сколько лет учиться на таможенном деле": (2, "5 лет"),
    "есть ли бюджет на пиар": (4, "бюджет / платно"),
    "что сдавать на айти": (7, "Вступительные испытания"),
    "сколько стоит юриспруденция заочно": (10, "Заочной формы у этих программ нет"),
    "проходной на ресурс россии": ("Государственное управление и публичная политика в условиях глобальных вызовов «РЕСУРС России»",
                                   "2025 — 270"),
    "сколько стоит 38.03.04": (9, "Стоимость в год"),
    "маркетинг": ("Маркетинг", "Места 2026"),
    "хочу на юрфак": (10, "Юриспруденция"),
}

# общие вопросы — их должна обрабатывать база вопросов
GENERAL_QUESTIONS = ["сколько стоит обучение", "сколько стоит общежитие", "как перевестись на юриспруденцию с экономики",
                     "какие экзамены нужны для поступления", "какие экзамены по истории", "сколько баллов нужно на бюджет",
                     "можно ли поступить на бюджет после колледжа", "что такое бви", "где находится академия", "психолог",
                     "как получить место в общежитии", "что такое юрфак"]


def test_program_questions_get_concrete_answers():
    for q, (want, fragment) in PROGRAM_QUESTIONS.items():
        a = Q.answer(q)
        assert a, q
        if isinstance(want, int):
            assert len(a.programs) == want, (q, len(a.programs))
        else:
            assert len(a.programs) == 1 and a.programs[0].name == want, (q, [p.name for p in a.programs])
        assert fragment in a.text, (q, a.text[:300])
        assert len(a.text) <= 4000


def test_general_questions_are_not_intercepted():
    for q in GENERAL_QUESTIONS:
        assert Q.answer(q) is None, q


def test_intents():
    assert Q.intents("какие предметы изучают на маркетинге") == ["disciplines"]
    assert "exams" in Q.intents("какие предметы сдавать на экономику")
    assert Q.intents("сколько стоит и сколько мест") == ["cost", "places"]


def test_answers_fit_telegram_for_every_direction():
    k = Q.kb.get()
    allits = ["cost", "places", "passing", "exams", "term", "careers", "disciplines", "discount"]
    for code, _, _ in k.directions():
        assert len(Q.fit(Q.many(k.in_direction(code), allits, code))) <= 4000
    for p in k.programs:
        assert len(Q.fit(Q.one(p, allits))) <= 4000


def test_exam_questions_without_question_words():
    for t in ("нужна ли математика на гму", "на юриспруденцию нужен английский?",
              "на менеджмент нужна профильная математика или база"):
        a = Q.answer(t)
        assert a and "Вступительные испытания" in a.text or "Экзамены" in a.text, t
    assert "профильного уровня" in Q.answer("нужна ли математика на гму").text


def test_programs_by_exam_subject():
    a = Q.exam_subject_answer("где можно поступить без математики")
    assert a and "без экзамена «Математика»" in a.text and "Внешнеэкономическая деятельность" in a.text
    a = Q.exam_subject_answer("на какие программы не нужна математика")
    assert "без экзамена" in a.text
    a = Q.exam_subject_answer("какие программы с литературой")
    assert "Конвергентная журналистика" in a.text
    assert Q.exam_subject_answer("куда без математики на заочку").text.count("заочная форма") == 1
    for t in ("можно ли поступить с историей вместо обществознания", "есть ли программы обмена с иностранными вузами"):
        assert Q.exam_subject_answer(t) is None, t


def test_institutes_and_topics():
    a = Q.institute_answer("что такое ИОН")
    assert a and "Институт общественных наук" in a.text and len(a.programs) >= 10
    a = Q.topic_answer("есть ли программирование")
    assert a and "Веб-разработка" in a.text and all("Юриспруденц" not in p.direction for p in a.programs)
    a = Q.topic_answer("есть ли медицина")
    assert a and not a.programs and "таких нет" in a.text
    assert Q.topic_answer("на каких программах учат на английском").programs
    assert Q.SHORT_TOPIC.match("есть ли медицина?") and not Q.SHORT_TOPIC.match("есть ли общежитие для иногородних студентов")


def test_not_program_contexts():
    assert Q.answer("какой банк для оплаты") is None
    assert Q.answer("я окончил колледж по специальности экономика, какие экзамены мне сдавать") is None


@pytest.mark.parametrize("q, head", [
    ("самая дешевая программа", "Самые недорогие"), ("какая программа самая дорогая", "Самые дорогие"),
    ("на какие программы нет бюджета", "без бюджетных мест"), ("какие программы только платные", "без бюджетных мест"),
    ("куда легче всего поступить на бюджет", "Самые низкие проходные"), ("где самый высокий проходной балл", "Самые высокие"),
    ("где больше всего бюджетных мест", "Больше всего бюджетных мест"),
])
def test_extremes_over_all_programs(q, head):
    a = Q.extremes_answer(q)
    assert a and head in a.text and a.programs, q


@pytest.mark.parametrize("q", ["есть ли бюджет на юрфаке", "сколько стоит юрфак", "самое дешевое общежитие",
                               "минимальный балл по математике", "в каком корпусе учатся юристы"])
def test_extremes_do_not_catch_other_questions(q):
    assert Q.extremes_answer(q) is None


def test_cheapest_extramural_differs_from_full_time():
    a, b = Q.extremes_answer("самая дешевая программа"), Q.extremes_answer("самая дешевая программа заочно")
    assert "заочная форма" in b.text and a.programs[0].form == "очная" and b.programs[0].form == "заочная"


@pytest.mark.parametrize("q, a, b", [
    ("что лучше юриспруденция или гму", "Юриспруденция", "Государственное и муниципальное"),
    ("чем отличается менеджмент от экономики", "Менеджмент", "Экономика"),
    ("сравни прикладную информатику и бизнес-информатику", "", "Бизнес-информатика"),
])
def test_compare_two_programs_in_free_text(q, a, b):
    ans = Q.compare_answer(q)
    assert ans and "Сравнение" in ans.text and a in ans.text and b in ans.text


@pytest.mark.parametrize("q", ["государственное и муниципальное управление", "что лучше очно или заочно",
                               "какой банк лучше для оплаты", "пройду ли я с 250 на гму или экономику"])
def test_compare_not_triggered(q):
    assert Q.compare_answer(q) is None


@pytest.mark.parametrize("q, want", [("на психологию нужна биология?", "Псих"), ("стартегическое управление", "Стратегическое"),
                                     ("эффективное госпуравление", "Эффективное"), ("юриидческий английский", "юридического английского")])
def test_typos_fixed_but_plain_words_kept(q, want):
    m = Q.find(q)
    assert m and any(want in p.name for p in m.programs), q


@pytest.mark.parametrize("q, title", [("хочу стать маркетологом", "маркетинг"), ("хочу работать в банке", "финанс"),
                                      ("хочу работать в госструктурах", "управление")])
def test_career_wishes_lead_to_topic(q, title):
    assert Q.CAREER_TOPIC.match(q)
    a = Q.topic_answer(q)
    assert a and title in a.text.lower()


def test_competition_question_is_about_passing_score():
    assert "passing" in Q.intents("какой конкурс на мировую экономику")
