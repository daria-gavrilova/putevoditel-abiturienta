"""Конкурсные списки: загрузка выгрузок приёмной комиссии, место по уникальному коду и расчёт прохода по приоритетам.

Откуда берутся списки. Страница списков на my.ranepa.ru защищена капчей, поэтому бот не читает её сам. Списки дают
файлами: администратор отправляет боту выгрузку (XLSX, CSV или сохранённую HTML-страницу), бот кладёт её в data/lists/,
или на листе «Конкурсные списки» базы знаний указывается прямая ссылка на выгрузку без капчи (её забирает сверка).
Один файл — одна конкурсная группа (программа + форма + основание + категория). Сведения о группе берутся с листа
«Конкурсные списки» (по имени файла), а если строки нет — из шапки файла («Всего мест: 25», «Основание поступления…»).

Как считается проход. В списке поступающие уже упорядочены по правилам приёма (БВИ, баллы, преимущества), поэтому
порядок строк файла (или столбец «№») — это конкурсное место. Проход по приоритетам считается так же, как «высший
проходной приоритет»: каждый поступающий сначала претендует на программу с приоритетом 1; если в ней он не входит в число
мест, переходит к следующему приоритету и так далее (алгоритм отложенного принятия). Считается два варианта:
• «по всем заявлениям» — как если бы согласия подали все;
• «среди подавших согласие» — только те, у кого в списке отмечено согласие (на платное — договор); сам поступающий
  учитывается, даже если согласия ещё нет, чтобы было видно, хватит ли ему баллов.
Это оценка по текущему списку: до приказа о зачислении места меняются, перераспределение мест между квотами
и общим конкурсом не учитывается.
"""
import csv
import datetime
import hashlib
import heapq
import html
import io
import json
import pathlib
import re
import time
from dataclasses import dataclass, field

import kb
import scores
import storage

DIR = scores.DATA / "lists"
EXT = (".xlsx", ".csv", ".txt", ".html", ".htm")


@dataclass
class Entry:
    uid: str
    rank: int
    total: float | None
    priority: int | None
    consent: bool | None


@dataclass
class Group:
    key: str
    title: str = ""
    code: str = ""
    program: str = ""
    form: str = ""
    basis: str = ""
    category: str = ""
    places: int | None = None
    entries: list[Entry] = field(default_factory=list)
    error: str = ""

    @property
    def name(self) -> str:
        bits = [self.program or self.title or re.sub(r"\.\w+$", "", self.key)]
        if self.form and self.form != "очная":
            bits.append(f"({self.form})")
        return " ".join(bits)

    @property
    def paid(self) -> bool:
        return self.basis.startswith(("договор", "плат", "полное"))


def norm_uid(s) -> str:
    """Уникальный код или СНИЛС без пробелов, дефисов и ведущих апострофов: «174-574-970 13» → «17457497013»."""
    return re.sub(r"[^0-9a-zа-я]", "", str(s or "").lower())


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


# ---------- чтение файлов ----------

