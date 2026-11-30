"""Периодическая сверка с официальным сайтом РАНХиГС.

1. Данные, которые можно разобрать автоматически, обновляются сами (с проверкой и резервной копией):
   • проходные баллы — страница https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/ → data/passing_scores.csv;
   • перечень вступительных испытаний — PDF «Перечень ВИ» → data/exams.json.
2. Документы, которые нельзя безопасно разобрать автоматически (минимальные баллы, правила приёма), и страницы-источники
   ответов в faq.csv проверяются на изменения: бот сообщает сотрудникам, какие ответы нужно перепроверить.
Ответы в faq.csv автоматически не переписываются: их проверяет человек.
3. Если подключён Битрикс24 (BITRIX_WEBHOOK и BITRIX_LIST_ID), база вопросов берётся из списка портала, который ведут
   сотрудники: faq.csv заменяется его содержимым (с проверкой и резервной копией), см. bitrix.py.
4. Анонсы дней открытых дверей обновляются с сайта при каждой сверке (open_days.py).
5. Новая кампания: бот проверяет, не опубликованы ли документы следующего года, и что сроки в data/campaign.json
   совпадают с ответом «📅 Сроки приёма» (campaign.py).
"""
import asyncio
import csv
import hashlib
import json
import logging
import pathlib
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request

from bs4 import BeautifulSoup

import bitrix
import build_exams
import campaign
import build_scores
import faq
import kb
import lists
import open_days
import picker
import scores

log = logging.getLogger("sync")
DATA = scores.DATA
STATE_FILE = DATA / "sync_state.json"
BASE = "https://www.ranepa.ru"
SCORES_URL = f"{BASE}/bakalavriat/prokhodnoy-ball/"
EXAMS_URL = f"{BASE}/upload/doc/pk/2026/Perechen_VI-2026.pdf"
# документы, которые только отслеживаются (изменение → уведомление)
WATCH_URLS = {
    "Минимальные баллы": f"{BASE}/upload/doc/pk/2026/min_ball_2026.pdf",
    "Правила приёма": f"{BASE}/upload/doc/pk/2026/Pravila_priema_bac_spec_2026.pdf",
    "Индивидуальные достижения": f"{BASE}/upload/doc/pk/2026/id_bac_spec_2026.pdf",
    "Результаты приёма 2025": f"{BASE}/upload/doc/pk/Result_priem_2025.pdf",
}
MONTHS = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"


