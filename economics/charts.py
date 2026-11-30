"""Графики к экономическому расчёту (matplotlib). Вызывается из calc.py, сохраняет PNG в charts/."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLORS = {"pessimistic": "#C8553D", "base": "#2E5EAA", "optimistic": "#3A8F5C", "fact": "#7A4EAB"}
NAMES = {"pessimistic": "Пессимистичный", "base": "Базовый", "optimistic": "Оптимистичный", "fact": "Факт из журнала"}
INK, GRID = "#222222", "#DDDDDD"

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK,
                     "text.color": INK, "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "figure.dpi": 150})


def _color(key):
    return COLORS.get(key, "#7A4EAB")


def _fmt(x, _=None):
    return f"{x:,.0f}".replace(",", " ")


def _save(fig, out, name):
    path = out / name
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def cumulative(results, out, horizon):
    fig, ax = plt.subplots(figsize=(8, 4.5))
    offsets = {"optimistic": (-34, 8), "base": (8, -16), "pessimistic": (8, -16)}
    for key, r in results.items():
        months = [0] + [m for m, *_ in r["flow"]]
        cum = [-r["one_time_rub"]] + [c for *_, c in r["flow"]]
        ax.plot(months, cum, color=_color(key), lw=2.2, label=NAMES.get(key, key))
        if r["payback_months"]:
            m = r["payback_months"]
            ax.scatter([m], [r["flow"][m - 1][3]], color=_color(key), zorder=5)
            ax.annotate(f"{m} мес.", (m, r["flow"][m - 1][3]), textcoords="offset points", xytext=offsets.get(key, (6, -14)),
                        color=_color(key), fontsize=9)
    ax.axhline(0, color=INK, lw=1)
    ax.set_xlabel("Месяцы после запуска")
    ax.set_ylabel("Накопленный эффект, ₽")
    ax.set_title("Окупаемость: накопленная экономия за вычетом затрат", loc="left", fontweight="bold")
    ax.yaxis.set_major_formatter(_fmt)
    ax.set_xlim(0, horizon)
    ax.legend(frameon=False)
    return _save(fig, out, "1_okupaemost.png")


def yearly_cost(results, out, rows):
    manual = sum(r["rub"] for r in rows)
    keys = list(results)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    xs = list(range(len(keys) + 1))
    labels = ["Сейчас\n(вручную)"] + [NAMES.get(k, k) for k in keys]
    ax.bar(0, manual, color="#8C8C8C", width=0.6)
    ax.text(0, manual, _fmt(manual), ha="center", va="bottom", fontsize=9)
    for i, k in enumerate(keys, 1):
        r = results[k]
        rest = r["yearly_manual_rub"] - r["saving_year_rub"]
        bot = r["monthly_cost_rub"] * 12
        ax.bar(i, rest, color="#8C8C8C", width=0.6, label="Обращения вручную" if i == 1 else None)
        ax.bar(i, bot, bottom=rest, color="#E0A030", width=0.6, label="Поддержка бота" if i == 1 else None)
        ax.text(i, rest + bot, _fmt(rest + bot), ha="center", va="bottom", fontsize=9)
    ax.set_xticks(xs)
    ax.set_xticklabels(labels)
    ax.set_ylabel("₽ в год")
    ax.yaxis.set_major_formatter(_fmt)
    ax.set_title("Годовые затраты на обработку обращений: до и после (без разовых затрат)", loc="left", fontweight="bold")
    ax.legend(frameon=False, loc="upper right")
    return _save(fig, out, "2_zatraty_do_posle.png")


def channels(rows, out):
    rows = sorted(rows, key=lambda r: r["rub"])
    fig, ax = plt.subplots(figsize=(8, 3.8))
    ax.barh([r["name"] for r in rows], [r["rub"] for r in rows], color="#2E5EAA")
    total = sum(r["rub"] for r in rows) or 1
    for i, r in enumerate(rows):
        ax.text(r["rub"], i, f"  {_fmt(r['rub'])} ₽ · {100 * r['rub'] / total:.0f}%", va="center", fontsize=9)
    ax.set_xlim(0, max(r["rub"] for r in rows) * 1.35)
    ax.xaxis.set_major_formatter(_fmt)
    ax.set_xlabel("₽ в год")
    ax.grid(axis="y", visible=False)
    ax.set_title("Во что обходится ручная обработка обращений, по каналам", loc="left", fontweight="bold")
    return _save(fig, out, "3_kanaly.png")


def sensitivity(project, inputs, rate, results, out):
    xs = list(range(5, 96, 5))
    ys = [project(inputs, x, rate)["payback_months"] for x in xs]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
    ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#555555", lw=2)
    for key, r in results.items():
        if r["payback_months"]:
            ax.scatter([r["deflection_pct"]], [r["payback_months"]], color=_color(key), s=60, zorder=5,
                       label=f"{NAMES.get(key, key)}: {r['deflection_pct']:g}% → {r['payback_months']} мес.")
    ax.set_xlabel("Доля обращений, закрытых ботом, %")
    ax.set_ylabel("Срок окупаемости, мес.")
    ax.set_title("Чувствительность: как быстро окупается бот", loc="left", fontweight="bold")
    ax.set_ylim(bottom=0)
    ax.legend(frameon=False)
    if len(pts) < len(xs):
        ax.text(0.02, 0.04, "При малой доле бот за горизонт расчёта не окупается", transform=ax.transAxes,
                fontsize=9, color="#555555")
    return _save(fig, out, "4_chuvstvitelnost.png")


def build_all(results, rows, inputs, rate, project, out_dir):
    out = Path(out_dir)
    out.mkdir(exist_ok=True)
    return [cumulative(results, out, inputs["horizon"]["months"]),
            yearly_cost(results, out, rows),
            channels(rows, out),
            sensitivity(project, inputs, rate, results, out)]
