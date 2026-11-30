"""Прогон наборов вопросов через обработчик сообщений бота без Telegram.

    cd social-project/bot
    PYTHONPATH=tests/dialogs/shim python tests/dialogs/runset.py holdout6_questions HOLD6

shim — заглушки aiogram и rapidfuzz, чтобы прогон шёл без установки библиотек и без сети. Ожидание у вопроса:
f:ID — ответ из базы (несколько через |), P — ответ о программах, C — шансы по баллам, G — подбор, 0 — нет ответа.
Наборы holdout* составлены до настройки поиска и по ним ничего не подгонялось до первого прогона (честный замер);
dev* — рабочие наборы, по которым поиск дорабатывался.
"""
import sys, os, asyncio, types, tempfile, pathlib
HERE=pathlib.Path(__file__).resolve().parent
BOT=str(HERE.parent.parent); sys.path.insert(0,BOT); sys.path.insert(0,str(HERE)); os.chdir(BOT)
import storage; storage.DB=str(pathlib.Path(tempfile.mkdtemp())/'log.db')
import bot as B
sent=[]
class Msg:
    def __init__(s,text='',uid=7): s.text=text; s.from_user=types.SimpleNamespace(id=uid); s.chat=s.from_user; s.bot=s
    async def answer(s,text,**k): sent.append((text,k.get('reply_markup')))
    async def edit_text(s,text,**k): sent.append((text,k.get('reply_markup')))
    async def send_chat_action(s,*a,**k): pass
class Cb:
    def __init__(s,data,uid=7): s.data=data; s.from_user=types.SimpleNamespace(id=uid); s.message=Msg('',uid)
    async def answer(s,*a,**k):
        if a: sent.append(("ALERT "+a[0],None))
def btns(mk): return [(b.text,getattr(b,'callback_data',None)) for r in mk.inline_keyboard for b in r]
import re, importlib, collections
import faq
ITEMS = {it.id: it for it in faq.load(os.path.join(BOT, 'faq.csv'))}

def classify(text, mk):
    b = btns(mk) if mk else []
    if "Не нашёл точного ответа" in text: return "NONE", []
    if text.startswith("Возможно, вас интересует"):
        return "S", [int(d.split(":")[-1]) for _, d in b if d and d.startswith("q:") and d.split(":")[-1].isdigit()]
    if text.startswith("🧮") and "Подбор:" in text[:40]: return "G", []
    if text.startswith("🧮"): return "C", []
    if text.startswith("🏁"): return "L", []
    for i, it in ITEMS.items():
        if f"<b>{it.question}</b>" in text[:400] or f"<b>{__import__('html').escape(it.question)}</b>" in text[:400]:
            return "F", [i]
    if text.startswith("📈"): return "SC", []
    if text.startswith(("🔎", "📝 <b>Программы")): return "P", []
    if text.startswith(("🎓", "🏛", "📚", "💳", "📝", "👥", "⚖️")) or "<b>Программ" in text[:200]: return "P", []
    return "OTHER", []

LAST_TEXT = [""]
LAST_BTNS = [[]]
import kb as _kb
PNAMES = {p.id: p.name for p in _kb.get().programs}


def verdict(exp, kind, ids):
    alts = exp.split("|")
    # «PID:номер» — ответ о программе с этим номером (кнопка карточки pr:p:номер или её название в ответе)
    if exp.startswith("PID:"):
        pid = exp[4:]
        if kind in ("P", "SC", "C") and (f"pr:p:{pid}" in " ".join(d or "" for _, d in LAST_BTNS[0]) or PNAMES.get(pid, "?") in LAST_TEXT[0]):
            return "ok" if LAST_BTNS[0].__len__() <= 3 or PNAMES.get(pid, "?") in LAST_TEXT[0][:300] else "list"
        return "wrongprog" if kind in ("P", "SC") else ("none" if kind == "NONE" else "wrong")
    # «P:текст» — ответ о программе с этим текстом
    for a in alts:
        if a.startswith("P:"):
            if kind in ("P", "SC") and a[2:].lower() in LAST_TEXT[0].lower():
                return "ok"
    alts = [("P" if a.startswith("P:") else a) for a in alts]
    if any(a.startswith("P:") for a in exp.split("|")) and kind in ("P", "SC"):
        return "wrongprog"
    want_f = {int(a[2:]) if a.startswith("f:") else int(a) for a in alts if a.startswith("f:") or a.isdigit() and a != "0"}
    # «f:1|79» → ids 1, 79 (второй без префикса)
    want_f = set()
    for a in alts:
        a = a.replace("f:", "")
        if a.isdigit() and a != "0": want_f.add(int(a))
    tags = {a for a in alts if a in ("P", "C", "G", "L", "0")}
    if kind == "F" and ids and ids[0] in want_f: return "ok"
    if kind in ("P", "C", "G", "L") and kind in tags: return "ok"
    if kind == "G" and "C" in tags: return "ok"
    if kind == "SC" and ("P" in tags or want_f & {4, 77}): return "ok"   # таблица проходных баллов
    if kind == "S" and want_f & set(ids): return "variants"
    if "0" in tags and kind in ("NONE", "S", "OTHER"): return "ok"
    if kind in ("NONE",): return "none"
    if kind == "S": return "wrongvariants"
    return "wrong"

async def run(qs, show=True):
    res = collections.Counter(); bad = []
    for q, exp in qs:
        B.STATE.clear(); storage.forget_scores(7); sent.clear()
        await B.free_text_entry(Msg(q))
        t, mk = sent[-1]
        kind, ids = classify(t, mk)
        LAST_TEXT[0] = t
        LAST_BTNS[0] = btns(mk) if mk else []
        v = verdict(exp, kind, ids)
        res[v] += 1
        if v not in ("ok",):
            bad.append((v, q, exp, kind, ids[:4], t[:70].replace("\n", " ")))
    n = len(qs)
    print(f"всего {n}: верно {res['ok']} ({100*res['ok']//n}%), не та программа {res['wrongprog']}, список из нескольких {res['list']}, в вариантах {res['variants']}, "
          f"неверные варианты {res['wrongvariants']}, мимо {res['wrong']}, нет ответа {res['none']}")
    if show:
        for b in sorted(bad): print(" ", b)
    return res, bad

if __name__ == "__main__":
    mod = importlib.import_module(sys.argv[1])
    asyncio.run(run(getattr(mod, sys.argv[2])))
