"""Журнал обращений в SQLite. Telegram ID хранится в виде хэша."""
import csv
import hashlib
import io
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager

DB = "log.db"


@contextmanager
def transaction(*schema: str) -> Iterator[sqlite3.Connection]:
    """Применить схему, завершить транзакцию и закрыть соединение."""
    with closing(sqlite3.connect(DB)) as connection, connection:
        for statement in schema:
            connection.execute(statement)
        yield connection


LOG_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS log ("
    "ts INTEGER, user TEXT, kind TEXT, query TEXT, topic TEXT, item_id INTEGER, score REAL)"
)


def _uid(user_id: int) -> str:
    return hashlib.sha256(str(user_id).encode()).hexdigest()[:12]


# ---------- сохранённые баллы ЕГЭ: чтобы не вводить их заново ----------

PROFILE_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS profile (user TEXT PRIMARY KEY, scores TEXT, total INTEGER, "
    "base_math INTEGER, ts INTEGER)"
)


def save_scores(user_id: int, scores: dict | None = None, total: int | None = None, base_math: bool = False) -> None:
    """Баллы по предметам или одна сумма. Новые баллы заменяют старые целиком."""
    with transaction(PROFILE_SCHEMA) as con:
        con.execute("INSERT OR REPLACE INTO profile VALUES (?,?,?,?,?)",
                    (_uid(user_id), json.dumps(scores or {}, ensure_ascii=False), total, int(base_math), int(time.time())))


def load_scores(user_id: int) -> dict | None:
    """{"scores": {...}, "total": int | None, "base_math": bool} или None."""
    with transaction(PROFILE_SCHEMA) as con:
        row = con.execute("SELECT scores, total, base_math FROM profile WHERE user=?", (_uid(user_id),)).fetchone()
    if not row:
        return None
    sc = json.loads(row[0] or "{}")
    if not sc and row[1] is None:
        return None
    return {"scores": sc, "total": row[1], "base_math": bool(row[2])}


def forget_scores(user_id: int) -> None:
    with transaction(PROFILE_SCHEMA) as con:
        con.execute("DELETE FROM profile WHERE user=?", (_uid(user_id),))


def write(user_id: int, kind: str, query: str = "", topic: str = "", item_id: int | None = None, score: float | None = None) -> None:
    """kind: menu | answer | suggest | miss | like | dislike | chat (приветствие, благодарность) | op, op_miss (шпаргалка оператора)"""
    u = _uid(user_id)
    with transaction(LOG_SCHEMA) as con:
        con.execute("INSERT INTO log VALUES (?,?,?,?,?,?,?)", (int(time.time()), u, kind, query, topic, item_id, score))


def stats() -> str:
    with transaction(LOG_SCHEMA) as con:
        total, = con.execute("SELECT COUNT(*) FROM log WHERE kind NOT IN ('op','op_miss')").fetchone()
        users, = con.execute("SELECT COUNT(DISTINCT user) FROM log WHERE kind NOT IN ('op','op_miss')").fetchone()
        ops, = con.execute("SELECT COUNT(*) FROM log WHERE kind='op'").fetchone()
        op_miss, = con.execute("SELECT COUNT(*) FROM log WHERE kind='op_miss'").fetchone()
        # закрыт ботом = показан ответ из базы; открытие раздела меню вопросом не считается
        # (то же определение, что в economics/calc.py --from-log)
        answered, = con.execute("SELECT COUNT(*) FROM log WHERE kind='answer'").fetchone()
        miss, = con.execute("SELECT COUNT(*) FROM log WHERE kind='miss'").fetchone()
        likes, = con.execute("SELECT COUNT(*) FROM log WHERE kind='like'").fetchone()
        dislikes, = con.execute("SELECT COUNT(*) FROM log WHERE kind='dislike'").fetchone()
        bad = con.execute(
            "SELECT query, COUNT(*) c FROM log WHERE kind='dislike' GROUP BY query ORDER BY c DESC LIMIT 5"
        ).fetchall()
        top = con.execute(
            "SELECT topic, COUNT(*) c FROM log WHERE topic!='' AND kind NOT IN ('op','op_miss') GROUP BY topic ORDER BY c DESC LIMIT 5"
        ).fetchall()
        misses = con.execute("SELECT query FROM log WHERE kind='miss' ORDER BY ts DESC LIMIT 10").fetchall()
    closed = answered + miss
    share = f"{answered / closed:.0%}" if closed else "—"
    lines = [
        f"Обращений: {total}, пользователей: {users}",
        f"Доля закрытых ботом: {share} ({answered} из {closed})",
        "Частые темы: " + (", ".join(f"{t} ({c})" for t, c in top) or "—"),
        f"Оценки ответов: 👍 {likes}, 👎 {dislikes}",
    ]
    if ops or op_miss:
        lines.append(f"Шпаргалка операторов: запросов {ops + op_miss}, без ответа в базе {op_miss}")
    if bad:
        lines.append("Ответы с низкой оценкой: " + "; ".join(f"{q} ({c})" for q, c in bad))
    if misses:
        lines.append("Последние вопросы без ответа:")
        lines += [f"• {q}" for q, in misses]
    else:
        lines.append("Вопросов без ответа нет.")
    return "\n".join(lines)