def rows_from_bytes(name: str, data: bytes) -> tuple[list[list[str]], str]:
    """(строки таблицы, текст вокруг таблицы для шапки)."""
    low = name.lower()
    if low.endswith(".xlsx") or data[:2] == b"PK":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
        return rows, "\n".join(" ".join(c for c in r if c) for r in rows[:15])
    text = None
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    text = text or data.decode("utf-8", "ignore")
    if low.endswith((".html", ".htm")) or re.search(r"<table", text[:200000], re.I):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, "html.parser")
        tables = soup.find_all("table")
        if not tables:
            return [], soup.get_text("\n")
        best = max(tables, key=lambda t: len(t.find_all("tr")))
        rows = [[_cell(c.get_text(" ")) for c in tr.find_all(["td", "th"])] for tr in best.find_all("tr")]
        return rows, soup.get_text("\n")[:5000]
    sample = text[:5000]
    delim = max([";", "\t", ","], key=sample.count)
    rows = [[_cell(c) for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]
    return rows, "\n".join(" ".join(r) for r in rows[:15])


HEAD = {
    "uid": re.compile(r"уникальн|снилс|идентификатор|код\s*поступающ|^код$|^id$", re.I),
    "rank": re.compile(r"^№|^n$|^место|^позиция|^номер$|п/п", re.I),
    "total": re.compile(r"сумм.*балл|балл.*сумм|^сумма|конкурсн\w* балл|^итого|^всего баллов|^баллы?$", re.I),
    "priority": re.compile(r"приоритет", re.I),
    "consent": re.compile(r"согласи|договор|оригинал", re.I),
}


def _header(rows: list[list[str]]) -> tuple[int, dict] | None:
    for i, r in enumerate(rows[:60]):
        cols: dict[str, int] = {}
        for j, c in enumerate(r):
            for key, rx in HEAD.items():
                if key in cols or not c:
                    continue
                if key == "total" and re.search(r"инд|дост|ид\b", c, re.I):
                    continue
                if key == "priority" and re.search(r"высш", c, re.I) and any(re.search(r"приоритет", x, re.I) and not
                                                                            re.search(r"высш", x, re.I) for x in r):
                    continue
                if rx.search(c):
                    cols[key] = j
        if "uid" in cols:
            return i, cols
    return None


YES = re.compile(r"^(да|\+|✓|✔|v|1|yes|true|есть|подан\w*|заключ\w*|оплач\w*)$", re.I)


def _consent(v: str) -> bool:
    v = v.strip()
    return bool(v) and bool(YES.match(v) or re.search(r"\bда\b|подан|заключ", v, re.I)) and not re.search(r"\bнет\b|\bне\b", v, re.I)


def _num(v: str) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", v or "")
    return float(m.group().replace(",", ".")) if m else None


def meta_from_text(text: str) -> dict:
    t = re.sub(r"[ \t\xa0]+", " ", text)
    out = {}
    m = re.search(r"(?:всего мест|количество мест|число мест|мест)\s*[:\-–]?\s*(\d+)", t, re.I)
    if m:
        out["places"] = int(m.group(1))
    for key, rx in (("title", r"конкурсная группа\s*[-–:]\s*([^\n]+)"),
                    ("form", r"форма обучения\s*[-–:]\s*([а-я\- ]+)"),
                    ("basis", r"основание поступления\s*[-–:]\s*([^\n]+)"),
                    ("category", r"категория при[её]ма\s*[-–:]\s*([^\n]+)"),
                    ("program", r"(?:профиль|образовательная программа|программа)\s*[-–:]\s*([^\n]+)")):
        m = re.search(rx, t, re.I)
        if m:
            out[key] = m.group(1).strip().rstrip(".")
    m = re.search(r"\b(\d\d\.0[3-5]\.\d\d)\b", t)
    if m:
        out["code"] = m.group(1)
    if "basis" in out:
        b = out["basis"].lower()
        out["basis"] = "договор" if re.search(r"возмещ|договор|плат", b) else "бюджет"
    if "form" in out:
        out["form"] = out["form"].lower().strip()
    return out


def parse(name: str, data: bytes) -> Group:
    g = Group(key=name)
    rows, text = rows_from_bytes(name, data)
    h = _header(rows)
    if not h:
        g.error = "не найдена таблица со столбцом «Уникальный код»"
        return g
    i, cols = h
    for k, v in meta_from_text(text + "\n" + "\n".join(" ".join(r) for r in rows[:i])).items():
        setattr(g, k, v)
    seen = set()
    for n, r in enumerate(rows[i + 1:], 1):
        if len(r) <= cols["uid"]:
            continue
        uid = norm_uid(r[cols["uid"]])
        if len(uid) < 4 or uid in seen or not re.search(r"\d", uid):
            continue
        seen.add(uid)
        get = lambda k: r[cols[k]] if k in cols and cols[k] < len(r) else ""
        rank = _num(get("rank"))
        pr = _num(get("priority"))
        g.entries.append(Entry(uid, int(rank) if rank else n, _num(get("total")), int(pr) if pr else None,
                               _consent(get("consent")) if "consent" in cols else None))
    g.entries.sort(key=lambda x: x.rank)
    if not g.entries:
        g.error = "в таблице нет строк с кодами поступающих"
    return g


# ---------- набор списков ----------

@dataclass
class Lists:
    groups: list[Group]
    loaded: str = ""
    cache: dict = field(default_factory=dict)   # распределение «по всем заявлениям» считается один раз на набор списков

    def by_uid(self, uid: str) -> list[tuple[Group, Entry, int]]:
        out = []
        for g in self.groups:
            for pos, x in enumerate(g.entries, 1):
                if x.uid == uid:
                    out.append((g, x, pos))
        return out


def _apply_sheet(g: Group, srcs: list[kb.ListSource]) -> None:
    for s in srcs:
        if s.source and (s.source == g.key or s.source.rsplit("/", 1)[-1] == g.key or _safe(s.source) == g.key):
            for attr in ("code", "program", "form", "basis", "category"):
                if getattr(s, attr):
                    setattr(g, attr, getattr(s, attr))
            if s.places is not None:
                g.places = s.places


def _safe(src: str) -> str:
    base = re.sub(r"[^\w.\-]+", "_", src.rsplit("/", 1)[-1] or "list")[:60]
    if src.startswith("http"):
        base = hashlib.sha1(src.encode()).hexdigest()[:8] + "_" + base
    return base if base.lower().endswith(EXT) else base + ".html"


def load(path: pathlib.Path | None = None) -> Lists:
    path = path or DIR
    groups = []
    srcs = kb.get().list_sources
    if path.exists():
        for f in sorted(path.iterdir()):
            if f.suffix.lower() in EXT and f.is_file():
                try:
                    g = parse(f.name, f.read_bytes())
                except Exception as ex:  # повреждённый файл не должен ломать остальные списки
                    g = Group(key=f.name, error=f"не удалось прочитать файл: {ex}")
                _apply_sheet(g, srcs)
                groups.append(g)
    stamp = max((f.stat().st_mtime for f in path.iterdir()), default=None) if path.exists() else None
    loaded = datetime.datetime.fromtimestamp(stamp).strftime("%d.%m %H:%M") if stamp else ""
    return Lists(groups, loaded)


_cache: dict = {}


def get() -> Lists:
    if "lists" not in _cache:
        _cache["lists"] = load()
    return _cache["lists"]


def reload() -> Lists:
    _cache.clear()
    return get()


def save_file(name: str, data: bytes) -> pathlib.Path:
    DIR.mkdir(parents=True, exist_ok=True)
    f = DIR / _safe(name)
    f.write_bytes(data)
    return f


def summary(ls: Lists) -> str:
    ok = [g for g in ls.groups if not g.error]
    bad = [g for g in ls.groups if g.error]
    lines = [f"Конкурсных списков загружено: {len(ok)}" + (f" (обновлены {ls.loaded})" if ls.loaded else "")]
    for g in ok[:40]:
        lines.append(f"• {g.name} · {g.basis or 'основа ?'} · {g.category or 'общий конкурс'} · "
                     f"мест {g.places if g.places is not None else '?'} · в списке {len(g.entries)}")
    if len(ok) > 40:
        lines.append(f"… и ещё {len(ok) - 40}")
    no_places = [g for g in ok if g.places is None]
    if no_places:
        lines.append(f"⚠️ Без числа мест: {len(no_places)} — для них бот покажет только место в списке. Укажите «мест» на листе "
                     "«Конкурсные списки» базы знаний.")
    for g in bad:
        lines.append(f"⚠️ {g.key}: {g.error}")
    return "\n".join(lines)


# ---------- расчёт прохода ----------

def allocate(groups: list[Group], keep=lambda g, x: True) -> dict[str, str]:
    """Распределение по приоритетам (отложенное принятие): код → ключ группы, по которой поступающий проходит.

    Учитываются группы с известным числом мест и записи, для которых keep(группа, запись) истинно.
    Ранжирование внутри группы — по месту в списке.
    """
    pos: dict[str, dict[str, int]] = {}
    places: dict[str, int] = {}
    apps: dict[str, list[tuple[int, int, str]]] = {}
    for gi, g in enumerate(groups):
        if g.places is None or g.error:
            continue
        places[g.key] = g.places
        pos[g.key] = {}
        for p, x in enumerate(g.entries):
            if not keep(g, x):
                continue
            pos[g.key][x.uid] = p
            apps.setdefault(x.uid, []).append((x.priority if x.priority is not None else 99, gi, g.key))
    for a in apps.values():
        a.sort()
    held: dict[str, list[tuple[int, str]]] = {k: [] for k in places}  # max-кучи по месту в списке
    nxt = {u: 0 for u in apps}
    queue = list(apps)
    while queue:
        u = queue.pop()
        while nxt[u] < len(apps[u]):
            g = apps[u][nxt[u]][2]
            nxt[u] += 1
            if places[g] <= 0:
                continue
            heapq.heappush(held[g], (-pos[g][u], u))
            if len(held[g]) > places[g]:
                _, out = heapq.heappop(held[g])
                if out == u:
                    continue
                queue.append(out)
            break
    return {u: g for g, h in held.items() for _, u in h}


def cutoffs(groups: list[Group], alloc: dict[str, str]) -> dict[str, float | None]:
    """Балл последнего проходящего в каждой группе (текущий «проходной»)."""
    out: dict[str, float | None] = {}
    for g in groups:
        ins = [x.total for x in g.entries if alloc.get(x.uid) == g.key and x.total is not None]
        out[g.key] = min(ins) if ins else None
    return out


@dataclass
class Row:
    group: Group
    entry: Entry
    pos: int                    # место в списке
    pos_consent: int | None     # место среди подавших согласие (сам поступающий учитывается)
    passes_all: bool | None     # проходит по всем заявлениям
    passes_consent: bool | None
    cutoff: float | None


def status(ls: Lists, uid: str) -> list[Row]:
    uid = norm_uid(uid)
    mine = ls.by_uid(uid)
    if not mine:
        return []
    if "alloc" not in ls.cache:
        alloc = allocate(ls.groups)
        ls.cache.update(alloc=alloc, cut=cutoffs(ls.groups, alloc))
    alloc_all, cut = ls.cache["alloc"], ls.cache["cut"]
    has_consent = any(x.consent is not None for g in ls.groups for x in g.entries)
    alloc_c = allocate(ls.groups, lambda g, x: x.consent or x.uid == uid) if has_consent else {}
    rows = []
    for g, x, p in mine:
        pc = None
        if x.consent is not None:
            pc = sum(1 for y in g.entries[:p] if y.consent or y.uid == uid)
        known = g.places is not None and not g.error
        rows.append(Row(g, x, p, pc, (alloc_all.get(uid) == g.key) if known else None,
                        (alloc_c.get(uid) == g.key) if known and has_consent else None, cut.get(g.key)))
    rows.sort(key=lambda r: (r.group.paid, r.entry.priority if r.entry.priority is not None else 99, r.group.name))
    return rows


NUM = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣", 9: "9️⃣", 10: "🔟"}


def _places_word(n: int) -> str:
    return "месте" if n % 10 == 1 and n % 100 != 11 else "местах"


def _fmt(v: float | None) -> str:
    return "—" if v is None else (f"{v:g}")


def status_text(ls: Lists, uid: str, limit: int = 3800) -> str:
    rows = status(ls, uid)
    code = html.escape(norm_uid(uid))
    if not rows:
        return (f"🏁 Код <b>{code}</b> в загруженных конкурсных списках не найден.\n\n"
                "Проверьте код: это уникальный код поступающего из заявления на Госуслугах или из личного кабинета "
                "поступающего (иногда в списках указан СНИЛС). Если списки на сайте обновились недавно, бот увидит их "
                "после следующей загрузки.")
    out = [f"🏁 <b>Конкурсные списки · код {code}</b>"]
    if ls.loaded:
        out.append(f"<i>Списки обновлены {ls.loaded}</i>")
    for paid in (False, True):
        part = [r for r in rows if r.group.paid == paid]
        if not part:
            continue
        out += ["", "<b>💳 Платное обучение</b>" if paid else "<b>🎓 Бюджет</b>"]
        win = next((r for r in part if r.passes_all), None)
        win_c = next((r for r in part if r.passes_consent), None)
        for r in part:
            g, x = r.group, r.entry
            pr = x.priority
            badge = NUM.get(pr, f"{pr}.") if pr else "•"
            cat = f" · {html.escape(g.category)}" if g.category and "общ" not in g.category else ""
            out.append(f"{badge} <b>{html.escape(g.name)}</b>{cat}")
            places = f" при {g.places} {_places_word(g.places)}" if g.places is not None else ""
            if r.passes_all is None:
                state = "ℹ️ число мест не загружено — видно только место в списке"
            elif r.passes_all:
                state = "✅ сейчас проходите"
            elif win and pr and win.entry.priority and pr > win.entry.priority:
                state = f"⬜ не рассматривается: проходите по приоритету {win.entry.priority}"
            else:
                state = "❌ сейчас не проходите"
            out.append(f"   {state}")
            line = f"   место {r.pos} из {len(g.entries)} в списке{places}"
            if x.total is not None:
                line += f" · баллы {_fmt(x.total)}"
            out.append(line)
            if r.cutoff is not None and r.passes_all is not None:
                out.append(f"   проходной сейчас: {_fmt(r.cutoff)}")
            if x.consent is not None:
                cons = "согласие подано ✅" if x.consent else ("договор не отмечен" if g.paid else "согласия нет")
                c = f"   {cons}; среди подавших согласие — место {r.pos_consent}"
                if r.passes_consent:
                    c += " ✅ проходите"
                elif r.passes_consent is not None:
                    higher = win_c and pr and win_c.entry.priority and pr > win_c.entry.priority
                    c += " ⬜ проходите по более высокому приоритету" if higher else " ❌ не проходите"
                out.append(c)
        if win:
            out.append(f"\nИтог: сейчас проходите по приоритету {win.entry.priority or '—'} — «{html.escape(win.group.name)}».")
        elif any(r.passes_all is not None for r in part):
            out.append("\nИтог: сейчас ни по одному приоритету не проходите. Следите за списками — места меняются.")
    out += ["", "<i>Это расчёт по текущим спискам, а не решение о зачислении: до приказа места меняются, "
                "а зачисляют только с согласием (на платное — с договором).</i>"]
    text = "\n".join(out)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


def signature(ls: Lists, uid: str) -> str:
    """Короткий отпечаток статуса: меняется, только когда меняется проход по какой-то программе."""
    rows = status(ls, uid)
    return hashlib.sha1(json.dumps([(r.group.key, r.passes_all, r.passes_consent) for r in rows]).encode()).hexdigest()[:12]


# ---------- подписки на изменения ----------

LIST_SUBSCRIPTIONS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS list_subs (chat INTEGER PRIMARY KEY, code TEXT, sig TEXT, ts INTEGER)"
)


