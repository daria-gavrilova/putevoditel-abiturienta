"""База знаний data/knowledge.xlsx: чтение, сроки кампании, карточки программ, сравнение, скидки; разбор баллов ЕГЭ."""
import datetime
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import campaign  # noqa: E402
import kb  # noqa: E402
import picker  # noqa: E402
import programs  # noqa: E402

K = kb.load()


def test_knowledge_base_is_complete():
    assert len(K.programs) == 91                                   # 77 программ бакалавриата и 14 специалитета (2026)
    ids = [p.id for p in K.programs]
    assert len(ids) == len(set(ids)) and all(len(i) == 6 for i in ids)
    assert all(p.code and p.direction and p.form in ("очная", "очно-заочная", "заочная") for p in K.programs)
    assert sum(1 for p in K.programs if p.cost) == 91 and sum(1 for p in K.programs if p.places_paid) == 91
    assert all(p.url.startswith("https://www.ranepa.ru/") for p in K.programs)
    assert K.deadlines and K.discounts and K.settings["год кампании"] == "2026"


def test_official_numbers_spot_check():
    """Сверка с официальными документами 2026: стоимость, «Количество мест» (бюджет и договор)."""
    m = K.program("010266")                                        # Маркетинг, очная
    assert (m.cost, m.places_budget, m.places_paid, m.pass_budget) == (670000, 25, 90, "300")
    r = K.program("018789")                                        # «РЕСУРС России»
    assert (r.cost, r.places_budget, r.places_paid) == (900000, 55, 5)
    assert K.program("019807").places_budget == 0                  # РСО в цифровой среде — без бюджета


def test_campaign_from_knowledge_base_equals_json():
    assert campaign.from_kb() == json.loads(campaign.FILE.read_text(encoding="utf-8"))


def test_card_and_exams_fit_and_have_key_facts():
    for p in K.programs:
        t = programs.card(p)
        assert len(t) < 4000 and p.name.split()[0] in t
    t = programs.card(K.program("010266"))
    assert "670 000 ₽" in t and "Математика 60/40" in t and "не менее 10%" in t and "Треки" in t


def test_compare_lists_common_and_unique_disciplines():
    t = programs.compare([K.program("010266"), K.program("010272"), K.program("009796")])
    assert t.count("\nA:") >= 5 and "Общие:" in t and "Только B:" in t and len(t) < 4096
    assert "Пока пусто" in programs.compare([])


def test_price_with_discounts():
    opts = programs.calc_discounts(K)
    i = next(n for n, d in enumerate(opts) if d.percent == 40)
    t = programs.price_text(K.program("010266"), K, 1 << i)
    assert "402 000 ₽" in t and "первый учебный год" in t


def test_deadlines_marks_past_and_next():
    t = programs.deadlines_text(K, datetime.date(2026, 7, 26))
    assert "✔️ 25 июля" in t and "⏳ 27 июля" in t and "Ближайшее: <b>27 июля</b>" in t


def test_parse_scores_variants():
    cases = {
        "математика 80, русский 85, обществознание 75": {"Математика (профильная)": 80, "Русский язык": 85, "Обществознание": 75},
        "русский язык 85, профильная математика 80": {"Русский язык": 85, "Математика (профильная)": 80},
        "иностранный язык - 85, история - 70": {"Иностранный язык": 85, "История": 70},
        "у меня 80 по математике, 85 по русскому и 75 по обществу":
            {"Математика (профильная)": 80, "Русский язык": 85, "Обществознание": 75},
        "мат80 рус85 инф90": {"Математика (профильная)": 80, "Русский язык": 85, "Информатика": 90},
        "русский 85 физика 70 физкультура 100": {"Русский язык": 85, "Физика": 70},
    }
    for text, want in cases.items():
        assert picker.parse_scores(text) == want, text
    assert picker.parse_scores("как подать документы") == {}


def test_paid_passing_score_found_for_split_rows():
    """У ГМУ и юриспруденции на сайте бюджетная строка общая, а платная — отдельная: балл на платное должен находиться."""
    user = {s: 100 for s in picker.SUBJECTS}
    res = {r.program: r for r in picker.evaluate(user, "договор")}
    assert res["Внутренняя политика и лидерство"].passing == 167          # платное, 2026
    assert res["Эффективное государственное управление"].passing == 171


def test_every_picker_result_links_to_program_card():
    """У результатов подбора есть карточка программы (цена, места) — кроме программ, у которых нет страницы на сайте."""
    user = {s: 100 for s in picker.SUBJECTS}
    no_card = set()
    for basis in ("бюджет", "договор"):
        for r in picker.evaluate(user, basis, forms=("очная", "очно-заочная", "заочная")):
            if not programs.find_program(r.program, r.form, r.code, K):
                no_card.add(r.program)
    assert no_card <= {"Спортивный менеджмент"}, no_card     # у очно-заочной программы нет отдельной страницы


def test_quota_only_programs_go_last():
    res = picker.evaluate({"Русский язык": 85, "Математика (профильная)": 82, "Обществознание": 80})
    order = [k for k, _ in picker.GROUPS]
    assert order[-1] == "quota" and any(r.status == "quota" for r in res)


def test_card_shows_history_and_admission():
    """В карточке — проходные по всем годам таблицы и итоги приёма (по программе или, если строки нет, по направлению)."""
    def prog(name):
        return next(p for p in K.programs if p.name == name and p.form == "очная")
    c = programs.card(prog("Маркетинг"))
    assert "2023 — 279 → 2024 — 295" in c and "Проходной на платное: 2025 —" in c
    assert "В 2025 году приняли: на бюджет <b>25</b> (средний балл 98.5)" in c
    c = programs.card(prog("Банки и финансовые рынки"))
    assert "по направлению 38.03.01 (очная форма, все программы) приняли" in c
    assert "2026 — БВИ/квота\n" in c          # после БВИ изменение за год не считаем
    covered = sum("приняли" in programs.card(p) for p in K.programs)
    assert covered >= len(K.programs) - 3
    assert max(len(programs.card(p)) for p in K.programs) < 4096


def test_delta_only_for_last_consecutive_year():
    assert programs._delta([(2024, "250"), (2025, "260")]) == " (▲ +10 за год)"
    assert programs._delta([(2024, "250"), (2025, "240")]) == " (▼ 10 за год)"
    assert programs._delta([(2024, "250"), (2025, "260"), (2026, "БВИ/квота")]) == ""
    assert programs._delta([(2023, "250"), (2025, "260")]) == ""
