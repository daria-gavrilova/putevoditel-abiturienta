"""База знаний бота в Excel (data/knowledge.xlsx): программы, сроки, скидки, настройки, источники конкурсных списков.

Сотрудники правят файл в Excel, бот перечитывает его при запуске и по /reload. Столбцы ищутся по заголовкам, поэтому
их порядок можно менять; нельзя переименовывать листы и заголовки. Первичная сборка — build_knowledge.py.
"""
import datetime
import re
from dataclasses import dataclass, field

import scores

FILE = scores.DATA / "knowledge.xlsx"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]

PROGRAM_COLS = ["номер страницы", "уровень", "код", "направление", "программа", "институт", "форма", "срок обучения",
                "мест бюджет", "мест платно", "особая квота", "отдельная квота", "целевая квота", "стоимость в год, ₽",
                "проходной 2025 бюджет", "проходной 2025 платно", "описание", "треки", "дисциплины", "профессии",
                "страница", "учебный план", "примечание"]
DEADLINE_COLS = ["ключ", "раздел", "событие", "дата", "время", "примечание"]
DISCOUNT_COLS = ["вид", "кому и условия", "размер, %", "размер (текст)", "на какой срок", "как получить", "в калькуляторе",
                 "источник"]
LIST_COLS = ["файл или ссылка", "код", "программа", "форма", "основание", "категория", "мест"]


@dataclass
class Program:
    id: str
    level: str
    code: str
    direction: str
    name: str
    institute: str
    form: str
    term: str
    places_budget: int | None
    places_paid: int | None
    quota_special: int | None
    quota_separate: int | None
    quota_target: int | None
    cost: int | None
    pass_budget: str
    pass_paid: str
    description: str
    tracks: list = field(default_factory=list)
    disciplines: list = field(default_factory=list)
    careers: list = field(default_factory=list)
    url: str = ""
    plan: str = ""
    note: str = ""

    @property
    def title(self) -> str:
        return self.name + ("" if self.form == "очная" else f" ({self.form})")


@dataclass
class Deadline:
    key: str
    section: str
    event: str
    date: str
    time: str
    note: str


@dataclass
class Discount:
    kind: str
    who: str
    percent: float | None
    size: str
    term: str
    how: str
    in_calc: bool
    source: str


@dataclass
class ListSource:
    source: str
    code: str
    program: str
    form: str
    basis: str
    category: str
    places: int | None


@dataclass
class KB:
    programs: list[Program]
    deadlines: list[Deadline]
    discounts: list[Discount]
    settings: dict
    list_sources: list[ListSource]

    def program(self, pid: str) -> Program | None:
        return next((p for p in self.programs if p.id == pid), None)

    def directions(self) -> list[tuple[str, str, int]]:
        """(код, направление, число программ) в порядке кодов."""
        cnt: dict[tuple, int] = {}
        for p in self.programs:
            cnt[(p.code, p.direction)] = cnt.get((p.code, p.direction), 0) + 1
        return [(c, d, n) for (c, d), n in sorted(cnt.items())]

    def in_direction(self, code: str) -> list[Program]:
        return [p for p in self.programs if p.code == code]


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime.datetime):
        v = v.date()
    if isinstance(v, datetime.date):
        return f"{v.day} {MONTHS[v.month - 1]}"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _int(v) -> int | None:
    s = _s(v).replace(" ", "").replace("\xa0", "")
    return int(s) if re.fullmatch(r"\d+", s) else None


def _list(v) -> list[str]:
    return [x.strip() for x in re.split(r"[;\n]", _s(v)) if x.strip()]


def _rows(wb, sheet: str) -> list[dict]:
    if sheet not in wb.sheetnames:
        return []
    it = wb[sheet].iter_rows(values_only=True)
    head = [_s(h).lower() for h in next(it, [])]
    out = []
    for r in it:
        if r is None or all(c is None or _s(c) == "" for c in r):
            continue
        out.append({h: r[i] if i < len(r) else None for i, h in enumerate(head) if h})
    return out


def load(path=None) -> KB:
    """Читает базу; если файла нет — пустая база (бот работает на старых данных)."""
    path = path or FILE
    if not path.exists():
        return KB([], [], [], {}, [])
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    progs = []
    for r in _rows(wb, "Программы"):
        pid = _s(r.get("номер страницы"))
        name = _s(r.get("программа"))
        if not pid or not name:
            continue
        progs.append(Program(
            id=pid.zfill(6) if pid.isdigit() else pid, level=_s(r.get("уровень")) or "Бакалавриат", code=_s(r.get("код")),
            direction=_s(r.get("направление")), name=name, institute=_s(r.get("институт")),
            form=(_s(r.get("форма")) or "очная").lower(), term=_s(r.get("срок обучения")),
            places_budget=_int(r.get("мест бюджет")), places_paid=_int(r.get("мест платно")),
            quota_special=_int(r.get("особая квота")), quota_separate=_int(r.get("отдельная квота")),
            quota_target=_int(r.get("целевая квота")), cost=_int(r.get("стоимость в год, ₽")),
            pass_budget=_s(r.get("проходной 2025 бюджет")), pass_paid=_s(r.get("проходной 2025 платно")),
            description=_s(r.get("описание")), tracks=_list(r.get("треки")), disciplines=_list(r.get("дисциплины")),
            careers=_list(r.get("профессии")), url=_s(r.get("страница")), plan=_s(r.get("учебный план")),
            note=_s(r.get("примечание"))))
    dls = [Deadline(_s(r.get("ключ")).lower(), _s(r.get("раздел")), _s(r.get("событие")), _s(r.get("дата")),
                    _s(r.get("время")), _s(r.get("примечание"))) for r in _rows(wb, "Сроки") if _s(r.get("событие"))]
    disc = []
    for r in _rows(wb, "Скидки"):
        if not _s(r.get("вид")):
            continue
        pct = _s(r.get("размер, %")).replace(",", ".").replace("%", "")
        disc.append(Discount(_s(r.get("вид")), _s(r.get("кому и условия")),
                             float(pct) if re.fullmatch(r"\d+(\.\d+)?", pct) else None,
                             _s(r.get("размер (текст)")) or (f"{pct}%" if pct else ""), _s(r.get("на какой срок")),
                             _s(r.get("как получить")), _s(r.get("в калькуляторе")).lower() in ("да", "yes", "1", "+"),
                             _s(r.get("источник"))))
    settings = {}
    for r in _rows(wb, "Настройки"):
        v = r.get("значение")
        if isinstance(v, datetime.datetime):
            v = v.date()
        settings[_s(r.get("параметр")).lower()] = v.isoformat() if isinstance(v, datetime.date) else _s(v)
    srcs = [ListSource(_s(r.get("файл или ссылка")), _s(r.get("код")), _s(r.get("программа")), _s(r.get("форма")).lower(),
                       _s(r.get("основание")).lower(), _s(r.get("категория")).lower(), _int(r.get("мест")))
            for r in _rows(wb, "Конкурсные списки") if _s(r.get("файл или ссылка"))]
    wb.close()
    return KB(progs, dls, disc, settings, srcs)


_cache: dict = {}


def get() -> KB:
    """База из файла; перечитывается, если файл изменился."""
    try:
        mt = FILE.stat().st_mtime
    except OSError:
        mt = None
    if _cache.get("mtime") != mt or "kb" not in _cache:
        _cache["kb"], _cache["mtime"] = load(), mt
    return _cache["kb"]


def reload() -> KB:
    _cache.clear()
    return get()
