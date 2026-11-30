"""Проверка подбора программ: сверка с официальными страницами программ и независимый расчёт."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import picker  # noqa: E402

FIX = json.load(open(ROOT / "tests" / "fixtures" / "site_program_pages.json", encoding="utf-8"))
USER = {"Русский язык": 85, "Математика (профильная)": 80, "Обществознание": 75}


def find(results, prefix, form="очная"):
    return next(r for r in results if r.program.startswith(prefix) and r.form == form)


def block(program_title, form, basis):
    for x in picker._exams:
        if (x["section"] == "БАКАЛАВРИАТ" and x["basis"] == basis and x["form"] == form
                and x["program"].lower().startswith(program_title.lower()[:25])):
            return x
    raise AssertionError(f"нет программы {program_title} {form} {basis}")


def test_exams_and_min_scores_match_official_program_pages():
    """Предметы и минимальные баллы в данных совпадают со страницами программ на ranepa.ru (10 программ)."""
    for page in FIX:
        site = {**page["обязательные"], **page["по выбору"]}
        for basis in ("договор", "бюджет"):
            ex = block(page["program"], page["form"], basis)
            mine = {o for s in ex["slots"] for o in s["options"]}
            assert mine == set(site), (page["url"], basis, mine ^ set(site))
            for subject, mins in site.items():
                assert picker._min(basis, ex["program"], subject, ex["form"]) == mins[basis], (page["url"], basis, subject)


def test_required_subjects_are_single_option_slots():
    for page in FIX:
        ex = block(page["program"], page["form"], "бюджет")
        single = {s["options"][0] for s in ex["slots"] if len(s["options"]) == 1}
        assert single == set(page["обязательные"]), page["url"]


def last_passing(program):
    """Конкурсный проходной на бюджет последнего года из таблицы (None — только БВИ/квоты)."""
    row = next(p for p in picker.scores.load() if p.name == program and p.form == "очная")
    return row.real(picker.scores.LAST)


PROG = "Предпринимательство и управление эффективностью бизнеса"   # в 2026 — конкурсный балл 295


def test_total_is_sum_of_best_option_in_each_slot():
    r = find(picker.evaluate(USER), "Экономика, финансы и анализ данных")
    assert r.total == 80 + 75 + 85
    r = find(picker.evaluate(USER), PROG)
    passing = last_passing(PROG)
    assert passing and r.total == 240 and r.passing == passing and r.diff == 240 - passing and r.status == "below"


def test_best_option_is_picked_within_slot():
    user = {**USER, "Информатика": 90}  # Информатика (60) лучше Обществознания (75)? нет, 90 > 75
    r = find(picker.evaluate(user), "Экономика, финансы и анализ данных")
    assert ("Информатика", 90) in r.picked and r.total == 80 + 90 + 85


def test_score_below_minimum_excludes_program_on_budget_but_not_on_paid():
    user = {"Русский язык": 65, "Математика (профильная)": 80, "Обществознание": 75}  # бюджет требует русский от 70
    assert find(picker.evaluate(user, "бюджет"), "Экономика, финансы и анализ данных").status == "missing"
    assert find(picker.evaluate(user, "договор"), "Экономика, финансы и анализ данных").status != "missing"


def test_missing_subject_is_reported():
    r = find(picker.evaluate({"Русский язык": 90, "Математика (профильная)": 90}), "Экономика, финансы и анализ данных")
    assert r.status == "missing" and ["Обществознание", "Информатика"] in r.missing


def test_special_program_has_higher_minimums():
    r75 = picker.evaluate({"Русский язык": 75, "Математика (профильная)": 90, "Обществознание": 90}, "бюджет")
    r85 = picker.evaluate({"Русский язык": 85, "Математика (профильная)": 90, "Обществознание": 90}, "бюджет")
    name = "Государственное управление и публичная политика"
    assert find(r75, name).status == "missing"      # для «РЕСУРС России» русский язык не ниже 80
    assert find(r85, name).status != "missing"


def test_part_time_budget_uses_lower_minimums():
    user = {"Русский язык": 45, "Математика (профильная)": 45, "Обществознание": 50}
    ozo = find(picker.evaluate(user, "бюджет", forms=("очно-заочная",)), "Экономика бизнеса", "очно-заочная")
    assert ozo.status != "missing"                    # на очно-заочной форме минимум 40, как на странице программы
    assert find(picker.evaluate(user, "бюджет"), "Экономика, финансы и анализ данных").status == "missing"


def test_nothing_is_eligible_without_enough_subjects():
    assert all(r.status == "missing" for r in picker.evaluate({"Русский язык": 90}))


def test_status_thresholds():
    r = find(picker.evaluate({"Русский язык": 100, "Математика (профильная)": 100, "Обществознание": 100}), PROG)
    passing = last_passing(PROG)
    assert r.total == 300 and r.status == ("above" if 300 - passing >= 10 else "near")
    q = find(picker.evaluate({"Русский язык": 100, "Математика (профильная)": 100, "Обществознание": 100}),
             "Экономика, финансы и анализ данных")
    assert q.quota_only and q.status == "quota"         # в 2026 на бюджет зачислены только БВИ и квоты
    for total, expected in ((280, "above"), (279, "near"), (261, "near"), (260, "below")):
        diff = total - 270
        assert ("above" if diff >= 10 else "near" if diff >= -9 else "below") == expected


def test_parse_scores_variants():
    assert picker.parse_scores("математика 80, русский 75 обществознание-70") == {
        "Математика (профильная)": 80, "Русский язык": 75, "Обществознание": 70}
    assert picker.parse_scores("Мат 90; рус 88; инф 77; англ 66") == {
        "Математика (профильная)": 90, "Русский язык": 88, "Информатика": 77, "Иностранный язык": 66}
    assert picker.parse_scores("привет") == {}
    assert picker.parse_scores("математика 180") == {}   # балл больше 100 отбрасывается


def test_every_result_has_program_in_official_list():
    codes = {x["code"] for x in picker._exams}
    for r in picker.evaluate(USER) + picker.evaluate(USER, "договор"):
        assert r.code in codes