def unanswered_csv(days: int = 30) -> tuple[int, bytes]:
    """Вопросы за последние `days` дней, на которые бот не дал уверенного ответа или получил 👎
    (и вопросы, которых операторы не нашли в шпаргалке).

    Таблица для сотрудника: запрос, сколько раз спрашивали, исход, когда последний раз. Telegram ID не выгружается.
    """
    since = int(time.time()) - days * 86400
    with transaction(LOG_SCHEMA) as con:
        raw = con.execute(
            "SELECT query, kind, ts FROM log WHERE kind IN ('miss','suggest','dislike','op_miss') AND query!='' AND ts>=?",
            (since,)).fetchall()
    groups: dict[str, list] = {}  # без учёта регистра: lower() в SQLite не понимает кириллицу
    for q, kind, ts in raw:
        g = groups.setdefault(" ".join(q.lower().split()), [q, 0, [], 0])
        g[1] += 1
        g[2] += [kind] if kind not in g[2] else []
        g[3] = max(g[3], ts)
    rows = sorted(groups.values(), key=lambda g: (-g[1], -g[3]))
    names = {"miss": "нет ответа", "suggest": "предложены варианты", "dislike": "👎",
             "op_miss": "нет ответа (спросил оператор)"}
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["запрос", "сколько раз", "исход", "последний раз", "номер вопроса в базе (заполнить)"])
    for q, c, kinds, ts in rows:
        w.writerow([q, c, ", ".join(names[k] for k in kinds), time.strftime("%d.%m.%Y", time.localtime(ts)), ""])
    return len(rows), buf.getvalue().encode("utf-8-sig")  # BOM — чтобы Excel открыл кириллицу


# ---------- еженедельный отчёт администраторам ----------

def _meta(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")


def get_meta(key: str) -> str | None:
    with transaction(LOG_SCHEMA) as con:
        _meta(con)
        row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(key: str, value: str) -> None:
    with transaction(LOG_SCHEMA) as con:
        _meta(con)
        con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))


def _times(n: int) -> str:
    return "раза" if n % 10 in (2, 3, 4) and not 12 <= n % 100 <= 14 else "раз"


def weekly(days: int = 7) -> str:
    """Итоги за `days` дней: сколько людей и вопросов, доля ответов, частые вопросы без ответа и с 👎."""
    since = int(time.time()) - days * 86400
    user_kinds = "kind NOT IN ('op','op_miss')"
    with transaction(LOG_SCHEMA) as con:
        users, = con.execute(f"SELECT COUNT(DISTINCT user) FROM log WHERE {user_kinds} AND ts>=?", (since,)).fetchone()
        prev, = con.execute(f"SELECT COUNT(DISTINCT user) FROM log WHERE {user_kinds} AND ts>=? AND ts<?",
                            (since - days * 86400, since)).fetchone()
        new, = con.execute(f"SELECT COUNT(*) FROM (SELECT user, MIN(ts) t FROM log WHERE {user_kinds} GROUP BY user) "
                           "WHERE t>=?", (since,)).fetchone()
        cnt = dict(con.execute("SELECT kind, COUNT(*) FROM log WHERE ts>=? GROUP BY kind", (since,)).fetchall())
        top = con.execute(f"SELECT topic, COUNT(*) c FROM log WHERE topic!='' AND {user_kinds} AND ts>=? "
                          "GROUP BY topic ORDER BY c DESC LIMIT 5", (since,)).fetchall()
        raw = con.execute("SELECT query, kind FROM log WHERE kind IN ('miss','suggest','dislike') AND query!='' "
                          "AND ts>=?", (since,)).fetchall()
    groups: dict[str, list] = {}
    for q, kind in raw:
        g = groups.setdefault(" ".join(q.lower().split()), [q, 0, set()])
        g[1] += 1
        g[2].add(kind)
    worst = sorted(groups.values(), key=lambda g: (-g[1], g[0]))[:10]
    answered, miss, sug = cnt.get("answer", 0), cnt.get("miss", 0), cnt.get("suggest", 0)
    closed = answered + miss + sug
    share = f"{answered / closed:.0%}" if closed else "—"
    trend = f" (неделей раньше — {prev})" if prev else ""
    lines = [f"📊 Итоги бота за {days} дней",
             f"Пользователей: {users}{trend}, из них новых: {new}",
             f"Вопросов текстом и кнопками: {closed}; сразу ответил: {share}",
             f"Без ответа: {miss}, показал варианты: {sug}",
             f"Оценки: 👍 {cnt.get('like', 0)}, 👎 {cnt.get('dislike', 0)}"]
    if top:
        lines.append("Частые темы: " + ", ".join(f"{t} ({c})" for t, c in top))
    if worst:
        mark = {"miss": "нет ответа", "suggest": "варианты", "dislike": "👎"}
        lines += ["", "Что дописать в базу в первую очередь:"]
        lines += [f"• {q} — {c} {_times(c)} ({', '.join(mark[k] for k in sorted(ks))})" for q, c, ks in worst]
    elif users:
        lines += ["", "Вопросов без ответа за неделю нет 🎉"]
    return "\n".join(lines)