def subscribe(chat: int, uid: str, sig: str) -> None:
    with storage.transaction(LIST_SUBSCRIPTIONS_SCHEMA) as con:
        con.execute("INSERT OR REPLACE INTO list_subs VALUES (?,?,?,?)", (chat, norm_uid(uid), sig, int(time.time())))


def unsubscribe(chat: int) -> bool:
    with storage.transaction(LIST_SUBSCRIPTIONS_SCHEMA) as con:
        return con.execute("DELETE FROM list_subs WHERE chat=?", (chat,)).rowcount > 0


def subscription(chat: int) -> str | None:
    with storage.transaction(LIST_SUBSCRIPTIONS_SCHEMA) as con:
        r = con.execute("SELECT code FROM list_subs WHERE chat=?", (chat,)).fetchone()
    return r[0] if r else None


def changed(ls: Lists) -> list[tuple[int, str]]:
    """Подписчики, у которых изменился статус после обновления списков: [(chat, код)]. Отпечатки обновляются."""
    out = []
    with storage.transaction(LIST_SUBSCRIPTIONS_SCHEMA) as con:
        subs = con.execute("SELECT chat, code, sig FROM list_subs").fetchall()
        for chat, code, sig in subs:
            new = signature(ls, code)
            if new != sig:
                out.append((chat, code))
                con.execute("UPDATE list_subs SET sig=?, ts=? WHERE chat=?", (new, int(time.time()), chat))
    return out


HOW = ("ℹ️ <b>Как бот считает проход</b>\n\n"
       "• Место — позиция в официальном списке (там уже учтены БВИ, сумма баллов и преимущества).\n"
       "• Проход по приоритетам: каждый поступающий сначала претендует на программу с приоритетом 1; если не входит в число "
       "мест, рассматривается следующий приоритет. Так считает и Академия («высший проходной приоритет»).\n"
       "• «Сейчас проходите» — расчёт по всем заявлениям, как если бы согласия подали все.\n"
       "• «Среди подавших согласие» — только поступающие с согласием (на платное — с договором). Вы учитываетесь в любом "
       "случае, чтобы было видно, хватает ли баллов.\n"
       "• «⬜ не рассматривается» — вы уже проходите по более высокому приоритету.\n\n"
       "Это ориентир, а не решение о зачислении: списки меняются до приказа, а места квот, которые не заняты, могут "
       "перейти в общий конкурс.")
