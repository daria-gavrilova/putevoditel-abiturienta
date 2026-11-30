import random
from dev4_programs import NICK
T2 = ["{n} — сколько платить", "а на {n} бюджет есть?", "подскажите стоимость {n}", "проходные баллы {n} за прошлые годы",
      "{n} какие вступительные", "интересует программа {n}", "{n} сколько человек берут", "учебный план {n}",
      "что изучают на программе {n}", "{n}: экзамены и проходной"]
def typo(n, rnd):
    ws = n.split(); i = max(range(len(ws)), key=lambda j: len(ws[j])); w = ws[i]
    if len(w) > 6:
        k = rnd.randrange(2, len(w) - 2); w = w[:k] + w[k + 1] + w[k] + w[k + 2:]
    ws[i] = w; return " ".join(ws)
rnd = random.Random(11)
DEV4B = []
for pid, names in NICK.items():
    n = names[0]
    DEV4B.append((rnd.choice(T2).format(n=n), "PID:" + pid))
    DEV4B.append((rnd.choice(T2).format(n=typo(n, rnd)), "PID:" + pid))
