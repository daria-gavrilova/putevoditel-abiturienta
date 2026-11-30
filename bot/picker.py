"""Подбор программ по предметам и баллам ЕГЭ.

Данные только из официальных документов РАНХиГС (Москва, 2026/27):
• перечень вступительных испытаний по программам — Perechen_VI-2026.pdf (data/exams.json);
• минимальные баллы по предметам — min_ball_2026.pdf (data/min_scores.json);
• проходные баллы 2025 — страница «Проходной балл 2023–2025» (data/passing_scores.csv).

Конкурсный балл = сумма трёх вступительных испытаний (по одному из каждой позиции перечня).
Индивидуальные достижения (до 10 баллов) в расчёт не входят.
"""
import json
import re
from dataclasses import dataclass, field

import scores

SUBJECTS = ["Русский язык", "Математика (профильная)", "Обществознание", "Иностранный язык", "Информатика",
            "История", "Физика", "Химия", "География", "Литература", "Биология"]
SHORT = {"Русский язык": "Русский", "Математика (профильная)": "Математика", "Обществознание": "Обществознание",
         "Иностранный язык": "Иностр. язык", "Информатика": "Информатика", "История": "История", "Физика": "Физика",
         "Химия": "Химия", "География": "География", "Литература": "Литература", "Биология": "Биология"}
ALIASES = {
    "русский": "Русский язык", "рус": "Русский язык", "математика": "Математика (профильная)",
    "мат": "Математика (профильная)", "матем": "Математика (профильная)", "обществознание": "Обществознание",
    "общество": "Обществознание", "общ": "Обществознание", "обществ": "Обществознание",
    "иностранный": "Иностранный язык", "английский": "Иностранный язык", "англ": "Иностранный язык",
    "немецкий": "Иностранный язык", "французский": "Иностранный язык", "ин": "Иностранный язык",
    "иностр": "Иностранный язык", "информатика": "Информатика", "инф": "Информатика", "икт": "Информатика",
    "история": "История", "ист": "История", "физика": "Физика", "физ": "Физика", "химия": "Химия", "хим": "Химия",
    "география": "География", "гео": "География", "литература": "Литература", "лит": "Литература",
    "биология": "Биология", "био": "Биология",
    # «рус 85, профиль 70»: «профиль», «проф», «профмат» — это профильная математика
    "профиль": "Математика (профильная)", "проф": "Математика (профильная)", "профмат": "Математика (профильная)",
    "профильная": "Математика (профильная)", "профильной": "Математика (профильная)", "профиля": "Математика (профильная)",
}
DATA = scores.DATA


# слова, которые начинаются как название предмета, но предметом не являются
NOT_SUBJECT = ("физкульт", "физическ", "общаг", "общеж", "общий", "общая", "общее", "матер", "истек", "информац", "инд",
               "литр", "химчист", "географическ")


def subject_of(word: str) -> str | None:
    """Предмет по слову: «русскому» → Русский язык, «англ» → Иностранный язык; «язык», «физкультура» → None."""
    w = word.lower().replace("ё", "е")
    if w in ALIASES:
        return ALIASES[w]
    if len(w) < 3 or w.startswith(NOT_SUBJECT):
        return None
    return next((v for k, v in sorted(ALIASES.items(), key=lambda kv: -len(kv[0])) if len(k) >= 3 and w.startswith(k)), None)


def parse_scores(text: str) -> dict[str, int]:
    """«математика 80, русский язык 75, 70 по обществознанию» → {предмет: балл}. Баллы 0–100.

    Сообщение делится на части по запятым, точкам с запятой, переносам строк и «и»; в каждой части предметы и баллы
    сопоставляются по порядку: «рус 85 мат 80» и «85 по русскому» читаются одинаково. Слова «язык», «профильная»,
    «по», «баллов» пропускаются.
    """
    out: dict[str, int] = {}
    low = text.lower().replace("ё", "е")
    for part in re.split(r"[,;\n]|\s+и\s+", low):
        tokens = []
        for word, num in re.findall(r"([a-zа-я]+)|(\d{1,3})", part):
            if num:
                tokens.append(("n", int(num)))
            else:
                subj = subject_of(word)
                if subj:
                    tokens.append(("s", subj))
        # склеиваем соседние «предмет, балл» в любом порядке; первым идёт тот тип, с которого начинается часть
        i = 0
        while i < len(tokens) - 1:
            (t1, v1), (t2, v2) = tokens[i], tokens[i + 1]
            if t1 != t2:
                subj, num = (v1, v2) if t1 == "s" else (v2, v1)
                if 0 <= num <= 100:
                    out[subj] = num
                i += 2
            else:
                i += 1
    if MATH in out and (is_base_math(low) or out[MATH] <= 5):
        del out[MATH]   # базовая математика (оценка 2–5) для поступления в вуз не засчитывается
    return out


BASE_MATH = re.compile(r"баз\w*\s+(уров\w*\s+)?мат|мат\w*\s+(\w+\s+)?(баз|на\s+[2-5]\b|оценк)")
MATH = "Математика (профильная)"
BASE_NOTE = "ℹ️ Базовая математика для поступления в вуз не засчитывается: программы с математикой требуют профильный ЕГЭ."


