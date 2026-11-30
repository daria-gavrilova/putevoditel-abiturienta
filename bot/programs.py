"""Тексты разделов из базы знаний: карточка программы, сравнение программ, скидки и расчёт цены, сроки кампании.

Данные — data/knowledge.xlsx (kb.py); вступительные испытания и минимальные баллы — data/exams.json и data/min_scores.json
(picker.py). Модуль не зависит от Telegram: функции возвращают готовый HTML-текст для сообщения.
"""
import datetime
import html
import os
import re

import admission
import campaign
import curricula
import kb
import picker
import scores

FORM_SHORT = {"очная": "очная", "очно-заочная": "очно-заочная", "заочная": "заочная"}


def e(s) -> str:
    return html.escape(str(s))


def money(v: int | float | None) -> str:
    return f"{int(round(v)):,}".replace(",", " ") + " ₽" if v is not None else "—"


def _n(s: str) -> str:
    return re.sub(r"[^a-zа-я0-9]", "", s.lower().replace("ё", "е"))


# ---------- вступительные испытания ----------

def exams_for(p: kb.Program, basis: str) -> dict | None:
    """Строка перечня вступительных испытаний для программы и основы (бюджет / договор)."""
    section = "СПЕЦИАЛИТЕТ" if p.level.lower().startswith("спец") else "БАКАЛАВРИАТ"
    cands = [x for x in picker._exams if x["basis"] == basis and x["form"] == p.form and x["section"] == section]
    name = _n(p.name)
    for x in cands:
        parts = [_n(t) for t in re.split(r"\"\s*\d+\.\s*Образовательная программа\s*\"", x["program"])]
        if name in parts:
            return x
    return next((x for x in cands if name and name in _n(x["program"])), None)


def exams_text(p: kb.Program) -> str:
    """«Математика 60/40 · Русский язык 70/40 · на выбор: …» (минимум на бюджет / на платное)."""
    bud, paid = exams_for(p, "бюджет"), exams_for(p, "договор")
    ex = paid or bud
    if not ex:
        return ""
    parts = []
    for slot in ex["slots"]:
        opts = []
        for o in slot["options"]:
            mb = picker._min("бюджет", bud["program"], o, p.form) if bud else None
            mp = picker._min("договор", ex["program"], o, p.form) if paid else None
            mins = "/".join(str(m) for m in (mb, mp) if m is not None)
            opts.append(f"{picker.SHORT.get(o, o)}{' ' + mins if mins else ''}")
        parts.append(opts[0] if len(opts) == 1 else "на выбор: " + ", ".join(opts))
    legend = "минимум бюджет/платное" if bud and paid else ("минимум на бюджет" if bud else "минимум на платное")
    return " · ".join(parts) + f" <i>({legend})</i>"


def exams_short(p: kb.Program) -> str:
    ex = exams_for(p, "договор") or exams_for(p, "бюджет")
    if not ex:
        return "—"
    return " + ".join("/".join(picker.SHORT.get(o, o) for o in s["options"]) for s in ex["slots"])


# ---------- связь с подбором по баллам ----------

def find_program(name: str, form: str, code: str = "", k: kb.KB | None = None) -> kb.Program | None:
    """Программа базы знаний для строки перечня испытаний (подбор): по коду, форме и названию."""
    k = k or kb.get()
    n = _n(name)
    cands = [p for p in k.programs if p.form == form and (not code or p.code == code)]
    def close(a: str, b: str) -> bool:  # «развитие территории» и «развитие территорий» — одна программа
        k = len(os.path.commonprefix([a, b]))
        return min(len(a), len(b)) > 10 and k >= max(len(a), len(b)) - 2
    return (next((p for p in cands if _n(p.name) == n), None)
            or next((p for p in cands if n and (n in _n(p.name) or _n(p.name) in n)), None)
            or next((p for p in cands if close(n, _n(p.name))), None))


def thousands(v: int | None) -> str:
    return f"{round(v / 1000):,}".replace(",", " ") + " тыс. ₽" if v else "цена —"


# ---------- карточка программы ----------

