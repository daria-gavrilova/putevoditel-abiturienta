"""Вопросы «пройду ли я»: «у меня 293 балла, пройду ли я на платное на маркетинг», «с 250 есть шансы на юрфак?»,
«русский 85, математика 80, общество 78 — пройду на ГМУ?», «куда можно поступить с 260 на бюджет».

Бот берёт из вопроса баллы (сумму или баллы по предметам), основу (бюджет или платное) и программу или направление
и сравнивает с проходным баллом последнего приёма. Если баллы даны по предметам, сумма считается по вступительным
испытаниям программы (picker.evaluate) с проверкой минимальных баллов.
"""
import html
import re
from dataclasses import dataclass, field

import kb
import picker
import program_qa
import programs
import scores

e = html.escape

ASK = re.compile(r"пройд|прош[её]л бы|поступ|шанс|хват|возьмут|примут|попад[уё]|светит|реальн|получится|смогу|"
                 r"проход|куда\s+(можно|могу|идти|пойти)|какие\s+программ|рассчитыв|какие\s+вариант|подход[яи]т|"
                 r"подойд[уё]т|что\s+(мне\s+)?(выбрать|светит)|что\s+(мне\s+)?можно|что\s+(тогда\s+)?делать|куда\s+(мне\s+)?(теперь|дальше|податься)", re.I)
PAID = re.compile(r"платн|платк|плат[её]ж|коммерц|контракт|договор|за\s+деньги|внебюдж", re.I)
BUDGET = re.compile(r"бюджет|бесплатн", re.I)
ANYWHERE = re.compile(r"куда|какие\s+программ|на\s+какие|на\s+что|какое\s+направлени|где\s+(можно|могу)|"
                      r"рассчитыв|вариант|подход[яи]т|подойд", re.I)
ONLY_TOTAL = re.compile(r"\s*(у\s+меня|я\s+набрал\w*|набрал\w*|сумма|итого|всего)?\s*:?\s*\d{3}\s*(балл\w*)?\s*[.!?)]*\s*",
                        re.I)   # «у меня 255» — сообщение из одной суммы баллов
TOTAL_MAX = 310          # три экзамена по 100 и до 10 баллов за индивидуальные достижения


@dataclass
class Chance:
    text: str
    programs: list = field(default_factory=list)
    pick: dict | None = None     # баллы по предметам без программы: показать подбор по ним


def strip_scores(text: str) -> str:
    """Убирает из вопроса баллы по предметам («80 история», «информатика 80», «85 по русскому»), чтобы предмет не принять
    за программу: «…80 история, пройду на юриспруденцию» — это юриспруденция, а не программа «История»."""
    toks = list(re.finditer(r"[a-zа-яё]+|\d{1,3}", text, re.I))
    def num(j):
        return 0 <= j < len(toks) and toks[j].group().isdigit() and int(toks[j].group()) <= 100
    cut = []
    for i, t in enumerate(toks):
        if t.group().isdigit() or not picker.subject_of(t.group()):
            continue
        prev = i - 2 if i >= 1 and toks[i - 1].group().lower() == "по" else i - 1
        if num(prev) or num(i + 1):
            cut.append(t.span())
    for a, b in reversed(cut):
        text = text[:a] + " " + text[b:]
    return text


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 10 < n < 20:
        return many
    return one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many


def parse_total(text: str) -> int | None:
    """Сумма баллов из вопроса: «293 балла», «с 280», «набрал 230». Коды направлений и годы не считаются."""
    clean = re.sub(r"\d{2}\.\d{2}\.\d{2}", " ", text)
    clean = re.sub(r"\b(19|20)\d{2}\s*(год|г\.|году|года)?", " ", clean)
    plus = re.search(r"(?<![\d.,])(\d{3})\s*\+\s*(\d{1,2})(?![\d.,])", clean)   # «240 + 5 за ГТО»
    if plus and 100 <= int(plus[1]) + int(plus[2]) <= TOTAL_MAX:
        return int(plus[1]) + int(plus[2])
    nums = [int(x) for x in re.findall(r"(?<![\d.,])\d{3}(?![\d.,]*\d)", clean)]
    nums = [n for n in nums if 100 <= n <= TOTAL_MAX]
    return nums[0] if len(nums) == 1 else None


