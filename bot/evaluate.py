"""Оценка качества поиска на тестовых вопросах и подбор порога (этап 4 плана).

    python evaluate.py                         # tests/holdout.csv — контрольный набор
    python evaluate.py tests/paraphrases.csv   # любой CSV «запрос,id»: id 0 — вопрос не по теме, «1|79» — подходит любой
    python evaluate.py --log log.db            # выгрузить вопросы тестировщиков из журнала для разметки

Исход вопроса — как в боте: «сразу верно» (ответ без уточнений), «верно в вариантах» (нужный вопрос среди кнопок),
«ошибка» (сразу дан другой ответ), «нет ответа» (бот передал контакт сотрудника).
Для вопросов не по теме верный исход — «нет ответа», допустимый — варианты, ошибка — сразу данный ответ.
"""
import argparse
import csv
import pathlib
import sqlite3

import faq

HERE = pathlib.Path(__file__).resolve().parent


def outcome(found, expected: set[int], strong: float = faq.STRONG) -> str:
    saved, faq.STRONG = faq.STRONG, strong
    try:
        clear = faq.is_clear(found)
    finally:
        faq.STRONG = saved
    ids = [it.id for it, _ in found]
    if not found:
        return "ok" if expected == {0} else "miss"
    if clear:
        return "ok" if ids[0] in expected else "wrong"
    return "option" if expected & set(ids) or expected == {0} else "miss"


def evaluate(items, rows, strong: float = faq.STRONG) -> dict:
    res = {"ok": [], "option": [], "wrong": [], "miss": []}
    for q, expected in rows:
        found = faq.search(items, q)
        res[outcome(found, expected, strong)].append((q, "|".join(map(str, sorted(expected))), found[0][0].id if found else None))
    return res


def report(items, rows) -> str:
    res = evaluate(items, rows)
    n = len(rows)
    ok, opt, wrong, miss = (len(res[k]) for k in ("ok", "option", "wrong", "miss"))
    lines = [
        f"Вопросов: {n}",
        f"Сразу верный ответ: {ok} ({ok / n:.0%})",
        f"Верный ответ среди вариантов: {opt} ({opt / n:.0%})",
        f"Итого верно (сразу или в вариантах): {ok + opt} ({(ok + opt) / n:.0%}) — цель плана не менее 80%",
        f"Сразу неверный ответ: {wrong} ({wrong / n:.0%})",
        f"Нет ответа (передан контакт сотрудника): {miss} ({miss / n:.0%})",
    ]
    for key, title in (("wrong", "Неверные ответы"), ("miss", "Без ответа")):
        if res[key]:
            lines.append(f"\n{title} (запрос → ожидался / получен):")
            lines += [f"• {q} → {e} / {g}" for q, e, g in res[key]]
    lines.append("\nПодбор порога STRONG (сразу верно / сразу неверно):")
    for s in (60, 65, 70, 75, 80, 85):
        r = evaluate(items, rows, s)
        mark = "  ← текущий" if s == faq.STRONG else ""
        lines.append(f"  {s}: {len(r['ok']) / n:.0%} / {len(r['wrong']) / n:.0%}{mark}")
    return "\n".join(lines)


def export_log(db: str, out: str) -> int:
    """Вопросы тестировщиков без уверенного ответа или с 👎 — в CSV для разметки (колонку id заполняет человек)."""
    con = sqlite3.connect(db)
    rows = con.execute(
        "SELECT DISTINCT query, kind FROM log WHERE kind IN ('miss','suggest','dislike') AND query!='' ORDER BY ts"
    ).fetchall()
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["запрос", "id", "исход в боте"])
        w.writerows([q, "", kind] for q, kind in rows)
    return len(rows)


def load_rows(path: str) -> list[tuple[str, set[int]]]:
    with open(path, encoding="utf-8") as f:
        return [(r["запрос"], {int(x) for x in r["id"].split("|")}) for r in csv.DictReader(f) if r["id"].strip()]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?", default=str(HERE / "tests" / "holdout.csv"))
    ap.add_argument("--log", help="журнал бота log.db: выгрузить вопросы для разметки в tests/from_log.csv")
    a = ap.parse_args()
    if a.log:
        out = HERE / "tests" / "from_log.csv"
        print(f"Выгружено вопросов: {export_log(a.log, str(out))} → {out}")
    else:
        print(report(faq.load(str(HERE / "faq.csv")), load_rows(a.file)))