def score_row(p: kb.Program):
    """Строка таблицы «Проходной балл» (data/passing_scores.csv) для программы: сначала с бюджетом, потом любая."""
    found = []
    for row in scores.load():
        if row.form != p.form:
            continue
        parts = {_n(x) for x in row.name.split(". ")}
        if _n(row.name) == _n(p.name) or _n(p.name) in parts:
            found.append(row)
    return next((r for r in found if r.has_budget()), found[0] if found else None), found


def pass_latest(p: kb.Program) -> tuple[str, str, int]:
    """(бюджет, платно, год) за последний опубликованный год; если программы нет в таблице — из базы знаний (2025)."""
    row, rows = score_row(p)
    if row:
        y = scores.LAST
        b = scores.cell(row, y) if row.b.get(y) is not None else ""
        paid = next((str(r.paid25) for r in rows if r.paid25), "")
        return ("БВИ/квота" if b == "БВИ/квота" else b), paid, y
    return (p.pass_budget or ""), (p.pass_paid or ""), 2025


def budget_pass(p: kb.Program) -> str:
    v = pass_latest(p)[0]
    if not v:
        return ""
    if v in ("300", "БВИ/квота"):
        return "300 (зачислены только олимпиадники и поступающие по квотам)"
    return v


def history(p: kb.Program) -> list[tuple[int, str]]:
    """Проходной на бюджет по годам из таблицы «Проходной балл» на сайте."""
    row, _ = score_row(p)
    if not row or not row.has_budget():
        return []
    return [(y, scores.cell(row, y)) for y in scores.YEARS if row.b[y] is not None]


def paid_history(p: kb.Program) -> list[tuple[int, int]]:
    """Проходной на платное по годам (может стоять в другой строке таблицы, чем бюджет)."""
    _, rows = score_row(p)
    out = []
    for y in scores.YEARS:
        v = next((r.paid.get(y) for r in rows if r.paid.get(y)), None)
        if v:
            out.append((y, v))
    return out


def _delta(h) -> str:
    """Изменение за последний год по двум последним числовым значениям."""
    nums = [(y, int(v)) for y, v in h if str(v).isdigit()]
    if len(nums) < 2 or nums[-1][0] != h[-1][0] or nums[-1][0] - nums[-2][0] != 1:
        return ""
    d = nums[-1][1] - nums[-2][1]
    return f" ({'▲ +' + str(d) if d > 0 else '▼ ' + str(-d) if d < 0 else 'без изменений'} за год)"


def admitted(p: kb.Program) -> dict | None:
    """Итоги приёма последнего года по программе: сколько приняли и средний балл."""
    rows = admission.load()
    if not rows:
        return None
    y = admission.last_year(rows)
    return next((r for r in rows if r["год"] == y and r["форма"] == p.form and _n(r["программа"]) == _n(p.name)), None)


def admitted_direction(p: kb.Program) -> dict | None:
    """Итоги приёма последнего года по направлению (код + форма), если по самой программе строки нет."""
    rows = admission.load()
    if not rows or not p.code:
        return None
    y = admission.last_year(rows)
    rs = [r for r in rows if r["год"] == y and r["код"].strip() == p.code and r["форма"] == p.form]
    if not rs:
        return None
    b, n = sum(r["б"] for r in rs), sum(r["п"] for r in rs)
    return {"год": y, "б": b, "п": n, "аб": admission._wavg(rs, "аб", "б") or 0,
            "ап": admission._wavg(rs, "ап", "п") or 0, "направление_целиком": True}


