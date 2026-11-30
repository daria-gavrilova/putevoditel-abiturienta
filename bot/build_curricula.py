"""Разбор учебных планов (PDF с ranepa.ru) в data/curricula.json: дисциплины программы, зачётные единицы, семестры.

    python build_curricula.py ПАПКА_С_PDF

Имя файла не важно: программа узнаётся по первой странице плана (код направления, профиль, форма обучения) и
сопоставляется с базой знаний. PDF в репозиторий не кладутся — только итоговая таблица.

Строка дисциплины в плане: «+ Б1.О.01.01.01 История России 1 2 4 4 36 144 …» — код, название, семестры контроля
(экзамены, зачёты), з.е. экспертные и фактические, 36 часов в з.е., часы по плану… Текст берётся утилитой pdftotext
(poppler) с сохранением колонок: она правильно читает повёрнутые страницы, а длинное название, перенесённое в ячейке,
даёт строки над и под строкой дисциплины — они склеиваются обратно.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import kb
import programs
import scores

OUT = scores.DATA / "curricula.json"

CODE = r"(?:Б\d|ФТД)(?:\.(?:\d+|[А-ЯA-Z]{1,2}))*"
LINE = re.compile(rf"^\+\s*({CODE})\s*(.+)$")
# з.е. экспертные, з.е. фактические, 36 часов в з.е., часы по плану (= з.е. × 36)
ZE = re.compile(r"(?<![\d,])(\d{1,2})\s+(\d{1,2})\s+36\s+(\d{2,4})\b")

PARTS = [  # по коду дисциплины → часть плана
    (r"^Б1\.О", "обязательная"),
    (r"^Б1\.В\.(ДВ|ДЭ)|\.ДЭ\.|\.ДВ\.", "по выбору"),
    (r"^Б1\.В", "профильная"),
    (r"^Б2", "практика"),
    (r"^Б3", "итоговая аттестация"),
    (r"^ФТД", "факультатив"),
]
ELECTIVE = re.compile(r"\.(ДВ|ДЭ)\.")


def part_of(code: str) -> str:
    if ELECTIVE.search(code):
        return "по выбору"
    return next((name for rx, name in PARTS if re.search(rx, code)), "")


def semesters(control: str) -> list[int]:
    out = set()
    for tok in re.split(r"[,\s]+", control.strip()):
        if not tok.isdigit():
            continue
        if int(tok) <= 12:
            out.add(int(tok))
        else:  # «12» в столбце контроля — семестры 1 и 2
            out.update(int(c) for c in tok if c != "0")
    return sorted(s for s in out if 1 <= s <= 12)


# «+» — дисциплина плана; «-» — альтернатива по выбору (в итог плана не входит); вид практики «(У)» может стоять
# вплотную к коду: «Б2.О.02(У)»
ROW = re.compile(rf"^(\s*)([+-])\s+({CODE})(?:\([А-Яа-я]{{1,3}}\))?(\s*)(.*)$")


def pdf_text(path: Path, first: int | None = None, last: int | None = None) -> str:
    cmd = ["pdftotext", "-layout"] + (["-f", str(first)] if first else []) + (["-l", str(last)] if last else [])
    return subprocess.run(cmd + [str(path), "-"], capture_output=True, check=True).stdout.decode("utf-8", "replace")


def split_row(rest: str) -> tuple[str, dict | None]:
    """(название в строке, числа) — числа: з.е. и семестры контроля."""
    for m in ZE.finditer(rest):
        ze, fact, hours = int(m[1]), int(m[2]), int(m[3])
        if fact and hours == fact * 36:
            head = rest[:m.start()].rstrip()
            parts = re.split(r"\s{2,}", head.strip())
            if len(parts) > 1 and re.fullmatch(r"\([А-Яа-я]{1,3}\)", parts[0]):   # «(У)  Ознакомительная практика»
                parts = [parts[0] + " " + parts[1]] + parts[2:]
            name = parts[0] if parts and re.search(r"[а-яА-ЯёЁa-zA-Z]{2}", parts[0]) else ""
            ctl = " ".join(parts[1:] if name else parts)
            return name, {"ze": fact, "sem": semesters(ctl)}
    head = re.split(r"\s{2,}", rest.strip())
    return (head[0] if head and re.search(r"[а-яА-ЯёЁa-zA-Z]{2}", head[0]) else ""), None


def parse_text(text: str) -> list[dict]:
    lines = text.split("\n")
    rows = []  # [индекс строки, код, название, числа, колонка названия]
    for i, line in enumerate(lines):
        m = ROW.match(line)
        if m:
            name, nums = split_row(m[5])
            col = m.start(5) + (len(m[5]) - len(m[5].lstrip()))
            if nums is not None:
                nums["alt"] = m[2] == "-"
            rows.append([i, m[3], name, nums, col if name else None])
    cols = sorted(r[4] for r in rows if r[4] is not None)
    namecol = cols[len(cols) // 2] if cols else 0
    row_at = {r[0]: r for r in rows}

    def cont(i):  # строка-продолжение названия: текст в колонке названий, без чисел
        if not 0 <= i < len(lines) or i in row_at:
            return None
        line = lines[i]
        txt = line.strip()
        start = len(line) - len(line.lstrip())
        near = [r[4] for r in (row_at.get(i - 1), row_at.get(i + 1)) if r and r[4] is not None]
        ref = near[0] if near else namecol   # колонка названий на этой странице (зависит от длины кодов)
        if not txt or abs(start - ref) > 4 or re.search(r"\s{3,}\S", txt) or re.fullmatch(r"[\d\s,.;-]+", txt):
            return None
        return txt

    claimed = set()
    for r in rows:   # название целиком вне строки: часть над строкой и часть под ней
        if not r[2]:
            up, down = cont(r[0] - 1), cont(r[0] + 1)
            r[2] = " ".join(x for x in (up, down) if x)
            claimed.update(j for j, x in ((r[0] - 1, up), (r[0] + 1, down)) if x)
    # название в три строки и больше: середина в строке дисциплины, края — над и под ней. Строка с маленькой буквы —
    # хвост названия строкой выше; с большой — начало названия строкой ниже, если то продолжается с маленькой буквы
    # (иначе это заголовок раздела вроде «Дисциплины по физической культуре и спорту»)
    for i in range(len(lines)):
        txt = cont(i)
        if not txt or i in claimed:
            continue
        above, below = row_at.get(i - 1), row_at.get(i + 1)
        if txt[0].islower() and above and above[2]:
            above[2] += " " + txt
            claimed.add(i)
        elif txt[0].isupper() and below and below[2] and below[2][0].islower():
            below[2] = txt + " " + below[2]
            claimed.add(i)
    out, seen = [], set()
    for _, code, name, nums, _ in rows:
        name = re.sub(r"^\([А-Яа-я]{1,3}\)\s*", "", name)   # (У), (П), (Пд) — вид практики
        name = re.sub(r"\s+", " ", name).strip(" -")
        if not nums or not name or code in seen:
            continue
        seen.add(code)
        out.append({"code": code, "name": name, "ze": nums["ze"], "sem": nums["sem"],
                    "part": "по выбору" if nums["alt"] and part_of(code) != "факультатив" else part_of(code)})
    return out


def header(text: str) -> dict:
    """Код, профиль, форма и год начала подготовки с первой страницы плана."""
    flat = re.sub(r"\s+", " ", text)
    code = re.search(r"\b(\d\d\.\d\d\.\d\d)\b", flat)
    prof = re.search(r"(?:профиль|специализация|направленность[^«]*)\s*«([^»]+)»", flat, re.I)
    form = re.search(r"Форма обучения:\s*(Очно-заочная|Очная|Заочная)", flat, re.I)
    year = re.search(r"Год начала подготовки[^\d]*(\d{4})", flat)
    return {"code": code[1] if code else "", "profile": prof[1].strip() if prof else "",
            "form": form[1].lower() if form else "", "year": int(year[1]) if year else None}


def parse_pdf(path: Path) -> tuple[dict, list[dict]]:
    return header(pdf_text(path, 1, 1)), parse_text(pdf_text(path, 2))


def match(head: dict, k: kb.KB) -> kb.Program | None:
    cands = [p for p in k.programs if p.code == head["code"] and p.form == head["form"]]
    n = programs._n(head["profile"])
    exact = [p for p in cands if programs._n(p.name) == n]
    if exact:
        return exact[0]
    part = [p for p in cands if n and (programs._n(p.name) in n or n in programs._n(p.name))]
    return part[0] if len(part) == 1 else (cands[0] if len(cands) == 1 else None)


def build(folder: Path) -> tuple[dict, list[str]]:
    k = kb.get()
    out, problems = {}, []
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.read_bytes()[:4] != b"%PDF":
            continue
        head, rows = parse_pdf(f)
        p = match(head, k)
        if not p:
            problems.append(f"{f.name}: не нашлась программа для {head}")
            continue
        if len(rows) < 15:
            problems.append(f"{f.name} ({p.name}): разобрано только {len(rows)} дисциплин")
        out[p.id] = {"program": p.name, "form": p.form, "year": head["year"], "disciplines": rows}
    return out, problems


if __name__ == "__main__":
    data, problems = build(Path(sys.argv[1]))
    # по строке на программу: файл компактный, а изменения в git видны по программам
    body = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
                       for k, v in sorted(data.items()))
    OUT.write_text("{\n" + body + "\n}\n", encoding="utf-8")
    print(f"программ: {len(data)}, дисциплин: {sum(len(v['disciplines']) for v in data.values())}")
    print("\n".join(problems))
