"""Обезличенная статистика обращений из CRM Битрикс24 (лиды) для экономического расчёта.

Запрашиваются только служебные поля лида: номер, дата создания, источник (канал) и статус. ФИО, телефоны и почта
не запрашиваются и не сохраняются; на выходе — только сводные числа по месяцам, каналам и статусам.

Запуск на компьютере, с которого открывается портал (сеть вуза или VPN):
    export BITRIX_WEBHOOK="https://crm.ranepa.ru/rest/<id>/<ключ>/"      # вебхук с правами «CRM»
    python crm_stats.py --from 2025-10-01 --to 2026-10-01               # отчёт crm_stats.md и crm_stats.json
    python crm_stats.py --from 2025-10-01 --to 2026-10-01 --write       # и записать обращения в inputs.json
Без вебхука — из файла, выгруженного вручную в браузере (CRM → Лиды → ⚙ → «Экспорт в CSV» или «в Excel»):
    python crm_stats.py --file leads.csv [--write]                      # период — по датам в файле
Из файла читаются только колонки даты создания, источника и статуса; остальные (ФИО, телефоны) пропускаются.
Лиды — нижняя оценка обращений: вопросы, которые не регистрировались в CRM, в них не попадают.
"""
import argparse
import collections
import csv
import html.parser
import io
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
WEBHOOK = os.getenv("BITRIX_WEBHOOK", "").rstrip("/")
# канал inputs.json → слова в названии источника лида (в нижнем регистре)
CHANNELS = {
    "Телефон": ["звон", "телеф", "call"],
    "Электронная почта": ["почт", "mail"],
    "Личный приём": ["лично", "визит", "приём", "прием", "офис"],
    "Соцсети и мессенджеры": ["telegram", "телеграм", "вконтакт", "vk", "whatsapp", "соц", "чат", "мессендж",
                              "открытая линия", "max"],
}
OTHER = "Прочее (сайт, формы и др.)"


def call(method: str, params: dict) -> dict:
    req = urllib.request.Request(f"{WEBHOOK}/{method}.json", data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read())
    if "error" in data:
        raise RuntimeError(f"Битрикс24: {data['error']} {data.get('error_description', '')}".strip())
    return data


def leads(date_from: str, date_to: str, api=call) -> list[dict]:
    """Лиды, созданные в [date_from, date_to), только служебные поля."""
    out, start = [], 0
    params = {"filter": {">=DATE_CREATE": date_from, "<DATE_CREATE": date_to},
              "select": ["ID", "DATE_CREATE", "SOURCE_ID", "STATUS_ID"], "order": {"ID": "ASC"}}
    while True:
        data = api("crm.lead.list", {**params, "start": start})
        out += [{k: x.get(k) for k in params["select"]} for x in data.get("result") or []]
        if "next" not in data:
            return out
        start = data["next"]


def names(entity: str, api=call) -> dict[str, str]:
    """Справочник CRM: код → название (SOURCE — источники, STATUS — стадии лида)."""
    res = api("crm.status.list", {"filter": {"ENTITY_ID": entity}}).get("result") or []
    return {x["STATUS_ID"]: x["NAME"] for x in res}


# колонки выгрузки Битрикс24 (в нижнем регистре); первая найденная используется
FILE_COLUMNS = {"DATE_CREATE": ["дата создания", "создан", "date create"],
                "SOURCE_ID": ["источник", "source"],
                "STATUS_ID": ["стадия", "статус", "status"]}


class _Table(html.parser.HTMLParser):
    """Выгрузка «в Excel» из Битрикс24 — это HTML-таблица с расширением .xls."""
    def __init__(self):
        super().__init__()
        self.rows, self.cell = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.rows:
            self.rows[-1].append(self.cell.strip())
            self.cell = None