def fetch(url: str, timeout: int = 60, attempts: int = 4) -> bytes:
    """Скачивает страницу; при обрыве соединения повторяет попытку (сайт ограничивает частоту запросов)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (faq-bot sync)"})
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404) or i == attempts - 1:  # файла нет — повторять бессмысленно
                raise
            time.sleep(2 * (i + 1))
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(2 * (i + 1))


def _load_state() -> dict:
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _backup(path: pathlib.Path) -> None:
    if path.exists():
        d = DATA / "backup"
        d.mkdir(exist_ok=True)
        shutil.copy(path, d / f"{path.stem}.{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")


def _hash(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


# ---------- 1. автоматически обновляемые данные ----------

def update_scores(html: bytes) -> str | None:
    rows, years = build_scores.parse(build_scores.page_tables(html.decode("utf-8", "ignore")))
    old = scores.load()
    if not rows or not years:
        raise ValueError("на странице не найдены таблицы проходных баллов")
    years = merge_old_years(rows, years)
    if not (0.7 * len(old) <= len(rows) <= 1.5 * len(old)):
        raise ValueError(f"число программ изменилось слишком сильно: было {len(old)}, стало {len(rows)}")
    tmp = pathlib.Path(tempfile.mkdtemp()) / "new.csv"
    build_scores.write_csv(rows, years, tmp)
    cur = DATA / "passing_scores.csv"
    if cur.exists() and cur.read_bytes() == tmp.read_bytes():
        scores.load()
        return None
    new_years = [y for y in years if y not in scores.YEARS]  # до reload: после него scores.YEARS уже новые
    _backup(cur)
    shutil.copy(tmp, cur)
    picker.reload()
    return "обновлены проходные баллы" + (f" (добавлен год {new_years[-1]})" if new_years else "")


def merge_old_years(rows: list[dict], years: list[int]) -> list[int]:
    """На сайте показывают только три последних года: годы, которых на странице уже нет, берём из прежней таблицы."""
    cur = DATA / "passing_scores.csv"
    if not cur.exists():
        return years
    with open(cur, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        old_years = sorted(int(c[7:]) for c in rd.fieldnames if c.startswith("бюджет_") and c[7:].isdigit())
        old = list(rd)
    extra = [y for y in old_years if y not in years and y < min(years)]
    if not extra:
        return years
    key = lambda r: (r["направление"].strip().lower(), r["программа"].strip().lower(), r["форма"])
    by = {key(r): r for r in old}
    for r in rows:
        o = by.get(key(r))
        if not o:
            continue
        for y in extra:
            for col in (f"бюджет_{y}", f"бюджет_{y}_квота", f"договор_{y}"):
                if (o.get(col) or "").strip():
                    r[col] = int(o[col]) if o[col].strip().isdigit() else o[col]
    return sorted(extra + years)


def update_exams(pdf: bytes) -> str | None:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(pdf)
    data = build_exams.normalize(build_exams.parse(f.name))
    cur = DATA / "exams.json"
    old = json.load(open(cur, encoding="utf-8"))
    if not (0.7 * len(old) <= len(data) <= 1.5 * len(old)):
        raise ValueError(f"перечень испытаний изменился слишком сильно: было {len(old)}, стало {len(data)}")
    if any(len(x["slots"]) != 3 for x in data):
        raise ValueError("у части программ не три вступительных испытания: разбор документа вызывает сомнения")
    for x in data:  # как в data/exams.json: убираем разрывы в названиях
        x["program"] = re.sub(r"\s+", " ", re.sub(r"-\s+", "-", x["program"]))
    if data == old:
        return None
    _backup(cur)
    json.dump(data, open(cur, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    picker.reload()
    return "обновлён перечень вступительных испытаний"


# ---------- 2. проверка страниц-источников ответов ----------

def page_text(html: bytes) -> str:
    if html[:4] == b"%PDF":
        import io

        import pdfplumber
        with pdfplumber.open(io.BytesIO(html)) as pdf:
            return re.sub(r"\s+", " ", " ".join(p.extract_text() or "" for p in pdf.pages)).lower()
    soup = BeautifulSoup(html.decode("utf-8", "ignore"), "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).lower().replace("\xa0", " ")


def facts(answer: str) -> list[str]:
    """Проверяемые числа и даты из ответа (то, что чаще всего устаревает)."""
    text = answer.lower().replace("\xa0", " ")
    out = re.findall(rf"\b\d{{1,2}}\s+(?:{MONTHS})", text)
    out += [m.replace(" ", "") for m in re.findall(r"\b\d[\d ]{2,}\d(?=\s*₽)|\b\d{3,}(?=\s*₽)", text)]
    out += re.findall(r"\b\d+(?:,\d+)?\s*%", text)
    return list(dict.fromkeys(f.strip() for f in out))


# признаки того, что вместо страницы сайт отдал проверку «не робот» или заглушку
BLOCK_MARKERS = ("captcha", "капч", "не робот", "checking your browser", "проверка браузера", "access denied",
                 "доступ ограничен", "too many requests", "слишком много запросов", "ddos")
MIN_PAGE_TEXT = 600   # у настоящих страниц ranepa.ru одно меню длиннее


class Blocked(Exception):
    """Страница не открылась: сайт показал проверку или почти пустую страницу. Это не повод перепроверять ответы."""


def looks_blocked(body: bytes) -> bool:
    if body[:4] == b"%PDF":
        return False
    t = page_text(body)
    return len(t) < MIN_PAGE_TEXT or any(m in t[:4000] for m in BLOCK_MARKERS)


def check_source(urls: list[str], items: list, pages: list[bytes]) -> list[str]:
    """Факт считается подтверждённым, если он найден хотя бы на одной из страниц-источников."""
    text = " ".join(page_text(p) for p in pages)
    nospace = text.replace(" ", "")
    problems = []
    for it in items:
        for f in facts(it.answer):
            # «1 августа» не должно засчитываться по «21 августа»: перед числом не может стоять другая цифра
            ok = (re.search(rf"(?<!\d){re.escape(f)}", text) is not None
                  or re.search(rf"(?<!\d){re.escape(f.replace(' ', ''))}", nospace) is not None)
            if not ok:
                problems.append(f"№{it.id} «{f}»")
    return problems


# ---------- 6. конкурсные списки по прямым ссылкам ----------

LISTS_UPDATED: dict = {}  # bot.apply_sync смотрит сюда, чтобы разослать уведомления подписчикам


def update_lists(fetcher=fetch) -> str | None:
    """Скачивает выгрузки списков по ссылкам с листа «Конкурсные списки» базы знаний.

    Файл заменяется, только если в нём нашлась таблица с кодами поступающих; страница с капчей или ошибкой
    оставляет прежний список и попадает в отчёт.
    """
    srcs = [x for x in kb.get().list_sources if x.source.startswith("http")]
    if not srcs:
        return None
    bad = []
    for x in srcs:
        try:
            data = fetcher(x.source)
            g = lists.parse(lists._safe(x.source), data)
            if g.error:
                raise ValueError(g.error)
            lists.save_file(x.source, data)
        except Exception as ex:  # одна недоступная ссылка не мешает остальным
            bad.append(f"{x.source}: {ex}")
    lists.reload()
    LISTS_UPDATED["changed"] = True
    if bad:
        raise ValueError("не обновлены списки: " + "; ".join(bad)[:1500])
    return None  # обновление списков — не повод писать сотрудникам


def archive_lists() -> int:
    """Убирает загруженные списки в data/backup/lists-<дата> (команда /lists_clear)."""
    src = lists.DIR
    if not src.exists():
        return 0
    files = [f for f in src.iterdir() if f.is_file()]
    if files:
        dst = DATA / "backup" / f"lists-{time.strftime('%Y%m%d-%H%M%S')}"
        dst.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.move(str(f), dst / f.name)
    return len(files)


# ---------- запуск сверки ----------

# ---------- 3. база вопросов из Битрикс24 ----------

FAQ_CSV = pathlib.Path(faq.__file__).resolve().parent / "faq.csv"


def update_faq_from_bitrix(api=bitrix.call) -> str | None:
    new = bitrix.rows(api)
    with open(FAQ_CSV, encoding="utf-8-sig", newline="") as f:
        old = list(csv.DictReader(f))
    if len(new) < max(10, 0.5 * len(old)):
        raise ValueError(f"в списке Битрикс24 слишком мало вопросов: {len(new)} при {len(old)} в базе бота")
    tmp = pathlib.Path(tempfile.mkdtemp()) / "faq.csv"
    bitrix.write_csv(new, tmp)
    if FAQ_CSV.read_bytes() == tmp.read_bytes():
        return None
    faq.load(str(tmp))  # файл должен читаться ботом, иначе прежняя база остаётся
    _backup(FAQ_CSV)
    shutil.copy(tmp, FAQ_CSV)
    return f"база вопросов обновлена из Битрикс24: {bitrix.diff(old, new)}"


def run_sync_blocking(fetcher=fetch, bitrix_api=bitrix.call) -> tuple[str, bool]:
    """Возвращает (отчёт, были_ли_изменения_или_проблемы)."""
    state = _load_state()
    now = time.strftime("%Y-%m-%d %H:%M")
    lines, attention = [], False

    blocked: list[str] = []            # источники ответов, которые не открылись
    facts_missing: dict[int, list] = {}  # номер ответа → числа и даты, не найденные на открывшейся странице

    def step(name, fn):
        nonlocal attention
        try:
            res = fn()
            if res:
                lines.append(f"🔄 {res}")
                attention = True
            state.setdefault("статус", {})[name] = f"ок, {now}"
        except Blocked as ex:
            blocked.append(name)
            state.setdefault("статус", {})[name] = f"не открылась, {now}: {ex}"
        except Exception as ex:  # данные не заменяются, старая версия остаётся рабочей
            log.exception("sync %s", name)
            lines.append(f"⚠️ {name}: не удалось обновить ({ex}). Остались прежние данные.")
            state.setdefault("статус", {})[name] = f"ошибка, {now}: {ex}"
            attention = True

    step("проходные баллы", lambda: update_scores(fetcher(SCORES_URL)))
    exams_pdf = None

    def exams():
        nonlocal exams_pdf
        exams_pdf = fetcher(EXAMS_URL)
        return update_exams(exams_pdf)

    step("перечень испытаний", exams)

    hashes = state.setdefault("хэши", {})
    for name, url in WATCH_URLS.items():
        def watch(name=name, url=url):
            h = _hash(fetcher(url))
            old = hashes.get(url)
            hashes[url] = h
            if old and old != h:
                return f"изменился документ «{name}»: перепроверьте связанные ответы ({url})"
        step(f"документ «{name}»", watch)

    def next_campaign():
        """Документы следующего года по образцу текущих: сообщаем один раз, когда файл появился."""
        seen = state.setdefault("документы нового года", [])
        found = []
        for url in campaign.next_year_urls([EXAMS_URL, *WATCH_URLS.values()]):
            if url in seen:
                continue
            try:
                body = fetcher(url)
            except urllib.error.HTTPError:
                continue
            if body[:4] == b"%PDF":
                seen.append(url)
                found.append(url)
        if found:
            return (f"на сайте опубликованы документы кампании {campaign.year() + 1} года: {' '.join(found)}. "
                    "Обновите ссылки в sync.py, сроки в data/campaign.json и ответ «📅 Сроки приёма»")

    step(f"документы кампании {campaign.year() + 1}", next_campaign)

    def open_days_step():
        open_days.update(fetcher(open_days.LIST_URL), fetcher(open_days.MAIN_URL))  # новые анонсы — не повод писать сотрудникам

    step("дни открытых дверей", open_days_step)

    if bitrix.enabled():
        step("база вопросов из Битрикс24", lambda: update_faq_from_bitrix(bitrix_api))

    if any(x.source.startswith("http") for x in kb.get().list_sources):
        step("конкурсные списки", lambda: update_lists(fetcher))

    items = faq.load(str(FAQ_CSV))

    def dates_match():
        missing = campaign.missing_in_faq(items)
        if missing:
            return (f"сроки в data/campaign.json и в ответе «{campaign.DATES_ITEM}» расходятся: в ответе нет "
                    f"{', '.join(missing)}. Обновите оба места одинаково")

    step("сроки приёма", dates_match)
    if campaign.is_past():  # не повод писать каждый день, но видно в /sources
        state["статус"]["сроки приёма"] = (f"кампания {campaign.year()} завершилась, бот помечает её даты как "
                                          "прошлогодние; внесите сроки новой кампании, когда Академия их опубликует")
    by_url: dict[tuple, list] = {}
    for it in items:
        urls = tuple(u for u in it.source.split() if u.startswith("http"))
        if urls:
            by_url.setdefault(urls, []).append(it)
    recheck: set[int] = set()  # номера ответов для перепроверки — их видит шпаргалка операторов
    for urls, group in by_url.items():
        def pages(urls=urls, group=group):
            bodies = [fetcher(u) for u in urls]
            if any(looks_blocked(b) for b in bodies):
                raise Blocked("сайт показал проверку «не робот» или пустую страницу")
            problems = check_source(list(urls), group, bodies)
            for p in problems:
                m = re.match(r"№(\d+) «(.*)»", p)
                recheck.add(int(m[1]))
                facts_missing.setdefault(int(m[1]), []).append(m[2])
            state.setdefault("факты", {})[" ".join(urls)] = problems
        step(f"источник {urls[0]}", pages)

    if facts_missing:
        parts = [f"№{n} ({', '.join(f[:3])}{'…' if len(f) > 3 else ''})" for n, f in sorted(facts_missing.items())]
        lines.append("🔄 На страницах-источниках не найдены числа и даты из ответов — проверьте эти ответы: "
                     + "; ".join(parts) + ". Подробно по страницам — /sources.")
    if blocked:
        lines.append(f"⚠️ Не открылись страниц-источников: {len(blocked)} (сайт ограничивает автоматические запросы). "
                     "Сверка по ним пропущена, ответы не изменены.")

    # одно и то же не присылаем каждый день: сообщаем о новом, а о том, что не исправлено, — раз в неделю
    # изменения данных («обновлены проходные баллы», новый документ) сообщаются всегда; повторяющиеся проблемы
    # (не открылась страница, не найден факт) — только когда появилось новое, а нерешённые — раз в неделю
    changes = [x for x in lines if x.startswith("🔄") and not x.startswith("🔄 На страницах-источниках")]
    keys = sorted({x for x in lines if x.startswith("⚠️") and not x.startswith("⚠️ Не открылись страниц")}
                  | {f"факт №{n} {f}" for n, fs in facts_missing.items() for f in fs}
                  | ({"не открылись источники"} if blocked else set()))
    prev = state.get("отчёт", {})
    new = set(keys) - set(prev.get("ключи", []))
    stale = keys and time.time() - prev.get("время", 0) > 7 * 86400
    attention = bool(changes) or bool(new) or bool(stale)
    if attention:
        state["отчёт"] = {"ключи": keys, "время": time.time()}
    else:
        state.setdefault("отчёт", {})["ключи"] = keys

    state["перепроверить"] = sorted(recheck)
    state["последняя проверка"] = now
    _save_state(state)
    head = f"Сверка с сайтом РАНХиГС, {now}"
    if not lines:
        return f"{head}: изменений нет, ответы и данные актуальны.", False
    if not attention:
        head += " (нового с прошлого отчёта нет)"
    return head + "\n\n" + "\n".join(lines), attention


async def run_sync(fetcher=fetch) -> tuple[str, bool]:
    return await asyncio.to_thread(run_sync_blocking, fetcher)


def status_text() -> str:
    st = _load_state()
    lines = [f"Последняя проверка: {st.get('последняя проверка', 'ещё не проводилась')}"]
    miss = [(k, v) for k, v in st.get("факты", {}).items() if v]
    if miss:
        lines += ["Не найдены на страницах-источниках:"] + [f"• {k}: {', '.join(v)}" for k, v in miss] + [""]
    for k, v in st.get("статус", {}).items():
        lines.append(f"• {k}: {v}")
    return "\n".join(lines)[:3900]
