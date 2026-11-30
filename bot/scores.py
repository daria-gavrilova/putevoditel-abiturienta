"""Официальные проходные баллы РАНХиГС (Москва, бакалавриат/специалитет) за 2023–2025 и их динамика.

Источник: https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/ (data/passing_scores.csv).
Значение «300*» на сайте означает, что зачислены только поступающие по квотам и олимпиадники (БВИ):
конкурсного проходного балла нет, такие значения в динамике не учитываются.
"""
import csv
import html
import pathlib
import statistics

DATA = pathlib.Path(__file__).resolve().parent / "data"
SOURCE_URL = "https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/"
YEARS = (2023, 2024, 2025)   # уточняется при загрузке по заголовку таблицы
LAST = 2025


def _int(v):
    return int(v) if str(v).strip() not in ("", "None") else None


class Prog:
    def __init__(self, r: dict):
        years = YEARS
        self.direction = r["направление"]
        self.name = r["программа"]
        self.inst = r["институт"]
        self.form = r["форма"]
        self.b = {y: _int(r.get(f"бюджет_{y}")) for y in years}
        self.quota = {y: bool(_int(r.get(f"бюджет_{y}_квота"))) for y in years}
        self.paid = {y: _int(r.get(f"договор_{y}")) for y in years}
        self.paid25 = self.paid.get(LAST)   # платное, последний год

    def real(self, y):
        """Конкурсный проходной балл года или None (нет данных / только БВИ и квоты)."""
        return None if self.quota[y] else self.b[y]

    def has_budget(self):
        return any(v is not None for v in self.b.values())


def load(path=None) -> list[Prog]:
    """Читает таблицу; годы берутся из заголовка, поэтому новый год на сайте подхватывается без правки кода."""
    global YEARS, LAST
    path = path or DATA / "passing_scores.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        YEARS = tuple(sorted(int(c[7:]) for c in rd.fieldnames if c.startswith("бюджет_") and c[7:].isdigit()))
        LAST = YEARS[-1]
        return [Prog(r) for r in rd]


def directions(progs):
    """Направления с бюджетными данными, по убыванию числа программ."""
    cnt: dict[str, int] = {}
    for p in progs:
        if p.has_budget():
            cnt[p.direction] = cnt.get(p.direction, 0) + 1
    return sorted(cnt, key=lambda d: (-cnt[d], d))


def cell(p: Prog, y: int) -> str:
    v = p.b[y]
    if v is None:
        return "—"
    return "БВИ/квота" if p.quota[y] else str(v)


def trend(p: Prog) -> str:
    """Стрелка по последним двум годам, где есть конкурсный балл."""
    vals = [(y, p.real(y)) for y in YEARS if p.real(y) is not None]
    if len(vals) < 2:
        return ""
    d = vals[-1][1] - vals[-2][1]
    return f"▲ +{d}" if d > 0 else f"▼ {d}" if d < 0 else "＝ 0"


def overall(progs):
    """Средний конкурсный проходной балл по годам: по всем программам и по общему набору программ."""
    res = {}
    bud = [p for p in progs if p.has_budget()]
    for y in YEARS:
        v = [p.real(y) for p in bud if p.real(y) is not None]
        res[y] = (round(statistics.mean(v), 1) if v else None, len(v))
    same = [p for p in bud if all(p.real(y) is not None for y in YEARS)]
    res["same"] = {y: round(statistics.mean(p.real(y) for p in same), 1) for y in YEARS} if same else {}
    res["same_n"] = len(same)
    return res


def changes(progs, a=None, b=None):
    a, b = a or YEARS[-2], b or YEARS[-1]
    out = []
    for p in progs:
        if p.real(a) is not None and p.real(b) is not None:
            out.append((p.real(b) - p.real(a), p))
    return sorted(out, key=lambda x: x[0])


def e(s):
    return html.escape(s)


def short_name(p: Prog, n=46):
    s = p.name
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _ys():
    """Первый и последний год данных, предпоследний год."""
    return YEARS[0], YEARS[-2], YEARS[-1]


def direction_text(progs, direction: str) -> str:
    first, prev, last = _ys()
    ps = [p for p in progs if p.direction == direction and p.has_budget()]
    years_txt = " → ".join(str(y) for y in YEARS)
    lines = [f"📈 <b>{e(direction)}</b>", f"Проходные баллы на бюджет, {years_txt}", ""]
    for p in sorted(ps, key=lambda p: -(p.b[last] or p.b[prev] or 0)):
        row = " → ".join(cell(p, y) for y in YEARS)
        t = trend(p)
        paid = f" · платное {last}: {p.paid25}" if p.paid25 else ""
        form = "" if p.form == "очная" else f" ({p.form})"
        lines.append(f"<b>{e(short_name(p))}</b>{form} ({e(p.inst)})\n{row} {t}{paid}".rstrip())
    real = [(p.real(first), p.real(last)) for p in ps if p.real(first) is not None and p.real(last) is not None]
    if real:
        d = statistics.mean(b - a for a, b in real)
        lines.append(f"\nВ среднем по направлению за {first}–{last}: {d:+.0f} балла (программ в сравнении: {len(real)}).")
    lines.append("\n<i>«БВИ/квота» — конкурсного балла нет: зачислены только поступающие без вступительных испытаний. "
                 "Балл прошлых лет — ориентир, а не гарантия.</i>")
    return "\n".join(lines)


def overall_text(progs) -> str:
    first, prev, last = _ys()
    o = overall(progs)
    lines = ["📊 <b>Динамика проходных баллов (бюджет, Москва)</b>", ""]
    for y in YEARS:
        m, n = o[y]
        lines.append(f"{y}: средний <b>{m}</b> (программ с конкурсным баллом: {n})")
    if o["same"]:
        s = o["same"]
        chain = " → ".join(str(s[y]) for y in YEARS)
        lines.append(f"\nПо {o['same_n']} программам, у которых есть конкурсный балл во все годы: "
                     f"{chain} ({s[last] - s[first]:+.1f} за {last - first} года).")
    ch = changes(progs)
    if ch:
        lines.append(f"\n<b>Сильнее всего выросли в {last} году</b>")
        lines += [f"▲ {e(short_name(p, 40))}: {p.real(prev)} → {p.real(last)} ({d:+d})" for d, p in ch[::-1][:5]]
        lines.append("\n<b>Сильнее всего снизились</b>")
        lines += [f"▼ {e(short_name(p, 40))}: {p.real(prev)} → {p.real(last)} ({d:+d})" for d, p in ch[:5]]
    paid = [p.paid25 for p in progs if p.paid25]
    bud = [p.real(last) for p in progs if p.real(last) is not None]
    if paid and bud:
        lines.append(f"\nНа платное в {last} году средний проходной балл {statistics.mean(paid):.0f}, "
                     f"на бюджет {statistics.mean(bud):.0f}. По платному на сайте есть данные только за {last} год, "
                     "поэтому динамику посчитать нельзя.")
    lines.append(f"\n<i>Данные: официальная страница «Проходной балл {first}–{last}» на ranepa.ru. "
                 "Программы без конкурсного балла (только БВИ/квота) в среднее не входят.</i>")
    return "\n".join(lines)