def basis_of(text: str) -> list[str]:
    paid = bool(PAID.search(re.sub(r"бесплатн\w*", " ", text, flags=re.I)))
    budget = bool(BUDGET.search(text))
    if paid and not budget:
        return ["договор"]
    if budget and not paid:
        return ["бюджет"]
    return ["бюджет", "договор"]


HINT_RX = re.compile(r"пройду|поступлю|шанс|хватит|возьмут|примут|смогу ли", re.I)
HINT = ("\n\n💬 Напишите свои баллы — и бот сравнит их с проходным: «у меня 250, пройду на платное на маркетинг?» "
        "или «русский 85, математика 80, обществознание 78 — пройду на бюджет на маркетинг?»")


def needs_hint(text: str) -> bool:
    """«Пройду ли я на маркетинг?» без баллов — к ответу добавляем подсказку, как спросить с баллами."""
    return bool(HINT_RX.search(text)) and not is_question(text)


def is_question(text: str) -> bool:
    if re.search(r"олимпиад|\bбви\b|приравн", text, re.I):
        return False   # «олимпиада по обществознанию даёт 100 баллов?» — про олимпиады, а не про баллы абитуриента
    n = len(picker.parse_scores(text))
    if n >= 3 or n >= 2 and picker.is_base_math(text):   # базовую математику parse_scores отбрасывает
        return True   # «русский 85, математика 80, обществознание 78» — баллы трёх предметов сами по себе просьба о подборе
    total = parse_total(text)
    if total is not None and re.search(r"балл|хочу\s+(на|поступ|учиться)", text, re.I):
        return True   # «у меня 240 баллов, хочу на платное на менеджмент»
    if total is not None and ONLY_TOTAL.fullmatch(text):
        return True   # «у меня 255» — сообщение из одной суммы баллов
    if not (ASK.search(text) or ANYWHERE.search(text)):
        return False
    return total is not None or n >= 1


# ---------- проходной балл последнего приёма ----------

def last_pass(p: kb.Program, basis: str) -> tuple[int | None, int | None, str]:
    """(проходной, год, особый случай) для основы: особый случай — "quota" (только БВИ и квоты), "noplaces", "nodata"."""
    if basis == "бюджет":
        if p.places_budget == 0:
            return None, None, "noplaces"
        row, _ = programs.score_row(p)
        if row and row.has_budget():
            y = max(y for y in scores.YEARS if row.b[y] is not None)
            if row.quota[y]:
                return None, y, "quota"
            return row.b[y], y, ""
        v = str(p.pass_budget or "")
        return (int(v), 2025, "") if v.isdigit() else (None, None, "nodata")
    ph = programs.paid_history(p)
    if ph:
        return ph[-1][1], ph[-1][0], ""
    v = str(p.pass_paid or "")
    return (int(v), 2025, "") if v.isdigit() else (None, None, "nodata")


def verdict(total: int, passing: int) -> str:
    d = total - passing
    if d >= 10:
        return f"✅ проходите с запасом: +{d}"
    if d >= 0:
        return f"🟡 впритык: +{d}, шанс есть, но запас маленький"
    if d >= -9:
        return f"🟡 чуть ниже: не хватает {-d}, шанс есть, если проходной снизится"
    return f"❌ не хватает {-d}"


BASIS_NAME = {"бюджет": "бюджет", "договор": "платное"}


def last_competitive(p: kb.Program) -> tuple[int, int] | None:
    """Последний год, когда на бюджет был общий конкурс: (проходной, год)."""
    row, _ = programs.score_row(p)
    if not row:
        return None
    ys = [y for y in scores.YEARS if row.real(y) is not None]
    return (row.real(ys[-1]), ys[-1]) if ys else None


