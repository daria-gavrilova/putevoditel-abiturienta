"""Полная сверка подбора со страницами программ на ranepa.ru (предметы и минимальные баллы).

Запуск: python verify_site.py <urls.json>   (список адресов страниц программ)
Страницы программ — официальный сайт университета; данные подбора берутся из перечня испытаний и приказа о минимальных баллах.
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from bs4 import BeautifulSoup

import picker
import sync

ALI = {"Математика": "Математика (профильная)"}


def parse_page(html: bytes) -> dict:
    soup = BeautifulSoup(html.decode("utf-8", "ignore"), "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" "))
    title = (soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "")
    form = (re.search(r"Форма обучения (Очная|Очно-заочная|Заочная) Срок обучения", text) or [None, ""])[1].lower()
    m = re.search(r"Предметы и минимальные баллы \(договор/бюджет\)(.*?)Государственная аккредитация", text)
    block = m.group(1) if m else ""
    req, _, opts = block.partition("По выбору:")

    def items(s):
        return {ALI.get(n.strip(), n.strip()): {"договор": int(a), "бюджет": int(c)}
                for n, a, c in re.findall(r"([А-Яа-я ()]+?)\s+(\d+)/(\d+)", s)}
    return {"title": title, "form": form, "req": items(req), "opts": items(opts)}


def compare(page: dict) -> list[str]:
    if not page["req"] and not page["opts"]:
        return ["на странице нет блока предметов"]
    site = {**page["req"], **page["opts"]}
    found, out = False, []
    for basis in ("договор", "бюджет"):
        cands = [x for x in picker._exams if x["section"] in ("БАКАЛАВРИАТ", "СПЕЦИАЛИТЕТ") and x["basis"] == basis
                 and x["form"] == page["form"] and picker._norm(page["title"])[:30] in picker._norm(x["program"])]
        if not cands:
            continue  # на этой форме финансирования программы нет (например, только платные места)
        found = True
        ex = cands[0]
        mine = {o for s in ex["slots"] for o in s["options"]}
        if mine != set(site):
            out.append(f"{basis}: предметы различаются {sorted(mine ^ set(site))}")
        for subj, mins in site.items():
            have = picker._min(basis, ex["program"], subj, ex["form"])
            if subj in mine and have != mins[basis]:
                out.append(f"{basis}: минимум по «{subj}»: у нас {have}, на сайте {mins[basis]}")
        req_mine = {s["options"][0] for s in ex["slots"] if len(s["options"]) == 1}
        if req_mine != set(page["req"]):
            out.append(f"{basis}: обязательные предметы различаются {sorted(req_mine ^ set(page['req']))}")
    return out if found else ["программа не найдена в перечне"]


if __name__ == "__main__":
    urls = json.load(open(sys.argv[1]))
    import time
    pages, failed = [], []
    for u in urls:  # последовательно и с паузой: сайт обрывает частые запросы
        try:
            pages.append((u, parse_page(sync.fetch(u, attempts=6))))
        except Exception as e:
            failed.append((u, str(e)[:60]))
        time.sleep(1.5)
    bad = 0
    for u, pg in pages:
        diff = compare(pg)
        if diff:
            bad += 1
            print("✗", pg["title"], pg["form"], u.rsplit("/", 2)[-2], "|", "; ".join(diff))
    for u, e in failed:
        print("не удалось скачать", u, e)
    print(f"проверено страниц: {len(pages)}, с расхождениями: {bad}, не скачано: {len(failed)}")
