"""База вопросов из Битрикс24: сотрудники ведут вопросы и ответы в универсальном списке портала,
бот при сверке забирает их и обновляет faq.csv (с проверкой и резервной копией).

Настройка (один раз, делает администратор портала):
1. «Разработчикам» → «Другое» → «Входящий вебхук», права «Списки» (lists). Адрес вида
   https://<портал>.bitrix24.ru/rest/<id>/<ключ>/ → переменная BITRIX_WEBHOOK.
2. python bitrix.py setup — создаёт список «База ответов бота» с нужными полями и печатает его ID → BITRIX_LIST_ID.
3. python bitrix.py upload — переносит в список текущие вопросы из faq.csv.
Проверить подключение в любой момент: python bitrix.py ping (доступ к порталу, права вебхука, список).
Дальше вопросы правят в Битрикс24, а бот читает список (метод lists.element.get) при каждой сверке и по /sync.
"""
import csv
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request

WEBHOOK = os.getenv("BITRIX_WEBHOOK", "").rstrip("/")
LIST_ID = os.getenv("BITRIX_LIST_ID", "")
IBLOCK_TYPE = os.getenv("BITRIX_IBLOCK_TYPE", "lists")  # lists — списки, bitrix_processes — процессы
COLUMNS = ["id", "аудитория", "тема", "вопрос", "ключевые слова", "ответ", "источник"]
# символьный код поля списка → колонка faq.csv; вопрос хранится в названии элемента (NAME)
FIELDS = {"FAQ_ID": "id", "AUDIENCE": "аудитория", "TOPIC": "тема", "KEYWORDS": "ключевые слова",
          "ANSWER": "ответ", "SOURCE": "источник"}
AUDIENCES = {"абитуриент", "студент", "все"}
NEW_ID_BASE = 100000  # элементам без FAQ_ID присваивается id = 100000 + ID элемента в Битрикс24


def enabled() -> bool:
    return bool(WEBHOOK and LIST_ID)


def call(method: str, params: dict) -> dict:
    """Вызов REST API портала. Ошибку портала превращает в исключение."""
    req = urllib.request.Request(f"{WEBHOOK}/{method}.json", data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    if "error" in data:
        raise RuntimeError(f"Битрикс24: {data['error']} {data.get('error_description', '')}".strip())
    return data


def _base() -> dict:
    return {"IBLOCK_TYPE_ID": IBLOCK_TYPE, "IBLOCK_ID": LIST_ID}


def field_ids(api=call) -> dict[str, str]:
    """Символьный код поля → его ID в списке (PROPERTY_123)."""
    res = api("lists.field.get", _base())["result"]
    return {f["CODE"]: fid for fid, f in res.items() if isinstance(f, dict) and f.get("CODE") in FIELDS}


def elements(api=call) -> list[dict]:
    """Все элементы списка постранично (портал отдаёт по 50)."""
    out, start = [], 0
    while True:
        data = api("lists.element.get", {**_base(), "ELEMENT_ORDER": {"ID": "ASC"}, "start": start})
        out += data.get("result") or []
        if "next" not in data:
            return out
        start = data["next"]


def text(value) -> str:
    """Значение поля: строка, {id значения: строка} или {id: {"TEXT": ..., "TYPE": "html"}}."""
    if isinstance(value, dict):
        value = next(iter(value.values()), "")
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, dict):
        raw = value.get("TEXT", "")
        if str(value.get("TYPE", "")).lower() == "html":
            raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
            raw = re.sub(r"</?b>", "**", re.sub(r"</?strong>", "**", raw, flags=re.I), flags=re.I)
            raw = re.sub(r"<[^>]+>", "", raw)
            raw = html.unescape(raw)  # &nbsp; &mdash; &laquo; из визуального редактора → обычные символы
        value = raw
    return str(value or "").replace("\r\n", "\n").replace("\xa0", " ").strip()


def rows(api=call) -> list[dict]:
    """Элементы списка в виде строк faq.csv. Неполные элементы пропускаются."""
    ids = field_ids(api)
    missing = [c for c in ("ANSWER", "TOPIC") if c not in ids]
    if missing:
        raise ValueError(f"в списке нет полей с кодами {', '.join(missing)}")
    out = []
    for el in elements(api):
        if str(el.get("ACTIVE", "Y")).upper() == "N":
            continue
        r = {col: text(el.get(ids[code])) if code in ids else "" for code, col in FIELDS.items()}
        r["вопрос"] = text(el.get("NAME"))
        r["аудитория"] = r["аудитория"].lower() or "все"
        r["id"] = r["id"] if r["id"].isdigit() else str(NEW_ID_BASE + int(el["ID"]))
        if r["вопрос"] and r["ответ"] and r["тема"] and r["аудитория"] in AUDIENCES:
            out.append(r)
    return out


def write_csv(data: list[dict], path) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(sorted(data, key=lambda r: int(r["id"])))


def diff(old: list[dict], new: list[dict]) -> str:
    """Короткая сводка изменений базы: сколько вопросов добавлено, изменено, удалено."""
    a = {r["id"]: r for r in old}
    b = {r["id"]: r for r in new}
    added = len(b.keys() - a.keys())
    removed = len(a.keys() - b.keys())
    changed = sum(1 for k in a.keys() & b.keys() if any(a[k][c] != b[k][c] for c in COLUMNS))
    return f"добавлено {added}, изменено {changed}, удалено {removed}"


