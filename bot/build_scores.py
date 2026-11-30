"""Разбор официальной страницы «Проходной балл» РАНХиГС в таблицу data/passing_scores.csv.

Источник: https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/ (две таблицы: бюджет и договор).
"""
import csv
import re

from bs4 import BeautifulSoup

INST = r"(ИУ|ИГСУ|ИОН|ИЭМИТ|ИПНБ|Дирекция[^)]*)"


def page_tables(html: str) -> list[list[list[str]]]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for t in soup.find_all("table"):
        out.append([[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")])
    return out


def split_prog(p: str):
    p = p.replace("(УИ)", "(ИУ)")  # опечатка на сайте в названии института
    m = re.search(r",?\s*(очная|очно-заочная|заочная)[,\s]+(бюджет|договор)\s*$", p)
    if not m:
        raise ValueError(f"не распознана строка программы: {p!r}")
    form, basis = m.group(1), m.group(2)
    name = p[:m.start()].strip().rstrip(",")
    inst = ""
    mi = re.search(r"\(" + INST + r"\)\s*$", name)
    if mi:
        inst, name = mi.group(1), name[:mi.start()].strip()
    else:
        mi = re.search(r"\((ИУ|ИГСУ|ИОН|ИЭМИТ|ИПНБ)\)", name)
        if mi:
            inst, name = mi.group(1), (name[:mi.start()] + name[mi.end():]).strip()
    return name, inst, form, basis


def _val(x: str):
    """«270» → 270; «300*» и «зачисление по квотам» → 300 с пометкой «только БВИ/квоты»; «-» → пусто."""
    x = x.strip()
    digits = re.sub(r"\D", "", x)
    if not digits:
        if re.search(r"квот|бви|без вступит|олимпиад", x, re.I):
            return 300, True
        return "", False
    return int(digits), "*" in x


def parse(tables) -> tuple[list[dict], list[int]]:
    """Возвращает строки и список лет. Бюджетные значения «300*» помечаются как квота/БВИ."""
    rows: dict[tuple, dict] = {}
    years: list[int] = []
    for tb in tables:
        if not tb or len(tb[0]) < 5:
            continue
        hdr_years = [int(h) for h in tb[0][2:] if re.fullmatch(r"20\d\d", h.strip())]
        if not hdr_years:
            continue
        years = sorted(set(years) | set(hdr_years))
        for r in tb[1:]:
            if len(r) < 2 + len(hdr_years):
                continue
            d, p = r[0].strip(), r[1].strip()
            name, inst, form, basis = split_prog(p)
            row = rows.setdefault((d, name, inst, form), {"направление": d, "программа": name, "институт": inst, "форма": form})
            for y, x in zip(hdr_years, r[2:2 + len(hdr_years)]):
                v, quota = _val(x)
                row[f"{basis}_{y}"] = v
                if quota:
                    row[f"{basis}_{y}_квота"] = 1
    return list(rows.values()), years


def write_csv(rows, years, path):
    cols = ["направление", "программа", "институт", "форма"] + [f"бюджет_{y}" for y in years] + \
           [f"бюджет_{y}_квота" for y in years] + [f"договор_{y}" for y in years]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
