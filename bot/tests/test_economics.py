import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "economics"))
import calc

INPUTS = {
    "inquiries": {"channels": [{"name": "A", "per_year": 6000, "minutes_each": 10}], "source": "t"},
    "staff": {"salary_per_month_rub": 100000, "payroll_tax_pct": 30, "overhead_pct": 0, "working_hours_per_month": 160},
    "bot": {"deflection_pct": {"pessimistic": 30, "base": 50, "optimistic": 70}, "audience_covered_pct": 100, "launch_ramp_months": 1},
    "costs": {"development_hours": 100, "developer_rate_rub_per_hour": 1000, "hosting_rub_per_month": 0,
              "support_hours_per_month": 0, "support_rate_rub_per_hour": 0, "data_update_hours_per_year": 0, "other_one_time_rub": 0},
    "horizon": {"months": 12, "discount_rate_pct_per_year": 0},
}


def test_inputs_filled_and_gaps_detected():
    filled = json.load(open(Path(calc.HERE) / "inputs.json", encoding="utf-8"))
    assert calc.missing(filled) == []
    gap = copy.deepcopy(filled)
    gap["staff"]["salary_per_month_rub"] = None
    assert calc.missing(gap) == ["staff.salary_per_month_rub"]
    assert calc.hour_cost(INPUTS["staff"]) == 100000 * 1.3 / 160


def test_savings_and_payback():
    rate = calc.hour_cost(INPUTS["staff"])
    r = calc.project(INPUTS, 50, rate)
    yearly = 6000 * 10 / 60 * rate
    assert abs(r["saving_year_rub"] - yearly * 0.5) < 1e-6
    assert r["one_time_rub"] == 100000
    # экономия за год 0.5 * 812 500 = 406 250; окупается на 3-м месяце (33 854 в мес. × 3 > 100 000)
    assert r["payback_months"] == 3
    assert r["npv_rub"] > 0


def test_no_savings_never_pays_back():
    inp = copy.deepcopy(INPUTS)
    r = calc.project(inp, 0, calc.hour_cost(inp["staff"]))
    assert r["payback_months"] is None


def test_charts_are_built(tmp_path):
    import pytest
    pytest.importorskip("matplotlib")
    import charts
    rate = calc.hour_cost(INPUTS["staff"])
    results = {k: calc.project(INPUTS, v, rate) for k, v in INPUTS["bot"]["deflection_pct"].items()}
    rows = calc.manual_cost(INPUTS["inquiries"], rate)
    files = charts.build_all(results, rows, INPUTS, rate, calc.project, tmp_path)
    assert len(files) == 4 and all(f.stat().st_size > 5000 for f in files)


def test_hand_calculation_matches():
    """Ручной расчёт: 6000 обращений × 10 мин × 812,5 ₽/ч = 812 500 ₽ в год; 50% закрыто → 406 250 ₽; разово 100 000 ₽."""
    rate = calc.hour_cost(INPUTS["staff"])
    assert abs(rate - 812.5) < 1e-9
    r = calc.project(INPUTS, 50, rate)
    assert abs(r["yearly_manual_rub"] - 812500) < 1e-6
    assert abs(r["npv_rub"] - (406250 - 100000)) < 1e-6   # ставка 0%, горизонт 12 мес., затрат на поддержку нет
    assert abs(r["saved_hours_year"] - 500) < 1e-9
    last_cum = r["flow"][-1][3]
    assert abs(last_cum - 306250) < 1e-6


import crm_stats  # noqa: E402


def fake_crm(rows, page=2):
    sent = []

    def api(method, params):
        sent.append((method, params))
        if method == "crm.lead.list":
            start = params.get("start", 0)
            data = {"result": rows[start:start + page]}
            if start + page < len(rows):
                data["next"] = start + page
            return data
        if method == "crm.status.list":
            if params["filter"]["ENTITY_ID"] == "SOURCE":
                return {"result": [{"STATUS_ID": "CALL", "NAME": "Звонок"}, {"STATUS_ID": "EMAIL", "NAME": "E-mail"},
                                   {"STATUS_ID": "3|TELEGRAM", "NAME": "Открытая линия — Telegram"},
                                   {"STATUS_ID": "WEB", "NAME": "Веб-сайт"}]}
            return {"result": [{"STATUS_ID": "NEW", "NAME": "Новый"}]}
        raise AssertionError(method)
    api.sent = sent
    return api


