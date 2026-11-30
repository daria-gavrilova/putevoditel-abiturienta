"""Вопросы «пройду ли я с N баллами на программу» свободным текстом."""
import csv
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chances  # noqa: E402
import chances as C  # noqa: E402

CASES = {  # вопрос → (что должно быть в ответе, основа)
    "у меня 293 балла, пройду ли я на платное на маркетинг": ("<b>Маркетинг</b>", "Платное"),
    "пройду ли на платку с 250 на международный бизнес": ("Международный бизнес", "Платное"),
    "с 280 баллами есть шанс на бюджет на ИИ?": ("Искусственный интеллект", "Бюджет"),
    "Набрал 245. Поступлю на коммерцию на юрфак?": ("Юриспруденция", "Платное"),
    "хватит ли 230 баллов на контракт на психологию": ("Психолог", "Платное"),
    "у меня 260 баллов какие шансы на гму": ("Государственное и муниципальное", "Бюджет"),
    "а на пиар с 240 возьмут?": ("Реклама и связи с общественностью", "Платное"),
    "у меня 270, пройду на бизнес-информатику бесплатно?": ("Бизнес-информатика", "Бюджет"),
    "у меня 85 русский, 90 обществознание, 80 история, пройду ли на юриспруденцию на бюджет": ("Юриспруденция", "Бюджет"),
    "математика 70 русский 75 информатика 80 — пройду на прикладную информатику платно?": ("искусственного интеллекта",
                                                                                         "Платное"),
    "если у меня 255 баллов, можно ли поступить на экономику на платное": ("38.03.01 Экономика", "Платное"),
    "с 199 баллами пройду на платное на дипломатию?": ("дипломатия", "Платное"),
    "поступлю ли я с 275 баллами на журналистику": ("Журналистика", "Бюджет"),
}


def test_chance_questions_answered():
    for q, (frag, basis) in CASES.items():
        a = chances.answer(q)
        assert a and a.text, q
        assert frag.lower() in a.text.lower() and basis in a.text, (q, a.text[:300])
        assert len(a.text) < 4096


def test_verdict_against_last_passing():
    a = chances.answer("у меня 293 балла, пройду ли я на платное на маркетинг").text
    p = chances.last_pass(a and chances.answer("у меня 293 балла, пройду ли я на платное на маркетинг").programs[0], "договор")
    assert f"проходной {p[1]} — <b>{p[0]}</b> → ✅ проходите с запасом: +{293 - p[0]}" in a
    assert "Бюджет:" not in a                                    # спросили только про платное
    assert chances.verdict(250, 245) == "🟡 впритык: +5, шанс есть, но запас маленький"
    assert chances.verdict(240, 245).startswith("🟡 чуть ниже: не хватает 5")
    assert chances.verdict(200, 245) == "❌ не хватает 45"


def test_subject_scores_and_minimums():
    a = chances.answer("русский 85 математика 30 обществознание 70, пройду на маркетинг платно?").text
    assert "Математика 30 — ниже минимума" in a
    a = chances.answer("русский 85, обществознание 78 — пройду на маркетинг?").text
    assert "нужен ещё экзамен: Математика" in a
    a = chances.answer("русский 85, математика 80, обществознание 78 — пройду на маркетинг платно?").text
    assert "+" + str(243 - chances.last_pass(chances.answer("маркетинг пройду с 243").programs[0], "договор")[0]) in a


def test_scores_without_program_go_to_picker_or_list():
    a = chances.answer("русский 80 математика 75 общество 70, куда пройду?")
    assert a.pick == {"Русский язык": 80, "Математика (профильная)": 75, "Обществознание": 70}
    a = chances.answer("293 балла куда можно поступить на платное")
    assert "На платное: проходите на" in a.text and "Бюджет" not in a.text
    a = chances.answer("какие программы проходят с 250 на бюджет")
    assert "программы</b>" in a.text or "программ</b>" in a.text or "программу</b>" in a.text


def test_parsing():
    assert chances.parse_total("у меня 293 балла") == 293
    assert chances.parse_total("набрал 240 + 5 за ГТО") == 245
    assert chances.parse_total("поступлю ли на 38.03.02 с 270 в 2026 году") == 270
    assert chances.parse_total("проходной 2025 года") is None
    assert chances.parse_total("у меня 350") is None
    assert chances.basis_of("на платку") == ["договор"] and chances.basis_of("бесплатно") == ["бюджет"]
    assert chances.basis_of("пройду ли") == ["бюджет", "договор"]
    assert "история" not in chances.strip_scores("80 история, пройду на юриспруденцию")
    assert "информатику" in chances.strip_scores("информатика 80, пройду на прикладную информатику")
    assert chances.needs_hint("пройду ли я на маркетинг?") and not chances.needs_hint("у меня 250, пройду на маркетинг?")


