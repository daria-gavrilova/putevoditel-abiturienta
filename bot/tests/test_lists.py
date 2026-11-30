"""Конкурсные списки: разбор выгрузок, расчёт прохода по приоритетам, статус по коду, подписки."""
import io
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import lists  # noqa: E402
import storage  # noqa: E402

CSV = ("Конкурсная группа - 38.03.02 Маркетинг\nОснование поступления - Бюджетная основа\nФорма обучения - Очная\nВсего мест: 3\n\n"
       "№;Уникальный код;Сумма конкурсных баллов;Сумма баллов за инд.дост.;Приоритет;Согласие на зачисление\n"
       "1;1111111;300;0;1;да\n2;2222222;290;5;2;нет\n3;174-574-970 13;280;0;1;да\n4;4444444;270;0;1;\n5;5555555;260;0;3;да\n")


def brute(groups):
    """Проверочный расчёт «в лоб»: все претендуют на текущий приоритет, отказанные сдвигаются, пока всё не устоится."""
    apps = {}
    for gi, g in enumerate(groups):
        for p, x in enumerate(g.entries):
            apps.setdefault(x.uid, []).append((x.priority, gi, g.key, p))
    for a in apps.values():
        a.sort()
    idx = {u: 0 for u in apps}
    while True:
        held = {g.key: [] for g in groups}
        for u, a in apps.items():
            if idx[u] < len(a):
                held[a[idx[u]][2]].append((a[idx[u]][3], u))
        rej = [u for g in groups for _, u in sorted(held[g.key])[g.places:]]
        if not rej:
            return {u: apps[u][idx[u]][2] for u in apps if idx[u] < len(apps[u])}
        for u in rej:
            idx[u] += 1


def test_parse_csv_with_header_and_cp1251():
    g = lists.parse("m.csv", CSV.encode("cp1251"))
    assert not g.error and g.places == 3 and g.basis == "бюджет" and g.form == "очная" and g.code == "38.03.02"
    assert [x.uid for x in g.entries][:3] == ["1111111", "2222222", "17457497013"]     # СНИЛС без дефисов и пробелов
    assert g.entries[1].total == 290 and g.entries[1].priority == 2 and g.entries[1].consent is False


def test_parse_xlsx_and_html():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Количество мест: 2"])
    ws.append(["Позиция", "Код поступающего", "Баллы", "Приоритет", "Оригинал/согласие"])
    ws.append([1, 9999991, 280, 1, "Да"])
    buf = io.BytesIO()
    wb.save(buf)
    g = lists.parse("x.xlsx", buf.getvalue())
    assert g.places == 2 and g.entries[0].uid == "9999991" and g.entries[0].consent is True
    h = "<p>Всего мест: 1</p><table><tr><th>№</th><th>Уникальный код</th></tr><tr><td>1</td><td>777777</td></tr></table>"
    g = lists.parse("x.html", h.encode())
    assert g.places == 1 and g.entries[0].uid == "777777"
    assert lists.parse("bad.html", b"<html>Captcha Loading...</html>").error


def test_allocation_matches_brute_force():
    random.seed(7)
    for _ in range(200):
        ng = random.randint(1, 5)
        groups = [lists.Group(key=f"g{k}", places=random.randint(0, 6)) for k in range(ng)]
        for u in range(random.randint(1, 30)):
            for pr, g in enumerate(random.sample(groups, random.randint(1, ng)), 1):
                g.entries.append(lists.Entry(f"{u:06d}", 0, 200, pr, None))
        for g in groups:
            random.shuffle(g.entries)
            for r, x in enumerate(g.entries, 1):
                x.rank = r
        assert lists.allocate(groups) == brute(groups)


def two_groups():
    a = lists.parse("a.csv", ("Всего мест: 2\nОснование поступления - Бюджетная основа\n№;Уникальный код;Баллы;Приоритет;Согласие\n"
                              "1;1000001;290;1;да\n2;1234567;280;1;нет\n3;1000003;270;2;да\n").encode())
    b = lists.parse("b.csv", ("Всего мест: 1\nОснование поступления - Бюджетная основа\n№;Уникальный код;Баллы;Приоритет;Согласие\n"
                              "1;1000003;299;1;да\n2;1234567;285;2;да\n").encode())
    return lists.Lists([a, b], "сейчас")


def test_status_by_priorities():
    ls = two_groups()
    t = lists.status_text(ls, "1234567")
    assert "1️⃣" in t and "✅ сейчас проходите" in t and "⬜ не рассматривается: проходите по приоритету 1" in t
    assert "при 1 месте" in t and "Итог: сейчас проходите по приоритету 1" in t
    rows = lists.status(ls, "1000003")
    assert [r.passes_all for r in rows] == [True, False]           # приоритет 1 «b» проходит, «a» не рассматривается
    assert "не найден" in lists.status_text(ls, "000")


def test_subscription_notifies_only_on_change(tmp_path):
    storage.DB = str(tmp_path / "log.db")
    ls = two_groups()
    lists.subscribe(5, "1234567", lists.signature(ls, "1234567"))
    assert lists.subscription(5) == "1234567" and lists.changed(ls) == []
    ls.groups[0].places = 1                                         # мест стало меньше: 1234567 вылетает с 1-го приоритета
    ls.cache.clear()
    assert lists.changed(ls) == [(5, "1234567")] and lists.changed(ls) == []
    assert lists.unsubscribe(5) and lists.subscription(5) is None


def test_load_dir_and_summary(tmp_path):
    d = tmp_path / "lists"
    d.mkdir()
    (d / "m.csv").write_bytes(CSV.encode())
    (d / "broken.html").write_bytes(b"<html>Captcha</html>")
    ls = lists.load(d)
    s = lists.summary(ls)
    assert "загружено: 1" in s and "broken.html" in s