def history_lines(p: kb.Program) -> list[str]:
    """Строки о проходных баллах по годам и итогах приёма — для карточки и ответов на вопросы."""
    out = []
    h = history(p)
    if h:
        out.append("📈 Проходной на бюджет: " + " → ".join(f"{y} — {e(v)}" for y, v in h) + _delta(h))
    elif budget_pass(p):
        out.append(f"📈 Проходной на бюджет {pass_latest(p)[2]}: {e(budget_pass(p))}")
    elif p.places_budget == 0:
        out.append("📈 Бюджетных мест нет — проходного на бюджет тоже нет")
    ph = paid_history(p)
    if ph:
        out.append("📈 Проходной на платное: " + " → ".join(f"{y} — {v}" for y, v in ph) + _delta(ph))
    elif p.pass_paid:
        out.append(f"📈 Проходной на платное 2025: {e(p.pass_paid)}")
    a = admitted(p)
    if not a:
        a = admitted_direction(p)
    if a:
        bits = []
        if a["б"]:
            bits.append(f"на бюджет <b>{a['б']}</b>" + (f" (средний балл {a['аб']:g})" if a["аб"] else ""))
        if a["п"]:
            bits.append(f"на платное <b>{a['п']}</b>" + (f" (средний балл {a['ап']:g})" if a["ап"] else ""))
        if bits:
            if a.get("направление_целиком"):
                out.append(f"👥 В {a['год']} году по направлению {e(p.code)} ({p.form} форма, все программы) приняли: "
                           + ", ".join(bits) + ". <i>Отдельной строки по этой программе в документе о результатах "
                           "приёма нет. Средний балл — по одному предмету.</i>")
            else:
                out.append(f"👥 В {a['год']} году приняли: " + ", ".join(bits) +
                           " <i>(средний балл — по одному предмету, из «Информации о результатах приёма»)</i>")
    if any("БВИ" in v for _, v in h) or budget_pass(p).startswith("300"):
        out.append("<i>«БВИ/квота» и 300 — на бюджет зачислили только олимпиадников и поступавших по квотам.</i>")
    return out


def quotas_text(p: kb.Program) -> str:
    q = [(n, v) for n, v in (("особая", p.quota_special), ("отдельная", p.quota_separate), ("целевая", p.quota_target))
         if v is not None]
    if q:
        return "в том числе квоты: " + ", ".join(f"{n} {v}" for n, v in q)
    return "в том числе особая и отдельная квоты — не менее 10% мест каждая"


def card(p: kb.Program) -> str:
    lines = [f"🎓 <b>{e(p.name)}</b>",
             f"{e(p.code)} {e(p.direction)} · {e(p.level.lower())}",
             " · ".join(x for x in (e(p.institute), e(p.form), e(p.term)) if x), ""]
    if p.cost:
        lines.append(f"💳 <b>{money(p.cost)}</b> в год (2026/27)")
    places = []
    if p.places_budget:
        places.append(f"бюджет <b>{p.places_budget}</b> ({quotas_text(p)})")
    elif p.places_budget == 0:
        places.append("бюджетных мест нет")
    if p.places_paid:
        places.append(f"платно <b>{p.places_paid}</b>")
    if places:
        lines.append("👥 Места 2026: " + "; ".join(places))
    lines += history_lines(p)
    ex = exams_text(p)
    if ex:
        lines.append(f"📝 Экзамены: {ex}")
    if p.description:
        lines += ["", e(p.description)]
    if p.tracks:
        lines += ["", "<b>Треки:</b> " + e("; ".join(p.tracks))]
    plan = curricula.special(p)
    if plan:
        core = [r["name"] for r in plan if r["part"] != "по выбору"]
        elect = [r["name"] for r in plan if r["part"] == "по выбору"]
        lines.append(f"<b>Дисциплины по учебному плану {curricula.year(p) or ''}</b> (кроме общих для всех программ): "
                     + e("; ".join(core[:12])) + (f"… всего {len(core)}" if len(core) > 12 else ""))
        if elect:
            lines.append(f"<b>По выбору:</b> {len(elect)}, например: " + e("; ".join(elect[:4])))
    elif p.disciplines:
        lines.append("<b>Ключевые дисциплины:</b> " + e("; ".join(p.disciplines[:12])) + ("…" if len(p.disciplines) > 12 else ""))
    if p.careers:
        lines.append("<b>Кем работать:</b> " + e("; ".join(p.careers)))
    if p.note:
        lines += ["", f"<i>{e(p.note)}</i>"]
    lines += ["", "<i>Места, цены и экзамены — кампании 2026 года, проходные баллы и число принятых — итоги прошлых приёмов (ориентир, а не "
                  "гарантия). Источник — страница программы и таблица «Проходной балл» на ranepa.ru.</i>"]
    return "\n".join(lines)


