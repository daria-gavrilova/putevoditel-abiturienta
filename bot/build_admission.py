"""Разбор официального документа «Информация о результатах приёма» РАНХиГС в таблицу data/admission_<год>.csv.

Источник 2025: https://www.ranepa.ru/upload/doc/pk/Result_priem_2025.pdf (раздел «Сведения об образовательной
организации» → «Образование» → «Информация о результатах приёма»).
Запуск:  python build_admission.py <pdf> <год> <куда сохранить csv>
"""
import csv
import re
import sys

import pdfplumber


def num(x: str):
    x = (x or "").replace(",", ".").replace("\xa0", "").strip()
    return float(x) if re.fullmatch(r"\d+(\.\d+)?", x) else None


def parse(path: str) -> list[dict]:
    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                for r in table:
                    r = [re.sub(r"\s+", " ", (c or "").replace("\n", " ")).strip() for c in r]
                    if len(r) < 10 or not re.fullmatch(r"\d\d\.\d\d\.\d\d", r[0]):
                        continue
                    level = r[2]
                    if "бакалавриат" not in level and "специалитет" not in level:
                        continue
                    name = r[1]
                    direction, _, prog = name.partition("Образовательная программа:")
                    direction = re.split(r"Однопрофильный конкурс", direction)[0].strip()
                    out.append({
                        "код": r[0], "направление": direction, "программа": prog.strip(), "форма": r[3],
                        "принято_бюджет": int(num(r[4]) or 0) + int(num(r[5]) or 0) + int(num(r[6]) or 0),
                        "принято_платное": int(num(r[7]) or 0),
                        "средний_балл_бюджет": num(r[8]), "средний_балл_платное": num(r[9]),
                    })
    names = {r["код"]: r["направление"] for r in out if r["направление"]}
    for r in out:  # у «однопрофильных конкурсов» название направления в таблице может быть пустым
        r["направление"] = r["направление"] or names.get(r["код"], r["код"])
    return out


if __name__ == "__main__":
    rows = parse(sys.argv[1])
    cols = ["год", "код", "направление", "программа", "форма", "принято_бюджет", "принято_платное",
            "средний_балл_бюджет", "средний_балл_платное"]
    with open(sys.argv[3], "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({"год": sys.argv[2], **r})
    print(len(rows), "строк")
