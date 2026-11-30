"""Вопросы о программах свободным текстом: «сколько стоит юрфак», «сколько бюджетных мест на ГМУ», «какие экзамены
на бизнес-информатику».

Бот находит в вопросе программу или направление (по названию, коду 38.03.02 или разговорному названию: «юрфак», «гму»,
«пиар», «айти») и тему вопроса (цена, места, экзамены, проходной балл, дисциплины, профессии, срок, скидки) и отвечает
данными из базы знаний (data/knowledge.xlsx), проходных баллов 2023–2025 и итогов приёма 2025.

Чтобы не перехватывать общие вопросы («как перевестись на другую программу», «сколько стоит общежитие»), ответ даётся,
только если найдены и программа (направление), и тема — или если сообщение почти целиком состоит из названия программы.
"""
import html
import pathlib
import re
from dataclasses import dataclass, field

import curricula
import kb
from rapidfuzz import fuzz
import picker
import programs
import scores

# ---------- темы вопроса ----------

INTENTS = [
    ("cost", r"стои|стоимост|цен[аыуе]\b|цена|сколько плат|платить|оплат|деньг|руб|дорог|дешев|прайс|почем"),
    ("discount", r"скидк"),
    ("places", r"\bмест|сколько (берут|принима|человек|набира)|набор\b|есть (ли )?бюджет|бюджет есть|бюджетн\w* мест|квот"),
    ("passing", r"проходн|сколько баллов|какой балл|баллы нужн|баллов нужн|хватит ли|шанс|поступлю ли|пройду ли|средн\w* балл|как\w* конкурс\b|конкурс\s+на\b|человек\s+на\s+место"),
    ("exams", r"экзамен|вступительн|сдава|сдать|какие егэ|какие предметы|предметы нужн|что нужно сдать|минимальн\w* балл"
              r"|\bбез (математик|истори|обществ|информатик|англ|иностр|физик)"
              r"|нуж[ен]\w* (ли )?(профильн\w* |базов\w* )?(математ|истори|обществ|информат|англ|иностр|физик|литерат|биолог|хими|географ)"
              r"|(математ|истори|обществ|информат|англ|иностр|физик|литерат|биолог|хими|географ)\w* (нуж[ен]|обязат|сдава)"
              r"|профильн\w*.{0,15}(или|либо).{0,8}баз|баз\w*.{0,15}(или|либо).{0,8}профильн|какую математик"
              r"|нужн\w* (ли )?(профильн|базов)|каки\w* предмет|предмет\w* (нужн|сдава|для поступ)|что сдавать|что нужно сдать"),
    ("disciplines", r"дисциплин|изуча|учат|учебн\w* план|чему учат|что проходят|курсы на|предметы на програм|практик"),
    ("careers", r"кем работ|професси|работ\w* после|трудоустр|карьер|куда устро"),
    ("term", r"сколько лет|срок обучения|сколько учиться|длится|сколько длится|продолжительност|есть ли (очно-)?заоч"
              r"|заочк|форм\w* обучени|вечерн"),
    ("about", r"расскажи|что за программ|о программе|подробн|описани|что такое программ|чем занима"),
]
# «какие предметы изучают» — это дисциплины, а не экзамены
DISC_OVERRIDES = re.compile(r"предмет\w* (изуча|прохо|буд)|изуча\w* предмет")


MATH_NOTE = "<i>Математика — профильного уровня: ЕГЭ по базовой математике для поступления в вуз не засчитывается.</i>"


def intents(text: str) -> list[str]:
    low = text.lower().replace("ё", "е")
    out = [name for name, rx in INTENTS if re.search(rx, low)]
    if "exams" in out and DISC_OVERRIDES.search(low):
        out.remove("exams")
        if "disciplines" not in out:
            out.append("disciplines")
    if "passing" in out and "exams" in out and not re.search(r"экзамен|вступительн|сдава|сдать|предмет", low):
        out.remove("exams")  # «минимальный балл» без слова «экзамен» — про проходной
    return out


# ---------- программы и направления ----------

STOP = {"какой", "какая", "какие", "сколько", "стоит", "стоимость", "программа", "программы", "программе", "программу",
        "направление", "направления", "направлении", "обучение", "обучения", "учиться", "можно", "нужно", "есть", "будет",
        "бюджет", "бюджете", "платно", "платное", "мест", "места", "баллы", "балл", "баллов", "проходной", "экзамены",
        "экзамен", "предметы", "очная", "очно", "заочная", "заочно", "форма", "академии", "ранхигс", "москве", "москва",
        "где", "как", "что", "это", "для", "на", "по", "в", "и", "а", "у", "о", "об", "с", "за", "ли", "мне", "год"}
GENERIC = {"програм", "направ", "обучен", "профил", "москва"}