def _line(p: kb.Program, basis: str, total: int | None, missing: str = "", compact: bool = False) -> str:
    passing, year, special = last_pass(p, basis)
    head = f"{BASIS_NAME[basis].capitalize()}"
    if special == "noplaces":
        return f"{head}: бюджетных мест нет"
    if special == "quota":
        prev = last_competitive(p)
        tail = (f"; последний конкурсный проходной — {prev[0]} ({prev[1]})" +
                (f" (ваша сумма {'+' if total >= prev[0] else '−'}{abs(total - prev[0])} к нему)"
                 if total and not missing else "") if prev else "")
        if missing:
            tail += f"; ❌ {missing}"
        if compact:
            return f"{head}: 🔒 в {year} только олимпиадники и квоты{tail}"
        return (f"{head}: 🔒 в {year} году все бюджетные места заняли олимпиадники и поступавшие по квотам, "
                f"по общему конкурсу проходного не было{tail}. Шанс на бюджет по общему конкурсу низкий")
    if special == "nodata":
        return f"{head}: проходного балла прошлых лет нет — возможно, программа новая"
    if missing:
        return f"{head}: ❌ {missing} (проходной {year} — {passing})"
    return f"{head}: проходной {year} — <b>{passing}</b> → {verdict(total, passing)}"


def _history(p: kb.Program, basis: str) -> str:
    h = programs.history(p) if basis == "бюджет" else [(y, str(v)) for y, v in programs.paid_history(p)]
    return " → ".join(f"{y}: {e(v)}" for y, v in h) if len(h) > 1 else ""


def subject_total(user: dict, p: kb.Program, basis: str) -> tuple[int | None, str]:
    """Сумма по вступительным испытаниям программы (лучший предмет в каждом слоте) и что не так с минимумами."""
    ex = programs.exams_for(p, basis) or programs.exams_for(p, "договор" if basis == "бюджет" else "бюджет")
    if not ex:
        return None, ""
    total, low, absent = 0, [], []
    for slot in ex["slots"]:
        best, under = None, None
        for opt in slot["options"]:
            have = user.get(opt)
            if have is None:
                continue
            need = picker._min(basis, ex["program"], opt, p.form)
            if need is not None and have < need:
                under = under or (opt, have, need)
            elif best is None or have > best:
                best = have
        if best is not None:
            total += best
        elif under:
            low.append(f"{picker.SHORT.get(under[0], under[0])} {under[1]} — ниже минимума {under[2]}")
        else:
            absent.append(" / ".join(picker.SHORT.get(o, o) for o in slot["options"]))
    if low or absent:
        why = "; ".join(low + ([f"нужен ещё экзамен: {', '.join(absent)}"] if absent else []))
        return None, why
    return total, ""


def _subject_totals(user: dict, ps: list, bases: list) -> dict:
    """{(id программы, основа): (сумма, что не так)}."""
    return {(p.id, basis): subject_total(user, p, basis) for p in ps for basis in bases}


NOTE = ("<i>Сравнение с проходным баллом последнего приёма — ориентир, а не гарантия: проходной меняется каждый год. "
        "Проходной считается по сумме трёх вступительных испытаний и баллов за индивидуальные достижения (до 10) — "
        "если пишете сумму, включите их. Баллы по каждому предмету должны быть не ниже минимума.</i>")


def status(p: kb.Program, basis: str, total: int | None, subj: dict, user: dict) -> str:
    """ok | near | low | quota | none — для итоговой строки по направлению."""
    t, missing = (subj.get((p.id, basis), (None, "")) if user else (total, ""))
    if missing:
        return "low"
    passing, _, special = last_pass(p, basis)
    if special == "quota":
        return "quota"
    if special or passing is None or t is None:
        return "none"
    d = t - passing
    return "ok" if d >= 0 else "near" if d >= -9 else "low"


def summary(ps: list, bases: list, total: int | None, subj: dict, user: dict) -> list[str]:
    out = []
    for basis in bases:
        st = [status(p, basis, total, subj, user) for p in ps]
        bits = [f"{label} {st.count(key)}" for key, label in
                (("ok", "✅ проходите —"), ("near", "🟡 рядом —"), ("low", "❌ не хватает —"),
                 ("quota", "🔒 только квоты —"), ("none", "нет данных или мест —")) if st.count(key)]
        out.append(f"<b>{BASIS_NAME[basis].capitalize()}:</b> " + ", ".join(bits))
    return out


def one_program(p: kb.Program, bases: list, total: int | None, subj: dict, user: dict,
                compact: bool = False) -> list[str]:
    lines = [f"🎓 <b>{e(p.name)}</b> ({e(p.form)})"]
    for basis in bases:
        t, missing = total, ""
        if user:
            t, missing = subj.get((p.id, basis), (None, ""))
            if t is None and not missing:
                lines.append(f"{BASIS_NAME[basis].capitalize()}: вступительных испытаний программы нет в перечне — "
                             "проверьте в карточке")
                continue
        lines.append(_line(p, basis, t, missing, compact))
        hist = "" if compact else _history(p, basis)
        if hist:
            lines.append(f"   <i>по годам: {hist}</i>")
    return lines