def direction_head(code: str, items: list[kb.Program]) -> str:
    d = items[0].direction if items else ""
    return (f"🎓 <b>{e(code)} {e(d)}</b>\n\nПрограмм в Москве: {len(items)}. Это одно направление: в заявлении можно выбрать "
            "сколько угодно программ из него, и они займут одно место из пяти направлений.\n\nВыберите программу 👇")


# ---------- сравнение ----------

LETTERS = "ABC"


def compare(progs: list[kb.Program]) -> str:
    if not progs:
        return ("⚖️ <b>Сравнение программ</b>\n\nПока пусто. Откройте «🎓 Программы и места», выберите программу "
                "и нажмите «⚖️ К сравнению» — можно добавить до трёх.")
    L = LETTERS
    lines = ["⚖️ <b>Сравнение программ</b>", ""]
    for i, p in enumerate(progs):
        lines.append(f"<b>{L[i]}</b> — {e(p.name)} ({e(p.code)}, {e(p.form)})")

    def row(icon, title, vals):
        lines.append(f"\n{icon} <b>{title}</b>")
        for i, v in enumerate(vals):
            lines.append(f"{L[i]}: {v}")

    row("💳", "Стоимость в год", [money(p.cost) for p in progs])
    row("👥", "Места бюджет / платно", [f"{p.places_budget if p.places_budget is not None else '—'} / "
                                         f"{p.places_paid if p.places_paid is not None else '—'}" for p in progs])
    row("📈", f"Проходной {scores.LAST}: бюджет / платно",
        [f"{e(budget_pass(p) or '—')} / {e(pass_latest(p)[1] or '—')}" for p in progs])
    row("📝", "Экзамены", [e(exams_short(p)) for p in progs])
    row("⏳", "Форма и срок", [e(f"{p.form}, {p.term}") for p in progs])
    row("🏛", "Институт", [e(p.institute or "—") for p in progs])
    if any(p.tracks for p in progs):
        row("🎯", "Треки", [e("; ".join(p.tracks) or "—") for p in progs])
    norm = [{_n(d): d for d in curricula.names(p)} for p in progs]
    if sum(1 for n in norm if n) >= 2:
        common = set.intersection(*[set(n) for n in norm if n])
        lines.append("\n📚 <b>Дисциплины</b> (по учебным планам, без общих для всех программ предметов)")
        if common:
            lines.append("Общие: " + e("; ".join(norm[0][c] for c in list(common)[:8])))
        for i, n in enumerate(norm):
            only = [n[k] for k in n if k not in common and all(k not in m for j, m in enumerate(norm) if j != i)]
            if n:
                lines.append(f"Только {L[i]}: " + e("; ".join(only[:8]) or "—") + ("…" if len(only) > 8 else ""))
            else:
                lines.append(f"{L[i]}: список дисциплин не найден — см. учебный план по ссылке в карточке")
    elif any(curricula.names(p) for p in progs):
        lines.append("\n📚 Дисциплины есть не у всех программ — полные списки в учебных планах.")
    if any(p.careers for p in progs):
        row("💼", "Кем работать", [e("; ".join(p.careers[:4]) or "—") for p in progs])
    lines.append("\n<i>Данные кампании 2026 года со страниц программ ranepa.ru; полные учебные планы — по ссылкам в карточках.</i>")
    return "\n".join(lines)


# ---------- скидки ----------

def calc_discounts(k: kb.KB) -> list[kb.Discount]:
    return [d for d in k.discounts if d.in_calc and d.percent is not None]


