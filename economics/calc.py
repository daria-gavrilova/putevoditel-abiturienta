"""Экономическая оценка бота «Путеводитель абитуриента».

Заполните inputs.json и запустите:  python calc.py
Результат печатается в консоль и сохраняется в result.md и result.csv.

Модель:
  стоимость обращения вручную = время обработки (ч) × стоимость часа сотрудника
  стоимость часа = оклад × (1 + взносы) × (1 + накладные) / рабочие часы в месяце
  экономия в год = обращения × доля закрытых ботом × стоимость обращения вручную
  затраты = разработка (разово) + хостинг + поддержка + обновление данных (регулярно)
  окупаемость = месяц, когда накопленная экономия (с учётом разгона) превышает накопленные затраты
  NPV = сумма дисконтированных (экономия − затраты) − разовые затраты
Параметр --from-log подставляет фактическую долю закрытых ботом вопросов из журнала бота.
"""
import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).parent
SCENARIOS = [("pessimistic", "Пессимистичный"), ("base", "Базовый"), ("optimistic", "Оптимистичный"), ("fact", "Факт из журнала")]


def missing(node, path=""):
    """Список незаполненных (null) полей."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k.startswith("_") or k == "source":
                continue
            out += missing(v, f"{path}{k}.")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += missing(v, f"{path}{i}.")
    elif node is None:
        out.append(path.rstrip("."))
    return out


def hour_cost(staff):
    return (staff["salary_per_month_rub"] * (1 + staff["payroll_tax_pct"] / 100)
            * (1 + staff["overhead_pct"] / 100) / staff["working_hours_per_month"])


def manual_cost(inq, rate):
    """Годовое число обращений, часы и рубли ручной обработки по каналам."""
    rows = []
    for c in inq["channels"]:
        hours = c["per_year"] * c["minutes_each"] / 60
        rows.append({"name": c["name"], "count": c["per_year"], "minutes": c["minutes_each"],
                     "hours": hours, "rub": hours * rate, "rub_each": c["minutes_each"] / 60 * rate})
    return rows


def deflection_from_log(db):
    """Доля вопросов, на которые бот дал ответ (answer) от всех вопросов (answer + miss).

    Это верхняя оценка: ответ из базы не доказывает, что человек не позвонил после него.
    """
    con = sqlite3.connect(db)
    got = dict(con.execute("select kind, count(*) from log where kind in ('answer','miss','suggest') group by kind"))
    answered = got.get("answer", 0)
    asked = answered + got.get("miss", 0)
    if not asked:
        raise SystemExit("В журнале пока нет вопросов.")
    return 100 * answered / asked, asked


def project(inputs, deflection_pct, rate):
    """Помесячный поток денег на горизонте; возвращает показатели."""
    months = inputs["horizon"]["months"]
    ramp = max(1, inputs["bot"]["launch_ramp_months"])
    cover = inputs["bot"]["audience_covered_pct"] / 100
    r_m = (1 + inputs["horizon"]["discount_rate_pct_per_year"] / 100) ** (1 / 12) - 1
    cs = inputs["costs"]
    rows = manual_cost(inputs["inquiries"], rate)
    yearly_manual = sum(r["rub"] for r in rows)
    one_time = cs["development_hours"] * cs["developer_rate_rub_per_hour"] + cs["other_one_time_rub"]
    monthly_cost = (cs["hosting_rub_per_month"]
                    + cs["support_hours_per_month"] * cs["support_rate_rub_per_hour"]
                    + cs["data_update_hours_per_year"] * cs["support_rate_rub_per_hour"] / 12)
    cum = -one_time
    npv = -one_time
    payback = None
    flow = []
    for m in range(1, months + 1):
        k = min(1, m / ramp)
        saving = yearly_manual / 12 * deflection_pct / 100 * cover * k
        net = saving - monthly_cost
        cum += net
        npv += net / (1 + r_m) ** m
        if payback is None and cum >= 0:
            payback = m
        flow.append((m, saving, monthly_cost, cum))
    saving_year = yearly_manual * deflection_pct / 100 * cover
    return {
        "deflection_pct": deflection_pct,
        "yearly_manual_rub": yearly_manual,
        "saving_year_rub": saving_year,
        "saved_hours_year": sum(r["hours"] for r in rows) * deflection_pct / 100 * cover,
        "one_time_rub": one_time,
        "monthly_cost_rub": monthly_cost,
        "net_year_rub": saving_year - monthly_cost * 12,
        "payback_months": payback,
        "npv_rub": npv,
        "roi_pct": 100 * (cum / (one_time + monthly_cost * months)) if (one_time + monthly_cost * months) else None,
        "cost_per_inquiry_bot": (monthly_cost * 12 + one_time / (months / 12)) / max(1, sum(r["count"] for r in rows) * deflection_pct / 100 * cover),
        "flow": flow,
    }


def rub(x):
    return "—" if x is None else f"{x:,.0f}".replace(",", " ")


def report(inputs, results, rate, rows):
    total_n = sum(r["count"] for r in rows)
    L = ["# Экономическая оценка бота «Путеводитель абитуриента»", "",
         "## 1. Стоимость обработки обращения вручную", "",
         f"Стоимость часа сотрудника: **{rub(rate)} ₽** "
         f"(оклад {rub(inputs['staff']['salary_per_month_rub'])} ₽ × взносы {inputs['staff']['payroll_tax_pct']}% "
         f"× накладные {inputs['staff']['overhead_pct']}% ÷ {inputs['staff']['working_hours_per_month']} ч).", "",
         "| Канал | Обращений в год | Минут на обращение | Стоимость обращения, ₽ | Часов в год | Затраты в год, ₽ |",
         "|---|---:|---:|---:|---:|---:|"]
    for r in rows:
        L.append(f"| {r['name']} | {rub(r['count'])} | {r['minutes']:g} | {r['rub_each']:.1f} | {r['hours']:,.0f} | {rub(r['rub'])} |")
    tot_h = sum(r["hours"] for r in rows)
    tot_r = sum(r["rub"] for r in rows)
    L += [f"| **Итого** | **{rub(total_n)}** | {60 * tot_h / total_n if total_n else 0:.1f} | {tot_r / total_n if total_n else 0:.1f} | **{tot_h:,.0f}** | **{rub(tot_r)}** |", "",
          "## 2. Затраты на бота", "",
          f"- Разовые (разработка и прочее): **{rub(next(iter(results.values()))['one_time_rub'])} ₽**",
          f"- Регулярные в месяц (хостинг, поддержка, обновление данных): **{rub(next(iter(results.values()))['monthly_cost_rub'])} ₽**", "",
          f"## 3. Результат по сценариям (горизонт {inputs['horizon']['months']} мес.)", "",
          "| Показатель | " + " | ".join(n for _, n in SCENARIOS if _ in results) + " |",
          "|---|" + "---:|" * len(results)]
    def line(label, key, fmt=rub):
        L.append(f"| {label} | " + " | ".join(fmt(results[s][key]) for s, _ in SCENARIOS if s in results) + " |")
    line("Доля обращений, закрытых ботом, %", "deflection_pct", lambda x: f"{x:g}")
    line("Сэкономлено часов в год", "saved_hours_year")
    line("Экономия в год, ₽", "saving_year_rub")
    line("Чистый эффект в год (экономия − регулярные затраты), ₽", "net_year_rub")
    line("Срок окупаемости, мес.", "payback_months", lambda x: "не окупается" if x is None else str(x))
    line("NPV за горизонт, ₽", "npv_rub")
    line("ROI за горизонт, %", "roi_pct", lambda x: "—" if x is None else f"{x:.0f}")
    line("Стоимость обращения через бота, ₽", "cost_per_inquiry_bot", lambda x: f"{x:.1f}")
    L += ["", "## 4. Чувствительность: окупаемость (мес.) в зависимости от доли закрытых обращений", "",
          "| Доля закрытых, % | " + " | ".join(str(x) for x in range(10, 91, 10)) + " |",
          "|---|" + "---:|" * 9]
    sens = [project(inputs, d, rate)["payback_months"] for d in range(10, 91, 10)]
    L.append("| Срок окупаемости, мес. | " + " | ".join("—" if s is None else str(s) for s in sens) + " |")
    L += ["", "«—» — за горизонт расчёта не окупается.", "",
          "## 5. Допущения", "",
          "- Бот закрывает ту долю обращений, которая задана в сценарии; остальные обрабатываются вручную, как раньше.",
          f"- Выход на полную нагрузку за {inputs['bot']['launch_ramp_months']} мес. после запуска; охват аудитории {inputs['bot']['audience_covered_pct']}%.",
          f"- Ставка дисконтирования {inputs['horizon']['discount_rate_pct_per_year']}% годовых.",
          "- Время студентов-разработчиков оценено по ставке из inputs.json (альтернативная стоимость, реальных выплат нет).",
          "- Источники исходных данных указаны в inputs.json (поля source)."]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", default=str(HERE / "inputs.json"))
    ap.add_argument("--no-charts", action="store_true", help="не строить графики")
    ap.add_argument("--from-log", metavar="LOG_DB", help="взять долю закрытых ботом вопросов из журнала бота (сценарий «Факт»)")
    a = ap.parse_args()
    inputs = json.load(open(a.inputs, encoding="utf-8"))
    skip = {"bot.deflection_pct.pessimistic", "bot.deflection_pct.base", "bot.deflection_pct.optimistic"} if a.from_log else set()
    gaps = [m for m in missing(inputs) if m not in skip]
    if gaps:
        print("Не заполнено в inputs.json:\n  " + "\n  ".join(gaps))
        sys.exit(1)
    rate = hour_cost(inputs["staff"])
    rows = manual_cost(inputs["inquiries"], rate)
    d = inputs["bot"]["deflection_pct"]
    scen = {k: v for k, v in d.items() if v is not None}
    if a.from_log:
        fact, asked = deflection_from_log(a.from_log)
        scen = {"fact": fact}
        print(f"Факт из журнала: бот ответил на {fact:.0f}% из {asked} вопросов.")
    results = {k: project(inputs, scen[k], rate) for k, _ in SCENARIOS if k in scen}
    text = report(inputs, results, rate, rows)
    print(text)
    (HERE / "result.md").write_text(text, encoding="utf-8")
    with open(HERE / "result.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        keys = ["deflection_pct", "saved_hours_year", "saving_year_rub", "net_year_rub", "one_time_rub",
                "monthly_cost_rub", "payback_months", "npv_rub", "roi_pct"]
        w.writerow(["сценарий"] + keys)
        for s, r in results.items():
            w.writerow([s] + [r[k] for k in keys])
        w.writerow([])
        w.writerow(["сценарий", "месяц", "экономия_мес", "затраты_мес", "накопленный_эффект"])
        for s, r in results.items():
            for m, sv, c, cum in r["flow"]:
                w.writerow([s, m, round(sv), round(c), round(cum)])
    print(f"\nСохранено: {HERE / 'result.md'}, {HERE / 'result.csv'}")
    if not a.no_charts:
        try:
            import charts
        except ImportError:
            print("Графики не построены: установите matplotlib (pip install matplotlib)")
            return
        for p in charts.build_all(results, rows, inputs, rate, project, HERE / "charts"):
            print("График:", p)


if __name__ == "__main__":
    main()