def lead(i, src, date="2026-03-05T10:00:00+03:00"):
    # лишние поля (как будто портал вернул их) не должны попасть в выборку
    return {"ID": str(i), "DATE_CREATE": date, "SOURCE_ID": src, "STATUS_ID": "NEW", "NAME": "Иван", "PHONE": [1]}


def test_crm_stats_requests_no_personal_fields_and_aggregates(tmp_path):
    rows = [lead(1, "CALL"), lead(2, "CALL"), lead(3, "EMAIL"), lead(4, "3|TELEGRAM", "2026-04-01T09:00:00+03:00"),
            lead(5, "WEB")]
    api = fake_crm(rows)
    got = crm_stats.leads("2026-01-01", "2027-01-01", api)
    assert all(set(r) == {"ID", "DATE_CREATE", "SOURCE_ID", "STATUS_ID"} for r in got)
    assert set(api.sent[0][1]["select"]) == {"ID", "DATE_CREATE", "SOURCE_ID", "STATUS_ID"}
    s = crm_stats.summarize(got, crm_stats.names("SOURCE", api), crm_stats.names("STATUS", api), "2026-01-01", "2027-01-01")
    assert s["total"] == 5 and s["by_month"] == {"2026-03": 4, "2026-04": 1}
    assert s["by_channel"] == {"Телефон": 2, "Электронная почта": 1, "Соцсети и мессенджеры": 1, crm_stats.OTHER: 1}
    assert "Иван" not in json.dumps(s, ensure_ascii=False)

    tpl = tmp_path / "inputs.json"
    tpl.write_text((Path(calc.HERE) / "inputs.json").read_text(encoding="utf-8"), encoding="utf-8")
    empty = crm_stats.write_inputs(s, tpl)
    ch = {c["name"]: c["per_year"] for c in json.load(open(tpl, encoding="utf-8"))["inquiries"]["channels"]}
    assert ch["Телефон"] == 2 and ch["Личный приём"] == 0 and empty == ["Личный приём"]


def test_crm_stats_from_manual_export_reads_only_service_columns(tmp_path):
    csv_file = tmp_path / "leads.csv"
    csv_file.write_bytes(("ID;Название лида;Имя;Телефон;Дата создания;Источник;Стадия\n"
                          "1;Звонок;Иван;+79990000000;05.03.2026 10:00:00;Звонок;Новый\n"
                          "2;Письмо;Мария;;06.03.2026 11:00:00;E-mail;В работе\n"
                          "3;Чат;Пётр;;01.04.2026 09:00:00;Открытая линия — Telegram;Новый\n").encode("cp1251"))
    rows = crm_stats.leads_from_file(csv_file)
    assert all(set(r) == {"ID", "DATE_CREATE", "SOURCE_ID", "STATUS_ID"} for r in rows)
    s = crm_stats.summarize(rows, {}, {}, "2026-03-01", "2026-05-01")
    assert s["by_month"] == {"2026-03": 2, "2026-04": 1}
    assert s["by_channel"] == {"Телефон": 1, "Электронная почта": 1, "Соцсети и мессенджеры": 1}
    dump = json.dumps(s, ensure_ascii=False)
    assert "Иван" not in dump and "7999" not in dump

    xls = tmp_path / "leads.xls"  # «Экспорт в Excel» из Битрикс24 — HTML-таблица
    xls.write_text("<html><body><table><tr><th>ID</th><th>Имя</th><th>Дата создания</th><th>Источник</th>"
                   "<th>Стадия</th></tr><tr><td>7</td><td>Иван</td><td>2026-03-05 10:00</td><td>Звонок</td>"
                   "<td>Новый</td></tr></table></body></html>", encoding="utf-8")
    assert crm_stats.leads_from_file(xls) == [{"ID": "1", "DATE_CREATE": "2026-03-05", "SOURCE_ID": "Звонок",
                                               "STATUS_ID": "Новый"}]