def answer(text: str, k: kb.KB | None = None) -> Chance | None:
    if not is_question(text):
        return None
    k = k or kb.get()
    user = picker.parse_scores(text)
    bases = basis_of(text)
    m = program_qa.find(strip_scores(text), k)
    if len(user) == 1:   # «у меня 70 по математике — куда пройду?»
        (subj, score), = user.items()
        return Chance(one_subject(subj, score, bases, text, k, m.programs if m else None),
                      m.programs if m else [])
    user = user if len(user) >= 2 else {}
    total = None if user else parse_total(text)
    if not m:
        if user:
            return Chance("", pick=user)
        if total is None:
            return None
        if not ANYWHERE.search(text) and not re.search(r"\d\s*балл|пройду|поступлю", text, re.I) \
                and not ONLY_TOTAL.fullmatch(text):
            return None
        return Chance(anywhere(total, bases, text, k))
    ps = m.programs
    subj = _subject_totals(user, ps, bases) if user else {}
    score = f"сумма {total}" if total else picker.format_user(user)
    lines = [f"🧮 <b>Ваши баллы: {e(score)}</b>"]
    if m.note:
        lines.append(f"<i>{e(m.note)}</i>")
    lines.append("")
    if len(ps) == 1:
        lines += one_program(ps[0], bases, total, subj, user)
        lines += ["", f"📈 Число мест и цена — в карточке программы (кнопка ниже)."]
    else:
        title = f"{m.code} {ps[0].direction}" if m.code else "Подходящие программы"
        lines.append(f"<b>{e(title)}</b> — программ: {len(ps)}")
        lines += summary(ps, bases, total, subj, user)
        for p in ps[:12]:
            lines.append("")
            lines += one_program(p, bases, total, subj, user, compact=True)
        if len(ps) > 12:
            lines.append(f"\n…и ещё {len(ps) - 12}. Уточните программу.")
    if total and not user:
        ex = {programs.exams_short(p) for p in ps[:12]} - {"—"}
        if len(ex) == 1:
            lines += ["", f"📝 Экзамены: {e(ex.pop())}. Чтобы бот проверил минимумы по предметам, напишите баллы "
                          "по каждому: «русский 85, математика 80, обществознание 78»."]
    lines += ["", NOTE]
    return Chance(program_qa.fit("\n".join(lines)), ps)


def form_of(text: str) -> str:
    low = text.lower()
    return "очно-заочная" if re.search(r"очно-заоч|вечерн", low) else "заочная" if re.search(r"заоч", low) else "очная"