def discounts_text(k: kb.KB) -> str:
    lines = ["💸 <b>Скидки на платное обучение</b>", ""]
    for d in k.discounts:
        size = d.size or (f"{d.percent:g}%" if d.percent is not None else "")
        head = f"• <b>{e(d.kind)}</b>" + (f" — {e(size)}" if size else "")
        lines.append(head)
        if d.who:
            lines.append(f"  {e(d.who)}")
        extra = "; ".join(x for x in (d.term, d.how) if x)
        if extra:
            lines.append(f"  <i>{e(extra)}</i>")
    calc = k.settings.get("калькулятор скидок")
    lines += ["", "Скидку по программе лояльности (за баллы ЕГЭ) точно считает только официальный калькулятор"
                  + (": кнопка ниже." if calc else " на странице «Скидки»."),
              "Цена конкретной программы с каждой скидкой — «🧮 Рассчитать цену»: выберите программу, затем условия.",
              "", "<i>Как скидки сочетаются между собой, уточняйте в приёмной комиссии: +7 (499) 956-99-99.</i>"]
    return "\n".join(lines)


def price_text(p: kb.Program, k: kb.KB, mask: int) -> str:
    opts = calc_discounts(k)
    lines = [f"🧮 <b>Цена со скидкой: {e(p.title)}</b>", f"Стоимость: <b>{money(p.cost)}</b> в год (2026/27)", ""]
    if not p.cost:
        lines.append("Стоимость этой программы в базе не указана.")
        return "\n".join(lines)
    chosen = [d for i, d in enumerate(opts) if mask >> i & 1]
    if not chosen:
        lines.append("Отметьте подходящие условия кнопками ниже 👇")
    for d in chosen:
        upto = (d.size or "").lower().startswith("до")
        price = p.cost * (1 - d.percent / 100)
        when = f", {d.term}" if d.term else ""
        lines.append(f"• {e(d.kind)}: {'до ' if upto else ''}−{d.percent:g}%{e(when)} → "
                     f"<b>{'от ' if upto else ''}{money(price)}</b> в год")
    if len(chosen) > 1:
        best = max(chosen, key=lambda d: d.percent)
        lines += ["", f"Самая большая из отмеченных — «{e(best.kind)}». Скидки бот не складывает: как они сочетаются, "
                      "подтвердит приёмная комиссия."]
    lines += ["", "<i>Скидку по программе лояльности (за баллы ЕГЭ) считает официальный калькулятор на сайте.</i>"]
    return "\n".join(lines)


# ---------- сроки ----------

def _date(text: str, year: int) -> datetime.date | None:
    """«25 июля» или «12–21 августа» (берётся последний день) → дата года кампании."""
    m = re.search(r"(\d{1,2})\s+([а-я]+)\s*$", text.lower().replace("\xa0", " "))
    if not m or m.group(2) not in kb.MONTHS:
        return None
    try:
        return datetime.date(year, kb.MONTHS.index(m.group(2)) + 1, int(m.group(1)))
    except ValueError:
        return None


def deadlines_text(k: kb.KB, today: datetime.date | None = None) -> str:
    today = today or datetime.date.today()
    year = int(k.settings.get("год кампании") or campaign.year())
    lines = [f"📅 <b>Сроки приёмной кампании {year}</b>", "<i>бакалавриат и специалитет, Москва</i>"]
    past = campaign.is_past(today)
    sections: dict[str, list] = {}
    for d in k.deadlines:
        sections.setdefault(d.section or "Прочее", []).append(d)
    nxt = None
    for name, items in sections.items():
        lines += ["", f"<b>{e(name)}</b>"]
        for d in items:
            dt = _date(d.date, year)
            mark = ""
            if not past and dt:
                mark = "✔️ " if dt < today else "⏳ "
                if dt >= today and (nxt is None or dt < nxt[0]):
                    nxt = (dt, d)
            tail = ", ".join(x for x in (d.time, d.note) if x)
            lines.append(f"{mark}{e(d.date)} — {e(d.event)}" + (f" <i>({e(tail)})</i>" if tail else ""))
    if nxt:
        lines += ["", f"Ближайшее: <b>{e(nxt[1].date)}</b> — {e(nxt[1].event)}."]
    if past:
        lines += ["", campaign.stale_note().replace("в этом ответе", "здесь")]
    return "\n".join(lines)
