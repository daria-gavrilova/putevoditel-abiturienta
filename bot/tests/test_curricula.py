"""Разбор учебных планов (build_curricula.py) и дисциплины в карточках (curricula.py)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_curricula as bc  # noqa: E402
import curricula  # noqa: E402
import kb  # noqa: E402
import programs  # noqa: E402

# фрагмент текста плана, как его отдаёт pdftotext -layout: перенос названия в две и три строки, практика
PLAN = """
  +       Б1.О.01.01.01       История России                                    1        2       4    4   36   144   144
  +       Б1.О.02.03          Вычислительные системы, сети и телекоммуникации   3                3    3   36   108   108
                              Компоненты, инструменты и администрирование
  +       Б1.О.02.04                                                            4                3    3   36   108   108
                              операционных систем
  +       Б1.В.01.01          Язык R                                                     3       4    4   36   144   144
                              Организация добровольческой (волонтерской)
  +       ФТД.02              деятельности и взаимодействие с социально         3                2    2   36   72    72
                              ориентированными НКО
  +       Б1.В.ДВ.01.01       Мировая экономика                                 5                3    3   36   108   108
  +       Б2.О.01             (У)     Ознакомительная практика                  4                6    6   36   216   216
"""


def test_parse_layout_text():
    rows = {r["code"]: r for r in bc.parse_text(PLAN)}
    assert rows["Б1.О.01.01.01"] == {"code": "Б1.О.01.01.01", "name": "История России", "ze": 4, "sem": [1, 2],
                                     "part": "обязательная"}
    assert rows["Б1.О.02.03"]["name"] == "Вычислительные системы, сети и телекоммуникации"
    assert rows["Б1.О.02.04"]["name"] == "Компоненты, инструменты и администрирование операционных систем"
    assert rows["ФТД.02"]["name"] == ("Организация добровольческой (волонтерской) деятельности и взаимодействие с "
                                      "социально ориентированными НКО")
    assert rows["Б1.В.01.01"]["part"] == "профильная" and rows["Б1.В.ДВ.01.01"]["part"] == "по выбору"
    assert rows["Б2.О.01"]["name"] == "Ознакомительная практика" and rows["Б2.О.01"]["part"] == "практика"


def test_header():
    h = bc.header("УЧЕБНЫЙ ПЛАН 01.03.02 Направление «Прикладная математика и информатика» профиль «Прикладные "
                  "цифровые технологии» … Год начала подготовки (по учебному плану) 2026 … Форма обучения: Очная")
    assert h == {"code": "01.03.02", "profile": "Прикладные цифровые технологии", "form": "очная", "year": 2026}


def test_cards_use_curricula():
    data = curricula.load()
    assert len(data) >= 10
    k = kb.get()
    p = next(x for x in k.programs if x.id in data)
    sp = curricula.special(p)
    assert sp and not any(curricula.GENERIC.search(r["name"]) for r in sp)
    assert "по учебному плану" in programs.card(p)
    assert all(len(programs.card(x)) < 4096 for x in k.programs)