def test_ordinary_questions_not_intercepted():
    qs = []
    for f in ("faq.csv", "tests/paraphrases.csv", "tests/holdout.csv", "tests/holdout2.csv"):
        with open(ROOT / f, encoding="utf-8-sig") as fh:
            qs += [c for r in csv.reader(fh) for c in r[:2] if len(c) > 8]
    assert [q for q in qs if chances.answer(q)] == []
    for q in ("сколько стоит маркетинг", "проходной на маркетинг 2025", "пройду ли я на бюджет?", "как пройти в корпус 2"):
        assert chances.answer(q) is None, q


def test_sum_only_lists_concrete_programs():
    for q in ("на какие программы я могу пройти, если у меня всего 278 баллов?", "с суммой 260 на что могу рассчитывать",
              "есть 245 баллов, какие варианты", "куда поступить с 278 баллами на бюджет"):
        a = chances.answer(q)
        assert a and "• " in a.text and "Сумма" in a.text, q
    a = chances.answer("какие программы мне подходят у меня 230 баллов на платное").text
    assert "На платное: проходите на все" in a or "проходите почти везде" in a
    a = chances.answer("куда поступить с 278 баллами на бюджет").text
    assert "…и ещё" not in a.split("На платное")[0] and "впритык" in a


def test_one_subject_score():
    for q in ("на какие программы я могу пройти, если у меня 70 баллов по математике?",
              "у меня математика 70 куда можно поступить"):
        a = chances.answer(q)
        assert a and "Математика 70" in a.text and "по двум другим ≥" in a.text, q
    a = chances.answer("у меня 30 по математике куда пройду на платное").text
    assert "ниже минимального балла" in a
    a = chances.answer("с 70 по математике пройду на маркетинг?")
    assert a and a.programs and "Маркетинг" in a.text and "по двум другим" in a.text


def test_three_subjects_alone_open_picker_and_olympiad_is_not_score():
    a = chances.answer("у меня 85 по русскому 80 по математике 75 по обществу")
    assert a and a.pick and len(a.pick) == 3
    assert chances.answer("олимпиада по обществознанию дает 100 баллов?") is None
    a = chances.answer("а если у меня 240 баллов и я хочу на платное на менеджмент")
    assert a and "Платное" in a.text


@pytest.mark.parametrize("q", ["у меня 255", "255 баллов", "набрал 240"])
def test_bare_total_is_a_chances_question(q):
    a = C.answer(q)
    assert a and "Сумма" in a.text


def test_low_total_lists_programs_without_crash():
    a = C.answer("с 200 баллами можно поступить?")
    assert a and "Сумма 200" in a.text


def test_two_subjects_with_short_ask_go_to_picker():
    a = C.answer("у меня 60 по математике и 70 по русскому, что можно")
    assert a and len(a.pick) == 2


@pytest.mark.parametrize("q, want", [("85 русский, 70 профиль, 78 обществознание", 3), ("рус 85 проф 70 общ 78", 3),
                                     ("русский 80, базовая математика 5, обществознание 75", 2),
                                     ("русский 80 математика 4 история 70", 2)])
def test_profile_and_base_math(q, want):
    import picker
    got = picker.parse_scores(q)
    assert len(got) == want
    if want == 2:
        assert picker.MATH not in got


PROF = {"scores": {"Русский язык": 85, "Обществознание": 80, "Математика (профильная)": 72}, "total": None}


def test_priorities_order_and_verdict():
    a = C.priorities_answer("приоритеты на платное: 1. маркетинг 2. международный бизнес", PROF)
    assert a and a.text.index("Маркетинг") < a.text.index("Международный бизнес")
    assert "приоритет №1" in a.text and "платное" in a.text


def test_priorities_need_two_programs():
    assert C.priorities_answer("как расставить приоритеты?", PROF) is None


def test_priorities_direction_lists_its_programs():
    a = C.priorities_answer("приоритеты: юриспруденция, маркетинг", PROF)
    assert "Юриспруденция — программ:" in a.text and "Гражданско-правовой" in a.text


def test_personal_line_in_card():
    import kb
    p = next(x for x in kb.get().programs if x.name == "Маркетинг" and x.form == "очная")
    lines = C.personal(p, PROF)
    assert lines and "С вашими баллами" in lines[0] and any("Платное" in x for x in lines)
    assert C.personal(p, None) == []
