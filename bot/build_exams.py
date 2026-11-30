"""Разбор официального перечня вступительных испытаний (приказ/приложение РАНХиГС, Москва, 2026/27).

Источник: https://www.ranepa.ru/upload/doc/pk/2026/Perechen_VI-2026.pdf
Запуск:  python build_exams.py <путь к PDF> <куда сохранить exams.json>
"""
import json
import re
import sys

import pdfplumber


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip()


def parse(pdf_path: str) -> list[dict]:
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                rows += [[clean(c) for c in r] for r in table if len(r) >= 12]
    blocks, cur, section, direction = [], None, "", ""
    last = {"program": "", "institute": "", "form": ""}
    for r in rows:
        c0, c1, c2, c3, c4, c5, c6 = r[:7]
        if c0.startswith("Код и") or c0 == "1":
            continue
        if c0 in ("БАКАЛАВРИАТ", "СПЕЦИАЛИТЕТ"):
            section = c0
            continue
        if c0 or c1 or c4:
            if c0:
                direction = c0
            if c1:
                last = {"program": c1, "institute": c2, "form": c3}
            cur = {"section": section, "direction": direction, "source": c4, **last, "subjects": [], "choice": False}
            blocks.append(cur)
        if cur is None or not c6:
            continue
        if "выбору" in c6.lower():
            cur["choice"] = True
            continue
        if c6.startswith("Наименование"):  # повтор шапки таблицы на новой странице
            continue
        cur["subjects"].append({"priority": c5 or None, "name": c6.replace("*", "").strip(), "choice": cur["choice"]})
    return blocks


def normalize(blocks: list[dict]) -> list[dict]:
    out = []
    for b in blocks:
        src = b["source"].lower()
        if "иностран" in src:
            continue  # места для иностранных граждан в подборщик не включаем
        basis = "бюджет" if "бюджет" in src or "контрольных" in src else "договор"
        slots: dict[str, list[str]] = {}
        last_pr = None
        for s in b["subjects"]:
            pr = s["priority"] or last_pr
            last_pr = pr
            slots.setdefault(pr, []).append(s["name"])
        m = re.search(r"\"(.+)\"", b["program"]) or re.search(r"«(.+)»", b["program"])
        name = m.group(1) if m else b["program"]
        code, _, dname = b["direction"].partition(" ")
        out.append({
            "section": b["section"], "code": code, "direction": dname.strip(), "program": name,
            "institute": b["institute"], "form": b["form"], "basis": basis,
            "slots": [{"priority": int(p), "options": o} for p, o in sorted(slots.items(), key=lambda x: int(x[0]))],
        })
    return out


if __name__ == "__main__":
    data = normalize(parse(sys.argv[1]))
    json.dump(data, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(len(data), "программ-источников")