def is_base_math(text: str) -> bool:
    return bool(BASE_MATH.search(text.lower().replace("ё", "е")))


_exams = json.load(open(DATA / "exams.json", encoding="utf-8"))
_mins = json.load(open(DATA / "min_scores.json", encoding="utf-8"))
_progs = scores.load()


def _norm(s):
    return re.sub(r"[^a-zа-я0-9]", "", s.lower().replace("ё", "е"))


def _min(basis, program, subject, form="очная"):
    for key, tbl in _mins["особые"].items():
        if key.lower() in program.lower() and subject in tbl[basis]:
            return tbl[basis][subject]
    if form != "очная":  # очно-заочная и заочная: на бюджет и платное действуют одинаковые минимумы
        return _mins["очно-заочная"]["значения"].get(subject)
    return _mins[basis].get(subject)


def _match(ex, basis: str | None = None):
    """Строка официальной таблицы проходных баллов для программы (или None).

    На сайте у одной программы бывает две строки: общая строка с бюджетными баллами (несколько программ через точку)
    и отдельная строка с баллом на платное. Поэтому из подходящих строк берётся та, где есть данные для нужной основы:
    сначала точное совпадение названия, потом частичное.
    """
    parts = [p.strip() for p in re.split(r"\"\s*\d+\.\s*Образовательная программа\s*\"", ex["program"])]
    n = [_norm(p) for p in parts]
    exact, partial = [], []
    for p in _progs:
        if p.form != ex["form"]:
            continue
        pn = _norm(p.name)
        if any(x and x == pn for x in n):
            exact.append(p)
        elif any(x and (x in pn or pn in x) for x in n):
            partial.append(p)
    cands = exact + partial
    if not cands:
        return None
    basis = basis or ex.get("basis")
    if basis == "договор":
        return next((p for p in cands if p.paid25), cands[0])
    if basis == "бюджет":
        return next((p for p in cands if p.has_budget()), cands[0])
    return cands[0]


@dataclass
class Result:
    code: str
    direction: str
    program: str
    inst: str
    form: str
    basis: str
    total: int | None
    status: str          # above | near | below | nodata | quota | missing
    passing: int | None
    diff: int | None
    picked: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    quota_only: bool = False


def evaluate(user: dict[str, int], basis: str = "бюджет", forms=("очная",)) -> list[Result]:
    res = []
    seen = set()
    for ex in _exams:
        if ex["basis"] != basis or ex["section"] != "БАКАЛАВРИАТ" or ex["form"] not in forms:
            continue
        key = (ex["code"], ex["program"], ex["form"])
        if key in seen:
            continue
        seen.add(key)
        program = re.split(r"\"\s*\d+\.", ex["program"])[0].strip()
        picked, missing, total = [], [], 0
        for slot in ex["slots"]:
            best = None
            for opt in slot["options"]:
                have = user.get(opt)
                need = _min(basis, ex["program"], opt, ex["form"])
                if have is not None and need is not None and have >= need and (best is None or have > best[1]):
                    best = (opt, have)
            if best:
                picked.append(best)
                total += best[1]
            else:
                missing.append([o for o in slot["options"]])
        m = _match(ex)
        passing, quota = None, False
        if m:
            if basis == "бюджет":
                passing, quota = m.real(scores.LAST), m.quota[scores.LAST]
            else:
                passing = m.paid25
        if missing:
            res.append(Result(ex["code"], ex["direction"], program, ex["institute"], ex["form"], basis, None,
                              "missing", passing, None, picked, missing, quota))
            continue
        if passing is None:
            # «только БВИ и квоты» — по общему конкурсу мест фактически не было: такие программы идут отдельной группой
            status, diff = ("quota" if quota else "nodata"), None
        else:
            diff = total - passing
            status = "above" if diff >= 10 else "near" if diff >= -9 else "below"
        res.append(Result(ex["code"], ex["direction"], program, ex["institute"], ex["form"], basis, total, status,
                          passing, diff, picked, [], quota))
    return res


GROUPS = [
    ("above", "✅ Сумма заметно выше прошлогоднего проходного балла (от +10)"),
    ("near", "🟡 Рядом с прошлогодним проходным баллом (в пределах ±9)"),
    ("nodata", "ℹ️ Проходного балла для сравнения нет"),
    ("below", "🔻 Ниже прошлогоднего проходного балла"),
    ("quota", "🔒 В прошлом году на бюджет зачислили только олимпиадников и поступавших по квотам"),
]


def explain_missing(r: Result) -> str:
    parts = []
    for opts in r.missing:
        parts.append(" / ".join(SHORT.get(o, o) for o in opts))
    return "нужен балл не ниже минимума по: " + "; ".join(parts)


def format_user(user: dict[str, int]) -> str:
    return ", ".join(f"{SHORT[s]} {user[s]}" for s in SUBJECTS if s in user)


def reload() -> None:
    """Перечитывает данные после автообновления (sync.py)."""
    global _exams, _mins, _progs
    _progs = scores.load()
    _exams = json.load(open(DATA / "exams.json", encoding="utf-8"))
    _mins = json.load(open(DATA / "min_scores.json", encoding="utf-8"))