# разговорные и сокращённые названия → коды направлений или части названий программ
ALIASES: list[tuple[str, dict]] = [
    (r"\bюрфак|\bюридич|\bюрист|\bюриспруд|\bюрик|\bюрк[аеуи]\b", {"dir": ["40.03.01"]}),
    (r"\bгму\b|\bгосуправ|\bгосслужб|государственн\w* и муниципальн", {"dir": ["38.03.04"]}),
    (r"\bпиар|\bpr\b|\bрсо\b|\bреклам|связ\w* с общественн", {"dir": ["42.03.01"]}),
    (r"\bайти\b|\bit\b|\bит\b|\bпрограммист|прикладн\w* информатик|\bразработ", {"dir": ["09.03.03", "01.03.02"]}),
    (r"\bискусственн\w* интеллект|\bии\b|\bнейросет|машинн\w* обучен|\bml\b", {"name": ["искусственн"]}),
    (r"\bфинанс(?!\w*\s+прав)|\bбанк(и|ов|ах|ам)?\b", {"name": ["финанс", "банк"]}),
    (r"\bмеждународн\w* отношени|\bмо\b|\bмимо\b|\bмеждународник", {"dir": ["41.03.05"]}),
    (r"\bдипломат", {"name": ["дипломат"]}),
    (r"\bтамож", {"dir": ["38.05.02"]}),
    (r"экономическ\w* безопасн|\bэкономбез|\bэкбез", {"dir": ["38.05.01"]}),
    (r"\bпрокур|\bсудебн|\bсудь|\bследовател", {"dir": ["40.05.04"]}),
    (r"национальн\w* безопасн", {"dir": ["40.05.01"]}),
    (r"\bпсихолог|\bпсихфак|\bкоучинг", {"dir": ["37.03.01", "37.05.02"]}),
    (r"\bэкономфак|\bэкономист|\bэкономик\w*\b(?! бизнеса| предприят| топлив| и государ)", {"dir": ["38.03.01"]}),
    (r"\bменеджмент\b|\bменеджер|\bменеджмента\b", {"dir": ["38.03.02"]}),
    (r"\bжурналист|\bжурфак", {"dir": ["42.03.02"]}),
    (r"\bмедиа", {"dir": ["42.03.05"]}),
    (r"\bполитолог|\bполиттех", {"dir": ["41.03.04"]}),
    (r"\bсоциолог", {"dir": ["39.03.01"]}),
    (r"\bистфак|\bисторическ\w* факульт|\bна историю\b|\bпрограмм\w* истори|\bисторик", {"dir": ["46.03.01"]}),
    (r"\bфилолог|\bперевод(ч|а\b)", {"name": ["филолог"]}),
    (r"\bтуризм|\bтурист", {"dir": ["43.03.02"]}),
    (r"\bгостинич|\bотел|\bресторан", {"dir": ["43.03.03"]}),
    (r"\bресурс россии|\bресурс\b", {"name": ["ресурс россии"]}),
    (r"\bмаркетинг|\bмаркетолог", {"name": ["маркетинг"]}),
    (r"\bлогистик", {"name": ["логистик"]}),
    (r"\bурбанист", {"name": ["урбанист"]}),
    (r"\bмод[аеуы]\b|\bфэшн|\bfashion", {"name": ["индустрии моды"]}),
    (r"\bспорт", {"name": ["спорт"]}),
    (r"\besg\b|\bустойчив\w* развит", {"name": ["esg", "устойчивого развития"]}),
    (r"\bбизнес-информатик|\bбизнес информатик", {"name": ["бизнес-информатика"]}),
    (r"\bмежбиз", {"name": ["международный бизнес"]}),
    (r"\bпми\b|прикладн\w* математик", {"name": ["прикладные цифровые технологии"]}),
    (r"\bвэд\b", {"name": ["внешнеэкономическая"]}),
    (r"банковск\w* дел|\bбанкир", {"name": ["банки и финансовые"]}),
    (r"\bгосаудит|\bаудитор|государственн\w* аудит", {"name": ["финансовый контроль"]}),
    (r"\bна судью|\bсудьей|\bсудьёй", {"name": ["судебная деятельность"]}),
    (r"\bпереводчик", {"name": ["филология и перевод"]}),
    (r"\bинвестиц", {"name": ["инвестиции"]}),
    (r"\bпродюс", {"name": ["продюсирование"]}),
    (r"медиаисследован", {"name": ["медиаисследования"]}),
    (r"\bиновещан", {"name": ["иновещание"]}),
    (r"global governance|\bglobal\b", {"name": ["global governance"]}),
    (r"\bкреативн\w* индустри", {"name": ["креативные индустрии"]}),
    (r"\bпрокуратур", {"dir": ["40.05.04"]}),
    (r"\bпредпринимательств", {"name": ["предпринимательство"]}),
    (r"\bфэшн|\bfashion", {"name": ["индустрии моды"]}),
    (r"информационн\w* прав", {"name": ["информационно-правовой"]}),
    (r"финансов\w* прав", {"name": ["финансово-правовой"]}),
    (r"\bтэк\b|топливно", {"name": ["топливно-энергетического"]}),
    (r"проектн\w* менеджмент", {"name": ["управление проектами"]}),
    (r"спортивн\w* менеджмент", {"name": ["спортивной индустрии"]}),
    (r"правов\w* обеспечени\w* госуправ", {"name": ["правовое обеспечение государственного"]}),
    (r"эффективн\w* госуправ", {"name": ["эффективное государственное"]}),
]


SUBJECT_AFTER_PO = re.compile(r"\bпо (истори|обществ|информатик|математик|русск|литератур|географ|биолог|хими|физик"
                              r"|иностранн|английск|немецк|французск)\w*")
# слова, с которыми сообщение всё ещё «просто название программы»: «расскажи про маркетинг», «хочу на юрфак»
NAME_FILLER = {"расскажи", "расскажите", "про", "хочу", "интересует", "интересна", "поступить", "поступать", "поступление",
               "учиться", "инфо", "информация", "программу", "программа", "программе", "подробнее", "специализация",
               "специализацию", "специализации", "профиль", "профиле", "направление", "направлении", "что", "за", "это"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zа-я0-9]+", text.lower().replace("ё", "е"))


def _stems(text: str) -> set[str]:
    return {w[:6] for w in _words(text) if len(w) >= 4 or (len(w) == 3 and w.isascii() and w.isalpha())}  # и «esg»


def _sig(name: str) -> set[str]:
    return {s for s in _stems(name) if s not in GENERIC}


@dataclass
class Match:
    programs: list = field(default_factory=list)
    code: str = ""          # если найдено направление целиком
    exact: bool = False     # найдена конкретная программа по названию
    note: str = ""          # например: «заочной формы у этих программ нет»


_VOCAB: dict = {}


def _vocab(k: kb.KB) -> set[str]:
    key = id(k)
    if key not in _VOCAB:
        words = set()
        for p in k.programs:
            words.update(w for w in _words(p.name + " " + p.direction) if len(w) >= 5)
        words |= VOCAB_EXTRA
        _VOCAB.clear()
        _VOCAB[key] = words
    return _VOCAB[key]


# разговорные слова из ALIASES, в которых тоже бывают опечатки: «госпуравление», «юриидческий»
VOCAB_EXTRA = set("""госуправление госуправления госуправлению юридический юридическая юридическое юридического
юриспруденция юриспруденцию юриспруденции международка экономический экономическая финансовый финансовая""".split())


COMMON = set("""сколько стоит стоимость платить проходной проходные баллы балл экзамены экзамен вступительные бюджет
бюджетные места мест человек берут какие какой интересует программа программе программу подскажите учебный план
изучают расскажи хочу поступить работать после прошлые годы обучение обучения специализация профиль очно заочно
вечернее цена год есть ли предметы сдавать""".split())


def _stem6(k: kb.KB) -> set[str]:
    return {v[:6] for v in _vocab(k)}


_PLAIN: set = set()


def _plain_words() -> set[str]:
    """Обычные слова, которые опечаткой не считаются: предметы ЕГЭ и все слова базы вопросов (faq.csv и формулировки)."""
    if not _PLAIN:
        _PLAIN.update("""биология биологию биологии химия химию химии физика физику физики география географию географии
история историю истории литература литературу литературы информатика информатику информатики математика математику
математики обществознание обществознанию английский английского немецкий французский китайский испанский""".split())
        base = pathlib.Path(__file__).resolve().parent
        for name in ("faq.csv", "faq_variants.csv"):
            try:
                _PLAIN.update(re.findall(r"[а-яё]{6,}", (base / name).read_text(encoding="utf-8-sig").lower()))
            except OSError:
                pass
    return _PLAIN


