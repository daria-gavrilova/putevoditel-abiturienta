import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import faq  # noqa: E402

ITEMS = faq.load(str(pathlib.Path(__file__).resolve().parent.parent / "faq.csv"))


def top(q):
    r = faq.search(ITEMS, q)
    return r[0][0].id if r else None


@pytest.mark.parametrize("q,expected", [
    ("когда начинается приём документов", 1),
    ("сколько стоит обучение", 6),
    ("какие бывают стипендии", 7),
    ("где посмотреть расписание", 9),
    ("как связаться с приёмной комиссией", 10),
    ("есть ли дополнительные баллы за олимпиаду", 16),
    ("можно оплатить обучение материнским капиталом", 128),
    ("как перейти на бюджет", 21),
    ("сколько стоит общежитие", 22),
    ("как получить студенческий билет", 26),
    ("как добраться до вуза", 32),
    ("как получить пропуск", 26),
    ("где поесть", 65),
    ("wifi", 36),
    ("когда начнётся приём", 1),
])
def test_finds_expected_question(q, expected):
    assert top(q) == expected


@pytest.mark.parametrize("q", ["какая погода завтра", "привет", "расскажи анекдот"])
def test_unrelated_gives_no_answer(q):
    assert top(q) is None


def test_ids_unique_and_topics_present():
    ids = [i.id for i in ITEMS]
    assert len(ids) == len(set(ids))
    assert len(faq.topics(ITEMS, faq.ABIT)) >= 6 and len(faq.topics(ITEMS, faq.STUD)) >= 8


def test_ambiguous_query_gives_several_options():
    r = faq.search(ITEMS, "как попасть в общежитие")
    assert r and any(i.id == 8 for i, _ in r)


def _paraphrases():
    import csv
    with open(pathlib.Path(__file__).resolve().parent / "paraphrases.csv", encoding="utf-8") as f:
        return [(r["запрос"], {int(x) for x in r["id"].split("|")}) for r in csv.DictReader(f)]


def test_paraphrases_quality():
    """Разговорные формулировки: большинство — сразу верный ответ, почти все — хотя бы в вариантах."""
    rows = _paraphrases()
    clear = in_top = 0
    for q, expected in rows:
        r = faq.search(ITEMS, q)
        ids = [it.id for it, _ in r]
        in_top += bool(expected & set(ids))
        clear += faq.is_clear(r) and ids[0] in expected
    assert clear / len(rows) >= 0.85, f"сразу верно {clear} из {len(rows)}"
    assert in_top / len(rows) >= 0.95, f"в вариантах {in_top} из {len(rows)}"


@pytest.mark.parametrize("name", ["holdout.csv", "holdout2.csv", "holdout3.csv"])
def test_holdout_quality(name):
    """Контрольные наборы (составлены заранее, до прогона): цель плана — не менее 80% верно, неверных ответов нет."""
    import evaluate
    res = evaluate.evaluate(ITEMS, evaluate.load_rows(str(pathlib.Path(__file__).resolve().parent / name)))
    n = sum(len(v) for v in res.values())
    assert (len(res["ok"]) + len(res["option"])) / n >= 0.8
    assert not res["wrong"], res["wrong"]


@pytest.mark.parametrize("q", ["привет", "Добрый день!", "спасибо большое", "как дела?", "до свидания"])
def test_small_talk_recognized(q):
    assert faq.small_talk(q)


@pytest.mark.parametrize("q", ["привет, когда приём документов", "спасибо, а сколько стоит общежитие", "общага"])
def test_questions_are_not_small_talk(q):
    assert faq.small_talk(q) is None


@pytest.mark.parametrize("q", ["сколько лет пугачёвой", "где купить билет на концерт", "кто президент франции",
                               "сколько стоит машина", "какая погода в москве"])
def test_off_topic_never_answered_directly(q):
    assert not faq.is_clear(faq.search(ITEMS, q))


def test_variants_loaded_and_each_finds_its_question():
    """faq_variants.csv: формулировки подхватываются, и каждая ведёт к своему вопросу (сразу или среди вариантов)."""
    with_var = [it for it in ITEMS if it.variants]
    assert len(with_var) >= 70 and sum(len(it.variants) for it in with_var) >= 400
    lost = []
    for it in with_var:
        for v in it.variants:
            if it.id not in [x.id for x, _ in faq.search(ITEMS, v)]:
                lost.append((it.id, v))
    assert not lost, lost


def test_paraphrases2_quality():
    """Второй разговорный набор (вежливые обращения, родители, студенты): сразу верно — не меньше 80%, неверно — почти никогда."""
    import csv
    with open(pathlib.Path(__file__).resolve().parent / "paraphrases2.csv", encoding="utf-8") as f:
        rows = [(r["запрос"], {int(x) for x in r["id"].split("|")}) for r in csv.DictReader(f)]
    clear = wrong = in_top = 0
    for q, expected in rows:
        r = faq.search(ITEMS, q)
        ids = [it.id for it, _ in r]
        in_top += bool(expected & set(ids))
        if faq.is_clear(r):
            clear += ids[0] in expected
            wrong += ids[0] not in expected
    assert clear / len(rows) >= 0.80, f"сразу верно {clear} из {len(rows)}"
    assert in_top / len(rows) >= 0.95, f"в вариантах {in_top} из {len(rows)}"
    assert wrong <= 0.01 * len(rows), f"сразу неверно {wrong}"


def test_filler_words_do_not_drown_question():
    long = "здравствуйте, подскажите пожалуйста, мой сын заканчивает школу, когда начинается приём документов в этом году"
    r = faq.search(ITEMS, long)
    assert faq.is_clear(r) and r[0][0].id == 1
    assert faq.search(ITEMS, "где поменять валюту") == [] or not faq.is_clear(faq.search(ITEMS, "где поменять валюту"))