def anywhere(total: int, bases: list, text: str, k: kb.KB) -> str:
    """«куда можно поступить с 260 на платное»: все программы, где проходной последнего приёма не выше суммы."""
    form = form_of(text)
    lines = [f"🧮 <b>Сумма {total}: куда хватило бы по итогам последнего приёма</b> ({form} форма)", ""]
    for basis in bases:
        ok, near, low, quota = [], [], [], 0
        for p in k.programs:
            if p.form != form:
                continue
            passing, year, special = last_pass(p, basis)
            if special == "quota":
                quota += 1
            if special or passing is None:
                continue
            d = total - passing
            (ok if d >= 0 else near if d >= -9 else low).append((passing, p))
        ok.sort(key=lambda x: -x[0])
        near.sort(key=lambda x: x[0])
        name = BASIS_NAME[basis]
        allp = len(ok) + len(near) + len(low)
        if not ok:
            lines.append(f"<b>На {name}:</b> по итогам последнего приёма суммы не хватает ни на одну программу")
        elif len(ok) > 25 and len(near) + len(low) <= 15:
            # почти всё проходит — короче перечислить, куда не хватает
            lines.append((f"<b>На {name}: проходите на все {len(ok)} программ.</b> " if len(ok) == allp else
                          f"<b>На {name}: проходите почти везде — {len(ok)} из {allp} программ.</b> ")
                         + "Самые конкурсные из них:")
            lines += [f"• {e(p.name)} — {v}" for v, p in ok[:8]]
            if near or low:
                lines.append("Не хватает на: " + "; ".join(f"{e(p.name)} — {v}" for v, p in sorted(near + low, key=lambda x: x[0])))
        else:
            lines.append(f"<b>На {name}: проходите на {len(ok)} {plural(len(ok), 'программу', 'программы', 'программ')}</b>"
                         " (проходной последнего приёма):")
            lines += [f"• {e(p.name)} — {v}" + (" ✅" if total - v >= 10 else " 🟡 впритык") for v, p in ok[:30]]
            if len(ok) > 30:
                lines.append(f"…и ещё {len(ok) - 30} с проходным ниже {ok[29][0]}")
        if near and not (len(ok) > 25 and len(near) + len(low) <= 15):
            lines.append("🟡 Чуть-чуть не хватает (до 9 баллов): " + "; ".join(f"{e(p.name)} — {v}" for v, p in near[:8]))
        if basis == "бюджет" and quota:
            lines.append(f"<i>Ещё на {quota} {plural(quota, 'программу', 'программы', 'программ')} в последний год бюджет "
                         "заняли только олимпиадники и поступавшие по квотам — их в списке нет.</i>")
        lines.append("")
    other = [f for f in ("очная", "очно-заочная", "заочная") if f != form]
    lines += [f"Другие формы обучения: напишите, например, «{total} баллов, куда пройду на {other[0].replace('ая', 'ую')}»."
              if form == "очная" else "",
              "Чтобы проверить экзамены и минимальные баллы, напишите баллы по предметам: «русский 85, математика 80, "
              "обществознание 78 — куда пройду?»", "", NOTE]
    return program_qa.fit("\n".join(lines))


