"""Дисциплины программ по учебным планам (data/curricula.json, собирается build_curricula.py из PDF планов).

Общие для всех программ предметы (история, философия, физкультура, БЖД и т. п.), практики, итоговая аттестация и
«заглушки» элективов в списки «чем отличается программа» не попадают — их видно только в полном плане.
"""
import json
import re

import kb
import scores

FILE = scores.DATA / "curricula.json"
_cache = {"mtime": None, "data": {}}

GENERIC = re.compile(
    r"^(история россии|философия|безопасность жизнедеятельности|основы российской государственности|"
    r"русский язык как государственный|иностранный язык|культура личности и общества|физическая культура|"
    r"элективные (дисциплины|курсы)|модуль .?обучение служением|социально.?.?психологическая адаптация|"
    r"концепции современного естествознания|основы национальной безопасности|цифровое общество и цифровое государство|"
    r"введение в профессию|основы военной подготовки)", re.I)
MAIN_PARTS = ("обязательная", "профильная", "по выбору")


def load() -> dict:
    try:
        mtime = FILE.stat().st_mtime
    except OSError:
        return {}
    if _cache["mtime"] != mtime:
        _cache["data"] = json.loads(FILE.read_text(encoding="utf-8"))
        _cache["mtime"] = mtime
    return _cache["data"]


def rows(p: kb.Program) -> list[dict]:
    return (load().get(p.id) or {}).get("disciplines", [])


def year(p: kb.Program) -> int | None:
    return (load().get(p.id) or {}).get("year")


def special(p: kb.Program) -> list[dict]:
    """Дисциплины, которые отличают программу: без общих предметов, практик и аттестации; по семестрам."""
    out = [r for r in rows(p) if r["part"] in MAIN_PARTS and not GENERIC.search(r["name"])]
    return sorted(out, key=lambda r: (min(r["sem"]) if r["sem"] else 99, -r["ze"]))


def names(p: kb.Program) -> list[str]:
    """Список для карточки и сравнения: по учебному плану, а если плана нет — со страницы программы."""
    sp = special(p)
    return [r["name"] for r in sp] if sp else list(p.disciplines)


def by_course(p: kb.Program) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in special(p):
        course = (min(r["sem"]) + 1) // 2 if r["sem"] else 0
        out.setdefault(course, []).append(r)
    return dict(sorted(out.items()))


def practices(p: kb.Program) -> list[str]:
    return [r["name"] for r in rows(p) if r["part"] == "практика"]