def explain(e: Exception) -> str:
    """Понятное описание ошибки подключения к порталу."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 403:
            return ("портал отклонил запрос (403): с этого компьютера CRM недоступна. "
                    "Подключитесь к сети вуза или VPN; для сервера бота попросите ИТ-службу открыть доступ")
        if e.code in (401, 404):
            return f"адрес вебхука не найден ({e.code}): проверьте, что он скопирован целиком, со слешем в конце"
        return f"портал ответил ошибкой {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"нет соединения с порталом ({e.reason}): проверьте интернет, сеть вуза или VPN"
    msg = str(e)
    if "insufficient_scope" in msg:
        return "у вебхука нет нужных прав: откройте его в Битрикс24, отметьте «Списки» (и «CRM») и сохраните"
    if "invalid_credentials" in msg or "expired_token" in msg or "NO_AUTH_FOUND" in msg:
        return "вебхук удалён или перегенерирован: скопируйте актуальный адрес"
    return msg


def ping(api=call) -> tuple[bool, str]:
    """Проверка связки шаг за шагом: портал отвечает, у вебхука есть права, список на месте."""
    lines = []
    if api is call and (not WEBHOOK.isascii() or "<" in WEBHOOK or not re.search(r"/rest/\d+/\w+$", WEBHOOK)):
        return False, ("✗ Адрес вебхука: в BITRIX_WEBHOOK остался образец или лишние символы. Нужен адрес вида "
                       "https://crm.ranepa.ru/rest/<число>/<ключ>/ с вашими числом и ключом, без profile.json")
    try:
        scopes = api("scope", {})["result"]
    except Exception as e:  # noqa: BLE001 — любую ошибку показываем человеку
        return False, f"✗ Портал: {explain(e)}"
    lines.append("✓ Портал отвечает, вебхук действует")
    ok = "lists" in scopes
    lines.append("✓ Право «Списки» есть" if ok else "✗ Нет права «Списки» — без него бот не прочитает базу вопросов")
    lines.append("✓ Право «CRM» есть" if "crm" in scopes else "• Права «CRM» нет (нужно только для crm_stats.py)")
    if not LIST_ID:
        lines.append("• BITRIX_LIST_ID не задан: создайте список командой python bitrix.py setup")
        return ok, "\n".join(lines)
    try:
        ids = field_ids(api)
        missing = [c for c in FIELDS if c not in ids]
        good = rows(api) if not {"ANSWER", "TOPIC"} & set(missing) else []
    except Exception as e:  # noqa: BLE001
        return False, "\n".join(lines + [f"✗ Список {LIST_ID}: {explain(e)}"])
    if missing:
        lines.append(f"{'✗' if {'ANSWER', 'TOPIC'} & set(missing) else '•'} В списке нет полей с кодами: {', '.join(missing)}")
    lines.append(f"✓ Список {LIST_ID}: пригодных вопросов {len(good)}" if good
                 else f"✗ Список {LIST_ID}: пригодных вопросов нет — запустите python bitrix.py upload")
    return ok and bool(good), "\n".join(lines)


# ---------- разовая настройка портала (запускает администратор) ----------

def setup(api=call) -> str:
    """Создаёт список «База ответов бота» с полями и возвращает его ID."""
    list_id = api("lists.add", {"IBLOCK_TYPE_ID": IBLOCK_TYPE, "IBLOCK_CODE": "faq_bot",
                                "FIELDS": {"NAME": "База ответов бота «Путеводитель абитуриента»",
                                           "DESCRIPTION": "Вопросы и ответы Telegram-бота. Название элемента — вопрос."}})["result"]
    specs = [("Аудитория (абитуриент / студент / все)", "AUDIENCE", 1), ("Тема (раздел меню)", "TOPIC", 1),
             ("Ключевые слова и синонимы", "KEYWORDS", 2), ("Ответ", "ANSWER", 12),
             ("Источник (ссылки через пробел)", "SOURCE", 2), ("Номер в боте (не менять)", "FAQ_ID", 1)]
    for sort, (name, code, rows_) in enumerate(specs, 1):
        api("lists.field.add", {"IBLOCK_TYPE_ID": IBLOCK_TYPE, "IBLOCK_ID": list_id,
                                "FIELDS": {"NAME": name, "TYPE": "S", "CODE": code, "SORT": sort * 10,
                                           "IS_REQUIRED": "Y" if code in ("TOPIC", "ANSWER") else "N",
                                           "ROW_COUNT": rows_, "COL_COUNT": 80}})
    return str(list_id)


def upload(path: str = "faq.csv", api=call) -> int:
    """Переносит вопросы из faq.csv в список (элемент на вопрос)."""
    ids = field_ids(api)
    with open(path, encoding="utf-8-sig", newline="") as f:
        data = list(csv.DictReader(f))
    for r in data:
        fields = {"NAME": r["вопрос"], **{ids[code]: r[col] for code, col in FIELDS.items() if code in ids}}
        api("lists.element.add", {**_base(), "ELEMENT_CODE": f"faq_{r['id']}", "FIELDS": fields})
    return len(data)


if __name__ == "__main__":
    if not WEBHOOK:
        sys.exit("Задайте BITRIX_WEBHOOK (адрес входящего вебхука портала).")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "ping":
            good, report = ping()
            print(report)
            sys.exit(0 if good else 1)
        elif cmd == "setup":
            print(f"Список создан. Задайте BITRIX_LIST_ID={setup()} и запустите: python bitrix.py upload")
        elif cmd == "upload" and LIST_ID:
            print(f"Перенесено вопросов: {upload()}")
        elif cmd == "check" and LIST_ID:
            print(f"В списке пригодных вопросов: {len(rows())}")
        else:
            sys.exit("Использование: python bitrix.py ping | setup | upload | check (для upload и check нужен BITRIX_LIST_ID)")
    except (urllib.error.URLError, RuntimeError, ValueError) as e:
        sys.exit(f"Ошибка: {explain(e)}")