def one_subject(subj: str, score: int, bases: list, text: str, k: kb.KB, only: list | None = None) -> str:
    """«70 по математике»: где этот предмет среди экзаменов, хватает ли его до минимума и сколько нужно набрать по двум
    другим, чтобы выйти на проходной последнего приёма."""
    form = form_of(text)
    ps = only or [p for p in k.programs if p.form == form]
    short = picker.SHORT.get(subj, subj)
    lines = [f"🧮 <b>{e(short)} {score}: на какие программы с этим предметом</b>"
             + ("" if only else f" ({form} форма)"), ""]
    for basis in bases:
        need, below_min, quota, unknown = [], [], 0, 0
        for p in ps:
            ex = programs.exams_for(p, basis) or programs.exams_for(p, "договор" if basis == "бюджет" else "бюджет")
            if not ex or not any(subj in sl["options"] for sl in ex["slots"]):
                continue
            mn = picker._min(basis, ex["program"], subj, p.form)
            if mn is not None and score < mn:
                below_min.append((mn, p))
                continue
            passing, _, special = last_pass(p, basis)
            if special == "quota":
                quota += 1
                continue
            if special or passing is None:
                unknown += 1
                continue
            rest = passing - score
            need.append((rest, passing, p))
        name = BASIS_NAME[basis]
        total_with = len(need) + len(below_min) + quota + unknown
        if not total_with:
            lines.append(f"<b>На {name}:</b> {e(short)} нет среди вступительных испытаний этих программ.")
            lines.append("")
            continue
        lines.append(f"<b>На {name}:</b> {e(short)} — экзамен на {total_with} "
                     f"{plural(total_with, 'программе', 'программах', 'программах')}.")
        if below_min:
            lines.append(f"❌ {score} ниже минимального балла на {len(below_min)}: "
                         + "; ".join(f"{e(p.name)} (минимум {mn})" for mn, p in below_min[:6])
                         + ("…" if len(below_min) > 6 else ""))
        reach = sorted([x for x in need if x[0] <= 200], key=lambda x: x[0])
        if reach:
            lines.append("Сколько нужно набрать по двум другим предметам, чтобы выйти на проходной последнего приёма:")
            for rest, passing, p in reach[:20]:
                avg = -(-rest // 2)
                lines.append(f"• {e(p.name)} — проходной {passing}, по двум другим ≥ {rest} (в среднем {avg})")
            if len(reach) > 20:
                lines.append(f"…и ещё {len(reach) - 20} с более высоким проходным")
        far = len(need) - len(reach)
        if far:
            lines.append(f"На {far} {plural(far, 'программу', 'программы', 'программ')} не хватит даже с двумя "
                         "стобалльными: проходной выше.")
        if basis == "бюджет" and quota:
            lines.append(f"<i>На {quota} — в последний год бюджет заняли только олимпиадники и квоты.</i>")
        lines.append("")
    lines += ["Чтобы бот посчитал точно, напишите баллы по всем трём предметам: «русский 85, математика 70, "
              "обществознание 78 — куда пройду?»", "", NOTE]
    return program_qa.fit("\n".join(lines))


# ---------- сохранённые баллы пользователя в карточке программы ----------

def personal(p: kb.Program, prof: dict | None) -> list[str]:
    """«🧮 С вашими баллами …» для карточки программы: бюджет и платное по проходным последнего приёма."""
    if not prof:
        return []
    user, total = prof.get("scores") or {}, prof.get("total")
    if len(user) < 2 and total is None:
        return []
    label = picker.format_user(user) if len(user) >= 2 else f"сумма {total}"
    bases = [b for b in ("бюджет", "договор") if b == "договор" or p.places_budget != 0] or ["договор"]
    lines = [f"🧮 <b>С вашими баллами</b> ({e(label)}):"]
    for basis in bases:
        if len(user) >= 2:
            t, missing = subject_total(user, p, basis)
            if t is None and not missing:
                continue
        else:
            t, missing = total, ""
        lines.append("• " + _line(p, basis, t, missing, compact=True))
    if len(lines) == 1:
        return []
    if len(user) >= 2:
        lines.append("<i>Сумма по экзаменам программы, без баллов за достижения. Проходной меняется каждый год.</i>")
    return lines


# ---------- помощник по приоритетам: программы по порядку желания → где по прошлому году зачислили бы ----------

PRIO_ASK = re.compile(r"приоритет|расставит|порядок\s+программ|в\s+каком\s+порядке", re.I)
PRIO_FILLER = re.compile(r"^\W*(\d+\s*[.)\-—:]\s*|приоритет\w*\s*(№\s*)?\d*\s*[.)\-—:]?\s*|[-—•*]\s*)", re.I)
MAX_PRIO = 5


def split_programs(text: str) -> list[str]:
    """«1. юриспруденция\\n2. ГМУ\\n3. маркетинг» или «юриспруденция, ГМУ, маркетинг» → названия по порядку."""
    body = strip_scores(text)
    body = re.sub(r"(?i)(проверь\w*|оцени\w*|помоги\w*)?\s*(мои\s+)?приоритет\w*\s*:?", "\n", body)
    body = re.sub(r"(?i)\b(на\s+)?(бюджет\w*|платн\w*|договор\w*)\b", " ", body)
    parts = re.split(r"\n|;|(?<=[^\d])\s*\d\s*[.)]\s+|,|\s+→\s+|\s*>\s*", body)
    out = []
    for p in parts:
        p = PRIO_FILLER.sub("", p).strip(" .,:;-—")
        if p and re.search(r"[а-яёa-z]{3,}", p, re.I) and not re.fullmatch(r"(?i)(и|а|или|мои|у меня)", p):
            out.append(p)
    return out


def _pick_form(ps: list, form: str) -> list:
    same = [p for p in ps if p.form == form]
    return same or ps


def priorities_answer(text: str, prof: dict | None, k: kb.KB | None = None) -> Chance | None:
    """Разбор списка приоритетов. None — если в тексте нет хотя бы двух программ."""
    k = k or kb.get()
    user = picker.parse_scores(text)
    total = None if len(user) >= 2 else parse_total(text)
    if len(user) < 2 and total is None and prof:
        user, total = prof.get("scores") or {}, prof.get("total")
    user = user if len(user) >= 2 else {}
    basis = "договор" if PAID.search(text) and not re.search(r"бюджет", text, re.I) else "бюджет"
    form = form_of(text)
    names = split_programs(text)
    entries, seen = [], set()   # (название из сообщения, [программы]) по порядку; [] — не нашли
    for n in names:
        m = program_qa.find(n, k)
        ps = _pick_form(m.programs, form) if m else []
        key = tuple(sorted(p.id for p in ps))
        if ps and key in seen:
            continue
        seen.add(key)
        entries.append((n, ps))
    if sum(1 for _, ps in entries if ps) < 2:
        return None
    have = bool(user) or total is not None
    lines = [f"🔢 <b>Проверка приоритетов</b> · {BASIS_NAME[basis]} · {e(form)} форма"]
    if have:
        lines.append(f"Баллы: {e(picker.format_user(user) if user else f'сумма {total}')}")
    else:
        lines += ["", "Чтобы оценить шансы, нужны баллы ЕГЭ. Напишите их вместе со списком, например:",
                  "<code>русский 85, математика 72, обществознание 80\n1. маркетинг\n2. менеджмент</code>"]
    allp = [p for _, ps in entries for p in ps]
    subj = _subject_totals(user, allp, [basis]) if user else {}

    def mark(p):
        t, missing = subj.get((p.id, basis), (None, "")) if user else (total, "")
        return status(p, basis, total, subj, user), _line(p, basis, t, missing, compact=True).split(": ", 1)[-1]

    first_ok, unsure_before = None, False
    num = 0
    for n, ps in entries:
        if not ps:
            lines.append(f"\n❔ «{e(n)}» — такой программы не нашёл, напишите название точнее.")
            continue
        num += 1
        if num > MAX_PRIO:
            continue
        if len(ps) == 1:
            p = ps[0]
            lines.append(f"\n<b>{num}.</b> {e(p.name)}")
            if have:
                st, txt = mark(p)
                lines.append(f"   {txt}")
                if st == "ok" and first_ok is None:
                    first_ok = (num, p.name)
            continue
        title = f"{ps[0].code} {ps[0].direction}" if len({p.code for p in ps}) == 1 else n
        lines.append(f"\n<b>{num}.</b> {e(title)} — программ: {len(ps)}. В заявлении выбирают конкретную программу:")
        oks = 0
        for p in ps[:6]:
            if have:
                st, txt = mark(p)
                oks += st == "ok"
                lines.append(f"   • {e(p.name)}: {txt}")
            else:
                lines.append(f"   • {e(p.name)}")
        if len(ps) > 6:
            lines.append(f"   …и ещё {len(ps) - 6}")
        if oks and first_ok is None:
            unsure_before = True
    lines.append("")
    if num > MAX_PRIO:
        lines.append(f"⚠️ Можно выбрать не больше {MAX_PRIO} направлений; проверил первые {MAX_PRIO}.")
    if have:
        if first_ok:
            if unsure_before:
                lines.append("👉 Если в направлениях выше выберете программу, по которой проходите, — зачислят туда. "
                             f"Иначе по проходным прошлого приёма — на <b>приоритет №{first_ok[0]}</b>: "
                             f"{e(first_ok[1])}.")
            else:
                lines.append(f"👉 По проходным прошлого приёма вас зачислили бы на <b>приоритет №{first_ok[0]}</b> — "
                             f"{e(first_ok[1])}. На программы ниже вас уже не рассматривали бы.")
            if 1 < first_ok[0] < min(num, MAX_PRIO):
                lines.append(f"Если программа ниже №{first_ok[0]} нравится вам больше, поднимите её выше: "
                             "приоритеты ставят по желанию, а не по шансам.")
        elif unsure_before:
            lines.append("👉 Проходите только на часть программ внутри направлений — выберите их, и бот скажет точнее.")
        else:
            lines.append("❗ По проходным прошлого приёма вы не проходите ни на один приоритет. Добавьте в конец "
                         "списка запасную программу с запасом в 10+ баллов — её подскажет «🧮 Подобрать программу».")
        if basis == "бюджет":
            lines.append("💳 Платное — отдельное заявление со своими приоритетами; добавьте в сообщение слово "
                         "«платное», чтобы проверить его.")
    lines += ["", "<i>Приоритет №1 — самая желанная программа. Академия рассматривает вас по порядку и зачисляет на "
                  "первую, по которой вы проходите. Менять приоритеты можно до конца приёма документов, "
                  "не чаще раза в 2 часа. Проходной меняется каждый год: это ориентир, а не гарантия.</i>"]
    progs = [p for _, ps in entries for p in ps if len(ps) == 1][:MAX_PRIO]
    return Chance(program_qa.fit("\n".join(lines)), progs)
