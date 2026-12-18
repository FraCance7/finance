from datetime import date
from pathlib import Path
import sqlite3
import unittest

from investment_plan import (
    comparison_rows, ensure_excel_investment_plan, forecast_from_actual,
    load_investment_actuals, load_investment_plan, save_investment_actual,
)


class InvestmentPlanTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(Path("data/app_schema.sql").read_text(encoding="utf-8"))
        ensure_excel_investment_plan(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_excel_balances_and_original_target(self):
        actuals = load_investment_actuals(self.conn)
        self.assertEqual(list(actuals), [f"{year}-01-01" for year in range(2021, 2027)])
        self.assertEqual([sum(row["values"].values()) for row in actuals.values()],
                         [10000, 10680, 8360, 11988, 29350, 40118])
        plan = load_investment_plan(self.conn)
        self.assertAlmostEqual(plan["targets"]["2027-01-01"]["PAC Edo"], 10474.76)
        self.assertAlmostEqual(plan["targets"]["2027-01-01"]["Investment"], 43051.50)
        self.assertAlmostEqual(sum(plan["targets"]["2027-01-01"].values()), 53526.26)
        self.assertNotIn("2025-01-01", plan["targets"])

    def test_corrections_and_reimports_preserve_plan_and_history(self):
        plan = load_investment_plan(self.conn)
        save_investment_actual(self.conn, "2026-01-01", {"PAC Edo": 9000, "Investment": 32000})
        save_investment_actual(self.conn, "2027-01-01", {"PAC Edo": 10000, "Investment": 40000},
                               today=date(2027, 1, 1))
        ensure_excel_investment_plan(self.conn, 2050)
        self.assertEqual(plan, load_investment_plan(self.conn))
        actuals = load_investment_actuals(self.conn)
        self.assertEqual(sum(actuals["2026-01-01"]["values"].values()), 41000)
        self.assertEqual(sum(actuals["2025-01-01"]["values"].values()), 29350)
        row = next(row for row in comparison_rows(plan["targets"], actuals, {}) if row["Date"] == "2027-01-01")
        self.assertAlmostEqual(row["Actual gap"], -3526.26)
        self.assertAlmostEqual(row["Actual gap %"], -3526.26 / 53526.26 * 100)

    def test_forecast_does_not_change_actuals_or_plan(self):
        plan = load_investment_plan(self.conn)
        actuals = load_investment_actuals(self.conn)
        forecast = forecast_from_actual("2026-01-01", actuals["2026-01-01"]["values"], plan["assumptions"], 2038)
        self.assertEqual(forecast, plan["targets"])
        alternative = {bucket: {"rate": 0, "contribution": 0} for bucket in plan["assumptions"]}
        revised = forecast_from_actual("2026-01-01", actuals["2026-01-01"]["values"], alternative, 2038)
        self.assertEqual(sum(revised["2027-01-01"].values()), 40118)
        self.assertEqual(load_investment_plan(self.conn), plan)
        self.assertEqual(load_investment_actuals(self.conn), actuals)

    def test_planned_contribution_is_not_actual_and_dates_are_exact(self):
        values = {"PAC Edo": 10000, "Investment": 33000}
        save_investment_actual(self.conn, "2026-12-18", values, today=date(2026, 12, 18))
        assumptions = {bucket: {"rate": 0, "contribution": 0} for bucket in values}
        forecast = forecast_from_actual("2026-12-18", values, assumptions, 2027,
                                        {"PAC Edo": 0, "Investment": 7000})
        rows = {row["Date"]: row for row in comparison_rows(
            load_investment_plan(self.conn)["targets"], load_investment_actuals(self.conn), forecast
        )}
        self.assertEqual(rows["2026-12-18"]["Actual"], 43000)
        self.assertIsNone(rows["2026-12-18"]["Actual gap"])
        self.assertIsNone(rows["2027-01-01"]["Actual"])
        self.assertEqual(rows["2027-01-01"]["Updated forecast"], 50000)

    def test_partial_year_growth_and_missing_history_target(self):
        assumptions = {"Investment": {"rate": 0.07, "contribution": 1000}}
        forecast = forecast_from_actual("2024-07-01", {"Investment": 10000}, assumptions, 2026)
        expected = 10000 * 1.07 ** (184 / 366) + 1000 * (184 / 366)
        self.assertAlmostEqual(forecast["2025-01-01"]["Investment"], expected)
        self.assertAlmostEqual(forecast["2026-01-01"]["Investment"], expected * 1.07 + 1000)
        rows = comparison_rows(load_investment_plan(self.conn)["targets"], load_investment_actuals(self.conn), {})
        self.assertIsNone(rows[0]["Original plan"])
        self.assertIsNone(rows[0]["Actual gap"])

    def test_invalid_actuals_are_rejected_without_writes(self):
        before = load_investment_actuals(self.conn)
        for values in ({"PAC Edo": 1}, {"PAC Edo": -1, "Investment": 1},
                       {"PAC Edo": float("nan"), "Investment": 1}):
            with self.assertRaises(ValueError):
                save_investment_actual(self.conn, "2026-01-01", values)
        with self.assertRaises(ValueError):
            save_investment_actual(self.conn, "2027-01-01", {"PAC Edo": 1, "Investment": 1},
                                   today=date(2026, 12, 18))
        self.assertEqual(load_investment_actuals(self.conn), before)


if __name__ == "__main__":
    unittest.main()