def fix_typos(text: str, k: kb.KB) -> str:
    """«стартегическое управление» → «стратегическое управление»: незнакомые слова сверяются со словами названий
    программ и направлений; замена — при сходстве не меньше 80% (у коротких слов — 85%)."""
    vocab = _vocab(k)
    out = []
    for w in re.findall(r"[a-zа-я0-9]+|[^a-zа-я0-9]+", text):
        lw = w.lower()
        if len(lw) >= 6 and lw.isalpha() and lw not in vocab and lw not in COMMON and lw not in _plain_words():
            known = lw[:6] in _stem6(k)   # начало слова знакомо: «психолог» — форма слова, а не опечатка
            best, score = None, 0
            for v in vocab:
                if abs(len(v) - len(lw)) > 2 or v[0] != lw[0]:   # опечатка в первой букве редка: «биология» ≠ «филология»
                    continue
                if known and (len(v) != len(lw) or fuzz.ratio(lw, v) < 90):
                    continue   # перестановка букв сохраняет длину: «урбаниситка» → «урбанистика»
                r = fuzz.ratio(lw, v)
                if r > score:
                    best, score = v, r
            if best and score >= (80 if len(lw) >= 8 else 85):
                w = best
        out.append(w)
    return "".join(out)


def find(text: str, k: kb.KB | None = None) -> Match | None:
    k = k or kb.get()
    if not k.programs:
        return None
    low = fix_typos(text.lower().replace("ё", "е"), k)
    low = SUBJECT_AFTER_PO.sub(" ", low)  # «экзамен по истории» — это предмет ЕГЭ, а не программа «История»
    q = _stems(low)
    # 1) конкретная программа по названию: все значимые слова названия есть в вопросе (для длинных названий — 3/4)
    best, best_n = [], 0
    scored = []
    for p in k.programs:
        sig = _sig(p.name)
        if not sig:
            continue
        hit = len(sig & q)
        if hit:
            scored.append((hit, hit / len(sig), p))
        # короткие названия — все слова; из трёх слов хватит двух («экономика предприятий»); длинные — 60%
        need = len(sig) if len(sig) <= 2 else 2 if len(sig) == 3 else max(3, -(-3 * len(sig) // 5))
        if hit >= need and hit > 0:
            if hit > best_n:
                best, best_n = [p], hit
            elif hit == best_n:
                best.append(p)
    if not best and scored:
        # длинное название, из которого названы два-три слова («корпоративные финансы», «региональная политика»):
        # берём программу, если она однозначно впереди остальных
        ws = _words(low)
        pairs = [f"{a[:6]} {b[:6]}" for a, b in zip(ws, ws[1:])]

        def starts(p):   # название начинается с двух слов из вопроса («публичная политика: …»)
            head = " ".join(w[:6] for w in _words(p.name)[:2])
            return 0.2 if head in pairs else 0.0
        scored = [(h, r + starts(p), p) for h, r, p in scored]
        scored.sort(key=lambda x: (-x[0], -x[1]))
        top = scored[0]
        rest = [x for x in scored[1:] if x[0] == top[0]]
        # совпавшие слова — это целиком название направления («международные отношения») → отвечаем о направлении
        hit_words = _sig(top[2].name) & q
        is_dir = any(_sig(d) and hit_words <= _sig(d) and _sig(d) <= q for _, d, _ in k.directions())
        if top[0] >= 2 and (not rest or top[1] >= rest[0][1] + 0.1) and not is_dir:
            best, best_n = [top[2]], top[0]
    # 2) разговорные названия
    alias_dirs, alias_progs = [], []
    for rx, target in ALIASES:
        if re.search(rx, low):
            alias_dirs += target.get("dir", [])
            for part in target.get("name", []):
                alias_progs += [p for p in k.programs if part in p.name.lower()]
    # 3) код направления
    codes = re.findall(r"\b\d\d\.0[35]\.\d\d\b", low)
    # 4) название направления целиком; слова, узнанные как разговорные названия, не считаются
    #    («экономбез» — это экономическая безопасность, а не «Экономика»)
    q_dir = _stems(" ".join(w for w in _words(low) if not any(re.search(rx, w) for rx, _ in ALIASES)))
    dir_names = [c for c, d, _ in k.directions() if _sig(d) and _sig(d) <= q_dir]

    if len(best) > 1:
        cov = {p.id: len(_sig(p.name) & q) / len(_sig(p.name)) for p in best}
        top = max(cov.values())
        best = [p for p in best if cov[p.id] == top]
        if len(best) > 1 and re.search(r"специализац", low):
            best = [p for p in best if p.level.lower().startswith("спец")] or best
        elif len(best) > 1 and re.search(r"профил", low):
            best = [p for p in best if p.level.lower().startswith("бак")] or best
    if best and (best_n >= 2 or not (alias_dirs or codes or dir_names)):
        ps = best
    elif alias_progs:
        ps = list({x.id: x for x in alias_progs}.values())
    elif best:
        ps = best
    else:
        ps = []
    if ps:
        ps, note = _by_form(ps, low)
        return Match(ps, exact=True, note=note)
    dirs = list(dict.fromkeys(codes + alias_dirs + dir_names))
    dirs = [c for c in dirs if k.in_direction(c)]
    if not dirs:
        return None
    ps, note = _by_form([p for c in dirs for p in k.in_direction(c)], low)
    return Match(ps, code=dirs[0] if len(dirs) == 1 else "", note=note)


def _by_form(ps: list, low: str) -> tuple[list, str]:
    """«заочно», «очно-заочно», «вечерн» в вопросе — оставляем эту форму; если её нет, говорим об этом."""
    if re.search(r"очно-заоч|вечерн", low):
        want = "очно-заочная"
    elif re.search(r"(?<!очно-)заоч|онлайн|дистанц", low):
        want = "заочная"
    else:
        return ps, ""
    f = [p for p in ps if p.form == want]
    if f:
        return f, ""
    forms = ", ".join(sorted({p.form for p in ps}))
    return ps, f"{want[:-2].capitalize()}ой формы у этих программ нет, есть: {forms}."


# ---------- ответы ----------

e = html.escape


def _n(s: str) -> str:
    return re.sub(r"[^a-zа-я0-9]", "", s.lower().replace("ё", "е"))


history = programs.history
admitted = programs.admitted


def _passing_lines(p: kb.Program) -> list[str]:
    return programs.history_lines(p) or ["📈 Данных о проходном балле по этой программе нет: возможно, она новая."]


def _places(p: kb.Program) -> str:
    if p.places_budget == 0:
        b = "бюджетных мест нет"
    elif p.places_budget:
        b = f"бюджет <b>{p.places_budget}</b> ({programs.quotas_text(p)})"
    else:
        b = "бюджет — нет данных"
    paid = f"платно <b>{p.places_paid}</b>" if p.places_paid else "платно — нет данных"
    return f"👥 Места 2026: {b}; {paid}"


def one(p: kb.Program, its: list[str]) -> str:
    head = f"🎓 <b>{e(p.name)}</b>\n{e(p.code)} {e(p.direction)} · {e(p.form)} · {e(p.term)}"
    lines = [head, ""]
    for it in its:
        if it == "cost":
            lines.append(f"💳 Стоимость: <b>{programs.money(p.cost)}</b> в год (2026/27)" if p.cost else "💳 Стоимость не указана")
        elif it == "discount":
            lines.append("💸 Скидки: олимпиадникам до 100%, выпускникам колледжа и лицея Академии 40% или 20%, выпускникам "
                         "Академии 20%, по программе лояльности — за баллы ЕГЭ. Цену со скидкой — кнопка ниже.")
        elif it == "places":
            lines.append(_places(p))
        elif it == "passing":
            lines += _passing_lines(p)
        elif it == "exams":
            ex = programs.exams_text(p)
            lines.append(f"📝 Экзамены: {ex}" if ex else "📝 Перечень испытаний для этой программы в базе не найден")
            if ex and "Математика" in ex:
                lines.append(MATH_NOTE)
        elif it == "disciplines":
            courses = curricula.by_course(p)
            if courses:
                lines.append(f"📚 <b>Дисциплины по учебному плану {curricula.year(p) or ''}</b> "
                             "(без общих для всех программ: история, философия, физкультура и т. п.)")
                for c, rs in courses.items():
                    lines.append(f"<b>{c} курс:</b> " if c else "<b>Без семестра:</b> ")
                    lines[-1] += e("; ".join(r["name"] + (" (по выбору)" if r["part"] == "по выбору" else "")
                                             for r in rs))
                pr = curricula.practices(p)
                if pr:
                    lines.append("🛠 Практики: " + e("; ".join(pr)))
                if p.tracks:
                    lines.append("🎯 Треки: " + e("; ".join(p.tracks)))
            elif p.disciplines:
                lines.append("📚 Ключевые дисциплины: " + e("; ".join(p.disciplines)))
                if p.tracks:
                    lines.append("🎯 Треки: " + e("; ".join(p.tracks)))
            else:
                lines.append("📚 Список дисциплин на странице программы не опубликован — полный состав в учебном плане "
                             "(ссылка в карточке)." + (f"\n🎯 Треки: {e('; '.join(p.tracks))}" if p.tracks else ""))
        elif it == "careers":
            lines.append("💼 Кем работать: " + e("; ".join(p.careers)) if p.careers else "💼 Профессии на странице не указаны")
        elif it == "term":
            lines.append(f"⏳ Срок обучения: {e(p.term)}, форма — {e(p.form)}")
    lines += ["", "<i>Данные кампании 2026 года, проходные — прошлых лет. Всё о программе — в карточке.</i>"]
    return "\n".join(lines)


def many(ps: list, its: list[str], title: str) -> str:
    lines = [f"🎓 <b>{e(title)}</b> — программ: {len(ps)}", ""]
    show = ps[:15]
    for it in its:
        if it == "cost":
            lines.append("💳 <b>Стоимость в год (2026/27)</b>")
            lines += [f"• {e(p.title)} — {programs.money(p.cost)}" for p in sorted(show, key=lambda p: p.cost or 0)]
        elif it == "places":
            lines.append("👥 <b>Места 2026: бюджет / платно</b>")
            lines += [f"• {e(p.title)} — {p.places_budget if p.places_budget is not None else '—'} / "
                      f"{p.places_paid if p.places_paid is not None else '—'}" for p in show]
            lines.append("<i>Бюджет — вместе с квотами (особая и отдельная — не менее 10% каждая).</i>")
        elif it == "passing":
            lines.append(f"📈 <b>Проходной {scores.LAST}: бюджет / платно</b>")
            lines += [f"• {e(p.title)} — {e(programs.budget_pass(p).split(' (')[0] or '—')} / "
                      f"{e(programs.pass_latest(p)[1] or '—')}" for p in show]
            lines.append("<i>300 — на бюджет зачислили только олимпиадников и поступавших по квотам. "
                         "Динамика по годам — в карточке программы.</i>")
        elif it == "exams":
            groups: dict[str, list] = {}
            for p in show:
                groups.setdefault(programs.exams_short(p), []).append(p.title)
            lines.append("📝 <b>Вступительные испытания</b>")
            for ex, names in groups.items():
                lines.append(f"• {e(ex)}: " + e("; ".join(names)))
            lines.append("<i>Минимальные баллы — в карточке программы.</i>")
            if any("Математика" in g for g in groups):
                lines.append(MATH_NOTE)
        elif it == "term":
            lines.append("⏳ <b>Срок и форма</b>")
            lines += [f"• {e(p.title)} — {e(p.term)}" for p in show]
        elif it == "careers":
            lines.append("💼 <b>Кем работать</b>")
            lines += [f"• {e(p.title)} — {e('; '.join(p.careers[:3]) or '—')}" for p in show]
        elif it == "disciplines":
            lines.append("📚 Дисциплины у каждой программы свои — выберите программу ниже или сравните до трёх.")
        elif it == "discount":
            lines.append("💸 Скидки одинаковы для всех программ: «💸 Скидки» в меню; цену конкретной программы со скидкой "
                         "можно рассчитать из её карточки.")
        lines.append("")
    if len(ps) > len(show):
        lines.append(f"…и ещё {len(ps) - len(show)} — в списке направления.")
    lines.append("Выберите программу, чтобы открыть карточку 👇")
    return "\n".join(lines)


def fit(text: str, limit: int = 3900) -> str:
    """Обрезка длинного ответа по границе строки: каждая строка — законченный HTML, теги не рвутся."""
    if len(text) <= limit:
        return text
    out, n = [], 0
    for line in text.split("\n"):
        if n + len(line) + 1 > limit - 60:
            break
        out.append(line)
        n += len(line) + 1
    return "\n".join(out) + "\n…\nОстальное — в карточках программ 👇"


@dataclass
class Answer:
    text: str
    programs: list
    code: str = ""


MOSTLY_NAME = 0  # сколько «лишних» слов допустимо, чтобы считать сообщение просто названием программы


# слова-совпадения с названиями программ, которые в этих оборотах значат не программу: «какой банк для оплаты»
NOT_PROGRAM = re.compile(r"как\w*\s+банк|через\s+банк|в\s+банке|банковск\w*\s+карт|картой|банкомат|"
                         r"окончил\w*\s+колледж|после\s+(колледжа|техникума|спо\b)|выпускни\w*\s+(колледжа|спо\b|техникума)|"
                         r"диплом\w*\s+(колледжа|спо\b)|корпус|где\s+находит|адрес|как\s+добрат"
                         r"|есть\s+ли\s+психолог\b|психолог\w*\s+(в|для)\s+(академи|студент|вуз)|психологическ\w*\s+(помощ|поддерж|служб)", re.I)


def answer(text: str, k: kb.KB | None = None) -> Answer | None:
    """Ответ на вопрос о программе или направлении; None — вопрос не про конкретные программы."""
    if NOT_PROGRAM.search(text):
        return None   # про оплату через банк или поступление после колледжа отвечает база вопросов
    k = k or kb.get()
    text = fix_typos(text.lower().replace("ё", "е"), k)
    m = find(text, k)
    if not m:
        return None
    its = intents(text)
    if not its and re.fullmatch(r"\W*(психолог[аеу]?|спорт\w*|(какие\s+)?секци\w*)(\s+в\s+академии|\s+в\s+ранхигс)?\W*",
                                text.lower()):
        return None  # «психолог», «спорт в академии» без вопроса — про помощь и секции, а не про программы
    if not its:
        rest = [w for w in _words(text) if w not in STOP and len(w) > 2]
        names = set().union(*[_sig(p.name) | _sig(p.direction) for p in m.programs]) if m.programs else set()
        extra = [w for w in rest if w[:6] not in names and w not in NAME_FILLER
                 and not any(re.search(rx, w) for rx, _ in ALIASES)]
        if len(extra) > MOSTLY_NAME:
            return None  # в вопросе есть ещё что-то («как перевестись на юриспруденцию») — пусть отвечает база вопросов
        its = ["about"]
    its = list(dict.fromkeys(its))
    if len(m.programs) == 1:
        p = m.programs[0]
        if its == ["about"]:
            return Answer(programs.card(p), [p])
        text = one(p, [i for i in its if i != "about"] or ["cost", "places", "passing"])
        if m.note:
            text = text.replace("\n\n", f"\n<i>{e(m.note)}</i>\n\n", 1)
        return Answer(fit(text), [p])
    dirs = list(dict.fromkeys(p.direction for p in m.programs))
    title = (f"{m.code} {m.programs[0].direction}" if m.code else
             ", ".join(dirs) if len(dirs) <= 2 else "Подходящие программы")
    if its == ["about"]:
        its = ["cost", "places", "passing"]
    text = many(m.programs, [i for i in its if i != "about"], title)
    if m.note:
        text = text.replace("\n\n", f"\n<i>{e(m.note)}</i>\n\n", 1)
    return Answer(fit(text), m.programs, m.code)


# ---------- институты ----------
INSTITUTES = [  # (регулярное выражение, название как в базе знаний)
    (r"\bигсу\b|институт\w* государственн\w* служб", "Институт государственной службы и управления"),
    (r"\bион\b|институт\w* общественн\w* наук", "Институт общественных наук"),
    (r"\bипнб\b|институт\w* права|институт\w* национальн\w* безопасн", "Институт права и национальной безопасности"),
    (r"\bэмит\b|\bиэмит\b|институт\w* экономики,? математики", "Институт экономики, математики и информационных технологий"),
    (r"\bиу\b|институт\w* управлени(я|е)\b(?! и)", "Институт управления"),
]


def institute_answer(text: str, k: kb.KB | None = None) -> Answer | None:
    """«что такое ИОН», «какие программы в институте права» — институт и его программы бакалавриата."""
    k = k or kb.get()
    low = text.lower().replace("ё", "е")
    name = next((n for rx, n in INSTITUTES if re.search(rx, low)), None)
    if not name:
        return None
    ps = [p for p in k.programs if p.institute == name]
    if not ps:
        return None
    by_dir: dict[str, list] = {}
    for p in ps:
        by_dir.setdefault(f"{p.code} {p.direction}", []).append(p)
    lines = [f"🏛 <b>{e(name)}</b>", f"Программы бакалавриата и специалитета в Москве ({len(ps)}):", ""]
    for d, items in sorted(by_dir.items()):
        lines.append(f"<b>{e(d)}</b>")
        lines += [f"• {e(p.name)} ({e(p.form)})" for p in items]
    lines += ["", "Карточка программы — по кнопке ниже или напишите название программы."]
    return Answer(fit("\n".join(lines)), ps)


# ---------- поиск программ по теме: «есть ли программирование», «где учат дизайну» ----------
TOPIC_ASK = re.compile(r"есть\s+ли|есть\s+у\s+вас|имеется|где\s+(учат|изучают|можно\s+учиться)|хочу\s+(учиться|поступить|стать|работать)|"
                       r"на\s+каких\s+программ|какие\s+программ\w*\s+(учат|преподают|ведут)|(учат|преподают)\s+на\s+|"
                       r"можно\s+(ли\s+)?стать|научат|выучиться\s+на|"
                       r"какие\s+(есть\s+)?(программ|направлени|специальност)\w*\s+(по|на|для|связан)|учат\s+ли|"
                       r"(программ|направлени|специальност)\w*\s+(по|на)\s+", re.I)
TOPICS = [  # тема → признаки программ (по названию, направлению, описанию); пустой — таких программ нет
    ("IT и программирование", r"програм(миров|мист)|разработ|\bit\b|\bай\s?ти\b|айти|айтишн|\bит\b|информатик|кодинг|компьютер",
     r"^(01|09)\.0|^38\.03\.05|анализ\w* данных"),
    ("анализ данных и ИИ", r"анализ\w* данных|data|дата|нейросет|искусствен\w* интеллект|машинн\w* обучен|\bии\b",
     r"данных|интеллект|машинн"),
    ("обучение на английском", r"на английск\w*|на англ|english|англоязычн",
     r"на английском|english|англоязычн|углубленным изучением юридического английского"),
    ("экономика и финансы", r"финанс|банк|инвестиц|экономик|экономист|бухгалт|аудит", r"финанс|банк|инвестиц|экономик|учет|аудит"),
    ("право", r"юрист|юрид|прав[оау]\b|праве\b|юриспруд|адвокат|следовател", r"юрид|право|правов|юриспруд"),
    ("психология", r"психолог", r"психолог"),
    ("журналистика и медиа", r"журналист|медиа|телевиден|блог", r"журнал|медиа|коммуникац|реклам"),
    ("реклама, PR и маркетинг", r"реклам|\bpr\b|пиар|маркетинг|маркетолог|smm|брендинг", r"реклам|связ\w* с общественн|маркетинг|бренд"),
    ("международные отношения", r"международн\w* отношен|дипломат|мировая политик|внешн\w* политик", r"международн|дипломат|внешн"),
    ("государственное управление", r"госуправ|госслужащ|госструктур|госорган|министерств|государствен\w* управлен|госслуж|чиновник|муниципальн", r"государствен|муниципальн|публичн"),
    ("менеджмент и бизнес", r"менеджмент|менеджер|управленц|бизнес|предприниматель|стартап|управлен\w* компани", r"менеджмент|бизнес|предприниматель|управлен"),
    ("социология и политология", r"социолог|политолог|политик", r"социолог|политолог|политик"),
    ("история и гуманитарные науки", r"истори[яюи]\b|историк|филолог|лингвист|перевод|философ", r"истори|филолог|перевод|лингвист"),
    ("туризм и гостиничный бизнес", r"туризм|гостинич|ресторан|отельн|hospitality", r"туризм|гостинич|ресторан"),
    ("спорт", r"спорт", r"спорт"),
    ("мода и креативные индустрии", r"мод[аеы]\b|fashion|креативн", r"мод|креатив"),
    ("безопасность", r"безопасн|силов\w* структур|спецслуж|\bфсб\b|полиц|правоохранит", r"безопасн|правоохранит"),
    ("логистика и таможня", r"логистик|логист\b|логистом|тамож|внешнеэконом", r"логистик|тамож|внешнеэконом"),
    ("урбанистика", r"урбанист|город", r"урбанист|город|территор"),
    ("дизайн", r"дизайн", r"дизайн"),
    ("медицина", r"медицин|врач|лечебн|фармац|стоматолог|медсестр", ""),
    ("инженерные специальности", r"инженер|строител|архитект|машиностро|энергетик|нефт", r"энергетик|нефт|топливн"),
    ("естественные науки", r"\bфизик[аи]?\b|хими[яи]\b|биолог|геолог|эколог", r"эколог|устойчив|esg"),
    ("педагогика", r"педагог|учител|преподава\w* в школ", r"педагог|образован"),
    ("искусство", r"актер|актёр|музык|художник|режисс|театр|кино", r"креатив|медиа"),
    ("ветеринария", r"ветеринар", ""),
]


CAREER_TOPIC = re.compile(r"^\W*(а\s+)?(я\s+)?(хочу|мечтаю|планирую|хотел\w*\s+бы)\s+(стать|работать)\b"
                          r"|(обучени\w*|учиться|программ\w*|преподава\w*|занятия)\s+(полностью\s+)?на\s+английск"
                          r"|^\W*(а\s+)?(учат|обучают|преподают)\s+ли\b", re.I)
SHORT_TOPIC = re.compile(r"^\W*(а\s+)?(есть\s+ли|есть)\s+(у\s+вас\s+|в\s+академии\s+|в\s+ранхигс\s+)?"
                         r"(программ\w*\s+|направлени\w*\s+|специальност\w*\s+|факультет\w*\s+)?(по\s+|на\s+)?\w+\W*$", re.I)


def topic_answer(text: str, k: kb.KB | None = None) -> Answer | None:
    """Программы по теме, если вопрос — «есть ли …» / «где учат …» / «хочу стать …». Без темы — None."""
    low = text.lower().replace("ё", "е")
    if not TOPIC_ASK.search(low):
        return None
    k = k or kb.get()
    for title, ask, prog_rx in TOPICS:
        if not re.search(ask, low):
            continue
        ps = []
        if prog_rx:
            for p in k.programs:
                hay = " ".join([p.code, p.name, p.direction]
                               + ([p.description or ""] if title == "обучение на английском" else [])).lower()
                if re.search(prog_rx, hay):
                    ps.append(p)
        if not ps:
            return Answer(f"🔎 <b>{e(title[:1].upper() + title[1:])}</b>\n\nСреди {len(k.programs)} программ бакалавриата и "
                          "специалитета Академии в Москве таких нет: Академия готовит экономистов, управленцев, юристов, "
                          "специалистов по госуправлению, IT, медиа и социальным наукам.\n\nСписок всех программ — "
                          "«🏛 Программы и места» в меню.", [])
        forms = {}
        for p in ps:
            forms.setdefault(p.form, []).append(p)
        lines = [f"🔎 <b>{e(title[:1].upper() + title[1:])}: программы Академии ({len(ps)})</b>", ""]
        for f in ("очная", "очно-заочная", "заочная"):
            if f in forms:
                lines.append(f"<b>{f.capitalize()} форма</b>")
                lines += [f"• {e(p.name)} — {e(p.code)} {e(p.direction)}" for p in forms[f][:25]]
                lines.append("")
        lines.append("Чтобы узнать экзамены, цену и проходные, нажмите на программу или напишите её название.")
        return Answer(fit("\n".join(lines)), ps)
    return None


# ---------- программы по предмету ЕГЭ: «где поступить без математики», «какие программы с литературой» ----------
SUBJ_WORDS = r"(математик\w*|матем\w*|матеш\w*|истори\w*|обществ\w*|информатик\w*|инф[аеуы]\b|англ\w*|иностранн\w*\s+язык\w*|" \
             r"физик\w*|литератур\w*|литр\w*|биологи\w*|хими\w*|географи\w*)"
SUBJ_LIST = re.compile(rf"(?:\b(без|с|со)\s+{SUBJ_WORDS})|(?:(сда[её]?т?\w*|нужн\w*|нуж[её]н\w*|требу\w*|экзамен\w*\s+по|егэ\s+по)\s+(?:\w+\s+)?{SUBJ_WORDS})", re.I)
LIST_WORDS = re.compile(r"программ|направлен|специальност|куда|где|поступ|факультет|учиться", re.I)


def exam_subject_answer(text: str, k: kb.KB | None = None) -> Answer | None:
    low = text.lower().replace("ё", "е")
    m = SUBJ_LIST.search(low)
    if not m or not LIST_WORDS.search(low) or re.search(r"\d|вместо|замен", low):
        return None
    without = m.group(1) == "без" or bool(re.search(r"\bне\s+(нужн|сда|требу|обязат)", low))
    word = m.group(2) or m.group(4)
    subj = picker.subject_of(word)
    if not subj:
        return None
    k = k or kb.get()
    form = "очно-заочная" if re.search(r"очно-заоч|вечерн", low) else "заочная" if re.search(r"заоч", low) else "очная"
    need, option, free = [], [], []
    for p in k.programs:
        if p.form != form:
            continue
        ex = programs.exams_for(p, "бюджет") or programs.exams_for(p, "договор")
        if not ex:
            continue
        slots = [sl["options"] for sl in ex["slots"]]
        if any(sl == [subj] for sl in slots):
            need.append(p)
        elif any(subj in sl for sl in slots):
            option.append(p)
        else:
            free.append(p)
    short = picker.SHORT.get(subj, subj)
    lines = []
    if without:
        lines.append(f"📝 <b>Программы без экзамена «{e(short)}»</b> ({form} форма): {len(free)}")
        lines += [f"• {e(p.name)} — {e(programs.exams_short(p))}" for p in free[:35]]
        if option:
            lines += ["", f"<b>Ещё {len(option)} — {e(short)} можно заменить другим предметом на выбор:</b>"]
            lines += [f"• {e(p.name)} — {e(programs.exams_short(p))}" for p in option[:20]]
    else:
        lines.append(f"📝 <b>Программы с экзаменом «{e(short)}»</b> ({form} форма)")
        if need:
            lines += ["", f"<b>Обязательный предмет — {len(need)}:</b>"]
            lines += [f"• {e(p.name)} — {e(programs.exams_short(p))}" for p in need[:30]]
        if option:
            lines += ["", f"<b>Один из предметов на выбор — {len(option)}:</b>"]
            lines += [f"• {e(p.name)} — {e(programs.exams_short(p))}" for p in option[:30]]
        if not need and not option:
            lines.append(f"\n{e(short)} нет среди вступительных испытаний программ этой формы.")
    lines += ["", "Проходные баллы и минимумы — в карточке программы. Чтобы подобрать программы по своим баллам, "
                  "напишите их: «русский 85, математика 70, обществознание 78»."]
    return Answer(fit("\n".join(lines)), (free if without else need + option)[:8])


# ---------- крайние значения по всем программам: «самая дешёвая программа», «где нет бюджета», «самый низкий проходной» ----------
SUPER = r"(сам\w*|наи\w*|больше\s+всего|меньше\s+всего|всего|минимальн\w*|максимальн\w*)"
X_CHEAP = re.compile(rf"(сам\w*|наи\w*)\s+(дешев|недорог|доступн\w*\s+по\s+цен)|дешевле\s+всего|минимальн\w*\s+(стоимост|цен)"
                     r"|(низк|маленьк)\w*\s+(стоимост|цен)")
X_EXPENSIVE = re.compile(r"(сам\w*|наи\w*)\s+дорог|дороже\s+всего|максимальн\w*\s+(стоимост|цен)|(высок|больш)\w*\s+(стоимост|цен)")
X_NOBUDGET = re.compile(r"(нет|без)\s+(бюджет|бесплатн)|бюджет\w*\s+(мест\s+)?нет|только\s+(на\s+)?(платн|договор|коммерц)"
                        r"|(исключительно|чисто)\s+платн")
X_LOWPASS = re.compile(r"(низк|маленьк|минимальн|небольш)\w*\s+(проходн|конкурс)|(легче|проще)\s+(всего\s+)?(поступить|пройти)"
                       r"|(поступить|пройти)\s+(легче|проще)|(низк|маленьк|меньш)\w*\s+(\w+\s+)?(конкурс|проходн)")
X_HIGHPASS = re.compile(r"(высок|больш|максимальн)\w*\s+(проходн|конкурс)|(сложн|трудн|тяжел)\w*\s+(всего\s+)?(поступить|пройти)"
                        r"|престижн")
X_MOSTPLACES = re.compile(r"(больше|много)\s+(всего\s+)?бюджетн\w*\s+мест|(больш|максимальн)\w*\s+(\w+\s+)?(количеств\w*|числ\w*)\s+бюджетн")
X_LIST = re.compile(r"программ|направлен|специальност|куда|где|какой|какая|какие|каком|факультет|обучени|учиться|поступить|вуз")


def _form_of(low: str) -> str:
    return "очно-заочная" if re.search(r"очно-заоч|вечерн", low) else "заочная" if re.search(r"(?<!очно-)заоч|онлайн", low) else "очная"


def _num(v: str) -> int | None:
    return int(v) if str(v).isdigit() and 100 <= int(v) < 300 else None


def extremes_answer(text: str, k: kb.KB | None = None) -> Answer | None:
    low = text.lower().replace("ё", "е")
    if not X_LIST.search(low) or re.search(r"общежит|проживан|магистр|аспирант|колледж|\d{3}", low):
        return None
    k = k or kb.get()
    kind = ("cheap" if X_CHEAP.search(low) else "expensive" if X_EXPENSIVE.search(low)
            else "mostplaces" if X_MOSTPLACES.search(low) else "nobudget" if X_NOBUDGET.search(low)
            else "lowpass" if X_LOWPASS.search(low) else "highpass" if X_HIGHPASS.search(low) else None)
    if not kind:
        return None
    # вопрос про конкретную программу («есть ли бюджет на юрфаке») — не наш
    if kind == "nobudget" and find(text, k):
        return None
    form = _form_of(low)
    ps = [p for p in k.programs if p.form == form]
    fm = f"{form} форма"
    if kind in ("cheap", "expensive"):
        rows = sorted((p for p in ps if p.cost), key=lambda p: p.cost, reverse=kind == "expensive")
        head = "Самые недорогие" if kind == "cheap" else "Самые дорогие"
        lines = [f"💳 <b>{head} программы бакалавриата и специалитета</b> ({fm}, стоимость за год 2026/27)", ""]
        lines += [f"• {e(p.name)} — {programs.money(p.cost)}" for p in rows[:10]]
        lines += ["", f"Разброс по {len(rows)} программам этой формы: от {programs.money(min(p.cost for p in rows))} "
                      f"до {programs.money(max(p.cost for p in rows))} в год.",
                  "Цену можно снизить скидками — см. «Скидки» в меню или напишите «какие скидки при поступлении»."]
        return Answer(fit("\n".join(lines)), rows[:8])
    if kind == "nobudget":
        rows = [p for p in ps if p.places_budget == 0]
        lines = [f"💳 <b>Программы без бюджетных мест в 2026 году</b> ({fm}): {len(rows)}", ""]
        lines += [f"• {e(p.name)} — {e(p.code)} {e(p.direction)}" for p in rows[:40]]
        lines += ["", "На них можно поступить только на платное обучение (по договору). У программ, которых здесь нет, "
                      "есть и бюджетные, и платные места — число мест есть в карточке программы."]
        return Answer(fit("\n".join(lines)), rows[:8])
    if kind == "mostplaces":
        rows = sorted((p for p in ps if p.places_budget), key=lambda p: p.places_budget, reverse=True)
        lines = [f"👥 <b>Больше всего бюджетных мест в 2026 году</b> ({fm})", ""]
        lines += [f"• {e(p.name)} — {p.places_budget}" for p in rows[:12]]
        lines += ["", "В число входят места по квотам (особой, отдельной, целевой). Подробнее — в карточке программы."]
        return Answer(fit("\n".join(lines)), rows[:8])
    # проходные баллы на бюджет за последний год
    rows = []
    for p in ps:
        v = _num(programs.pass_latest(p)[0])
        if v:
            rows.append((v, p))
    rows.sort(key=lambda r: r[0], reverse=kind == "highpass")
    y = scores.LAST
    head = "Самые низкие" if kind == "lowpass" else "Самые высокие"
    lines = [f"📈 <b>{head} проходные баллы на бюджет в {y} году</b> ({fm}, сумма баллов экзаменов и достижений)", ""]
    lines += [f"• {e(p.name)} — {v}" for v, p in rows[:12]]
    lines += ["", "Проходной балл меняется каждый год и зависит от того, кто поступает. Чтобы оценить шансы, "
                  "напишите свои баллы, например: «русский 80, математика 70, обществознание 75»."]
    if kind == "lowpass":
        lines.insert(-1, "Низкий проходной часто бывает у программ с небольшим конкурсом, но и бюджетных мест там "
                         "обычно мало. Данных о числе заявлений на место у бота нет.")
    return Answer(fit("\n".join(lines)), [p for _, p in rows[:8]])


# ---------- сравнение двух программ или направлений свободным текстом: «что лучше юриспруденция или ГМУ» ----------
CMP_ASK = re.compile(r"сравн|отлича|отличи|разниц|лучше|выбрать|выбор|\bvs\b|\bпротив\b|\bили\b", re.I)
CMP_FILLER = re.compile(r"\b(что|чем|как|сравни\w*|сравнить|сравнение|отлича\w*|отличи\w*|разниц\w*|между|лучше|выбрать|"
                        r"выбор|мне|программ\w*|направлени\w*|какая|какое|какой|подскажите|помогите|подскажи|в|чём|чем|"
                        r"посоветуйте|стоит|разница)\b", re.I)
CMP_SEP = [r"\s+или\s+", r"\s+vs\.?\s+", r"\s+против\s+", r"\s+от\s+", r"\s*,\s*", r"\s+и\s+", r"\s+с\s+"]


def _side(m: Match) -> str:
    return f"{m.code} {m.programs[0].direction}" if m.code else m.programs[0].name if len(m.programs) == 1 else \
        ", ".join(sorted({p.name for p in m.programs})[:3])


def compare_answer(text: str, k: kb.KB | None = None) -> Answer | None:
    low = text.lower().replace("ё", "е")
    if not CMP_ASK.search(low) or re.search(r"\d{3}|баллов", low):
        return None
    k = k or kb.get()
    body = CMP_FILLER.sub(" ", low)
    for sep in CMP_SEP:
        for mm in re.finditer(sep, body):
            a, b = body[:mm.start()].strip(" ?!.:"), body[mm.end():].strip(" ?!.:")
            if not a or not b:
                continue
            ma, mb = find(a, k), find(b, k)
            if ma and mb and {p.id for p in ma.programs} != {p.id for p in mb.programs}:
                return _compare(ma, mb, low)
    return None


def _compare(ma: Match, mb: Match, low: str) -> Answer:
    form = "очно-заочная" if re.search(r"очно-заоч|вечерн", low) else "заочная" if re.search(r"(?<!очно-)заоч", low) else "очная"
    sides = []
    for m in (ma, mb):
        ps = [p for p in m.programs if p.form == form] or m.programs
        sides.append((m, ps))
    if all(len(ps) == 1 for _, ps in sides):
        ps = [sides[0][1][0], sides[1][1][0]]
        return Answer(fit(programs.compare(ps)), ps)
    L = programs.LETTERS
    lines = ["⚖️ <b>Сравнение</b>", ""]
    for i, (m, ps) in enumerate(sides):
        lines.append(f"<b>{L[i]}</b> — {e(_side(m))}: программ {len(ps)} ({e(ps[0].form)})")

    def rng(vals, fmt=str):
        vals = sorted(v for v in vals if v)
        if not vals:
            return "—"
        return fmt(vals[0]) if vals[0] == vals[-1] else f"{fmt(vals[0])} – {fmt(vals[-1])}"

    def row(icon, title, vals):
        lines.append(f"\n{icon} <b>{title}</b>")
        lines.extend(f"{L[i]}: {v}" for i, v in enumerate(vals))

    row("💳", "Стоимость в год", [rng([p.cost for p in ps], programs.money) for _, ps in sides])
    row("👥", "Бюджетных мест всего / платных", [f"{sum(p.places_budget or 0 for p in ps)} / {sum(p.places_paid or 0 for p in ps)}"
                                               for _, ps in sides])
    row("📈", f"Проходной на бюджет {scores.LAST}", [rng([_num(programs.budget_pass(p)) for p in ps]) for _, ps in sides])
    row("📝", "Экзамены", ["; ".join(sorted({programs.exams_short(p) for p in ps} - {"—"})[:2]) or "—" for _, ps in sides])
    row("🏛", "Институт", ["; ".join(sorted({p.institute for p in ps if p.institute})) or "—" for _, ps in sides])
    lines += ["", "Чтобы сравнить конкретные программы по дисциплинам и карьере, откройте карточки ниже и нажмите "
                  "«⚖️ К сравнению» (до трёх)."]
    progs = sides[0][1][:4] + sides[1][1][:4]
    return Answer(fit("\n".join(lines)), progs)


def strip_intents(text: str) -> str:
    """«проходной на психологию» → «на психологию»: название без слов о цене, баллах, экзаменах — для продолжения
    разговора («а экзамены?»)."""
    low = text.lower().replace("ё", "е")
    for _, rx in INTENTS:
        low = re.sub(rf"(?:{rx})\w*", " ", low)
    return " ".join(low.split())