def _table(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if "<table" in text.lower():
        t = _Table()
        t.feed(text)
        return [r for r in t.rows if r]
    if path.suffix.lower() == ".xlsx":
        sys.exit("Файл .xlsx: откройте его в Excel и сохраните как CSV (или выгрузите из CRM «в CSV»).")
    delim = ";" if text.split("\n", 1)[0].count(";") >= text.split("\n", 1)[0].count(",") else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def _iso(value: str) -> str:
    """«05.03.2026 10:00:00» или «2026-03-05 …» → «2026-03-05»."""
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", value.strip())
    if m:
        return f"{m[3]}-{m[2]}-{m[1]}"
    m = re.match(r"\d{4}-\d{2}-\d{2}", value.strip())
    return m[0] if m else ""


def leads_from_file(path: Path) -> list[dict]:
    """Лиды из ручной выгрузки: только дата, источник и статус (в файле это уже названия, а не коды)."""
    rows = _table(path)
    head = [h.strip().lower() for h in rows[0]]
    idx = {}
    for key, names_ in FILE_COLUMNS.items():
        idx[key] = next((i for n in names_ for i, h in enumerate(head) if h == n), None)
        if idx[key] is None:
            idx[key] = next((i for n in names_ for i, h in enumerate(head) if h.startswith(n)), None)
    if idx["DATE_CREATE"] is None:
        sys.exit(f"В файле нет колонки «Дата создания». Колонки файла: {', '.join(rows[0])}")
    out = []
    for i, r in enumerate(rows[1:], 1):
        get = lambda k: r[idx[k]].strip() if idx[k] is not None and idx[k] < len(r) else ""
        date = _iso(get("DATE_CREATE"))
        if date:
            out.append({"ID": str(i), "DATE_CREATE": date, "SOURCE_ID": get("SOURCE_ID"), "STATUS_ID": get("STATUS_ID")})
    return out


def channel(source_name: str) -> str:
    low = source_name.lower()
    return next((ch for ch, words in CHANNELS.items() if any(w in low for w in words)), OTHER)


def summarize(rows: list[dict], sources: dict, statuses: dict, date_from: str, date_to: str) -> dict:
    days = (dt.date.fromisoformat(date_to) - dt.date.fromisoformat(date_from)).days
    by_source = collections.Counter(sources.get(r["SOURCE_ID"] or "", r["SOURCE_ID"] or "не указан") for r in rows)
    by_channel = collections.Counter()
    for name, n in by_source.items():
        by_channel[channel(name)] += n
    return {
        "period": {"from": date_from, "to": date_to, "days": days},
        "total": len(rows),
        "per_year": round(len(rows) * 365 / days) if days > 0 else None,
        "by_month": dict(sorted(collections.Counter((r["DATE_CREATE"] or "")[:7] for r in rows).items())),
        "by_source": dict(by_source.most_common()),
        "by_channel": dict(by_channel.most_common()),
        "by_status": dict(collections.Counter(statuses.get(r["STATUS_ID"] or "", r["STATUS_ID"] or "не указан")
                                              for r in rows).most_common()),
    }


def report(s: dict) -> str:
    p = s["period"]
    def table(title, data):
        return [f"## {title}", "", "| | Обращений |", "|---|---|"] + [f"| {k} | {v} |" for k, v in data.items()] + [""]
    lines = [f"# Обращения в CRM (лиды) с {p['from']} по {p['to']}", "",
             f"Всего: **{s['total']}** за {p['days']} дн., в пересчёте на год — **{s['per_year']}**.", "",
             "Источник: CRM Битрикс24 РАНХиГС, лиды; только служебные поля, без персональных данных. "
             "Это нижняя оценка: обращения, не зарегистрированные в CRM, не учтены.", ""]
    lines += table("По месяцам", s["by_month"]) + table("По каналам (для inputs.json)", s["by_channel"])
    lines += table("По источникам CRM", s["by_source"]) + table("По статусам", s["by_status"])
    return "\n".join(lines)


def write_inputs(s: dict, path: Path = HERE / "inputs.json") -> list[str]:
    """Обращения за год по каналам → inputs.json. Возвращает каналы, оставшиеся без данных."""
    data = json.load(open(path, encoding="utf-8"))
    scale = 365 / s["period"]["days"]
    empty = []
    for ch in data["inquiries"]["channels"]:
        n = s["by_channel"].get(ch["name"], 0)
        ch["per_year"] = round(n * scale)
        if not n:
            empty.append(ch["name"])
    other = s["by_channel"].get(OTHER, 0)
    data["inquiries"]["source"] = (f"CRM Битрикс24 РАНХиГС, лиды с {s['period']['from']} по {s['period']['to']} "
                                   f"({s['total']} шт., пересчёт на год), crm_stats.py"
                                   + (f"; ещё {other} лидов из прочих источников не распределены по каналам" if other else ""))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return empty


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="date_from", help="начало периода, ГГГГ-ММ-ДД")
    ap.add_argument("--to", dest="date_to", help="конец периода (не включая), ГГГГ-ММ-ДД")
    ap.add_argument("--file", type=Path, help="ручная выгрузка лидов из CRM (CSV или «Excel» из Битрикс24)")
    ap.add_argument("--write", action="store_true", help="записать обращения по каналам в inputs.json")
    a = ap.parse_args()
    if a.file:
        rows = leads_from_file(a.file)
        if not rows:
            sys.exit("В файле не найдено ни одного лида с датой создания.")
        a.date_from = a.date_from or min(r["DATE_CREATE"] for r in rows)
        a.date_to = a.date_to or (dt.date.fromisoformat(max(r["DATE_CREATE"] for r in rows)) + dt.timedelta(days=1)).isoformat()
        rows = [r for r in rows if a.date_from <= r["DATE_CREATE"] < a.date_to]
        sources = statuses = {}
    else:
        if not WEBHOOK:
            sys.exit("Задайте BITRIX_WEBHOOK (адрес вебхука с правами CRM) или укажите выгрузку: --file leads.csv")
        if not (a.date_from and a.date_to):
            sys.exit("Укажите период: --from ГГГГ-ММ-ДД --to ГГГГ-ММ-ДД")
        rows = leads(a.date_from, a.date_to)
        sources, statuses = names("SOURCE"), names("STATUS")
    s = summarize(rows, sources, statuses, a.date_from, a.date_to)
    json.dump(s, open(HERE / "crm_stats.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    (HERE / "crm_stats.md").write_text(report(s), encoding="utf-8")
    print(report(s))
    if a.write:
        empty = write_inputs(s)
        print("\nОбращения записаны в inputs.json." +
              (f" Без данных в CRM: {', '.join(empty)} — уточните у вуза." if empty else "") +
              " Время обработки (minutes_each) и оклад по-прежнему нужно получить от вуза.")


if __name__ == "__main__":
    main()
