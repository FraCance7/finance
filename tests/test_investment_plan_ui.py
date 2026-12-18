import unittest

from streamlit.testing.v1 import AppTest


SCRIPT = '''
import sqlite3
from pathlib import Path
import streamlit as st
from functions import inject_stat_card_css
from investment_plan_ui import render_investment_plan

if "test_connection" not in st.session_state:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript(Path("data/app_schema.sql").read_text(encoding="utf-8"))
    st.session_state.test_connection = conn
inject_stat_card_css()
render_investment_plan(st.session_state.test_connection, None, st.session_state.get("test_budget"))
'''


class InvestmentPlanUITests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_string(SCRIPT, default_timeout=60).run()
        self.assertEqual(list(self.app.exception), [])

    def tearDown(self):
        self.app.session_state["test_connection"].close()

    def test_comparison_renders_and_forecast_is_independent(self):
        table = self.app.dataframe[-1].value
        row = table.loc[table["Date"].dt.year == 2027].iloc[0]
        self.assertAlmostEqual(row["Original plan"], 53526.26)
        self.assertAlmostEqual(row["Updated forecast"], 53526.26)
        self.assertTrue(table.loc[table["Date"].dt.year == 2027, "Actual"].isna().all())
        next(field for field in self.app.number_input if field.key and field.key.startswith("forecast_contribution_Investment_")).set_value(0).run()
        self.assertEqual(list(self.app.exception), [])
        table = self.app.dataframe[-1].value
        row = table.loc[table["Date"].dt.year == 2027].iloc[0]
        self.assertAlmostEqual(row["Original plan"], 53526.26)
        self.assertAlmostEqual(row["Updated forecast"], 44126.26)

    def test_edit_actual_preserves_plan_and_prior_years(self):
        self.app.selectbox(key="investment_actual_to_edit").select("2026-01-01").run()
        next(field for field in self.app.number_input if field.label == "Investment capital (€)").set_value(32000)
        next(button for button in self.app.button if button.label == "Save actual capital").click().run()
        self.assertEqual(list(self.app.exception), [])
        table = self.app.dataframe[-1].value
        actual = table.loc[table["Date"].dt.year == 2026].iloc[0]
        self.assertEqual(actual["Actual"], 40668)
        self.assertEqual(actual["Original plan"], 40118)
        self.assertEqual(actual["Actual gap"], 550)
        self.assertEqual(table.loc[table["Date"].dt.year == 2025, "Actual"].iloc[0], 29350)

    def test_new_actual_requires_both_values_and_bucket_view_works(self):
        next(button for button in self.app.button if button.label == "Save actual capital").click().run()
        self.assertEqual(len(self.app.error), 1)
        self.app.radio[0].set_value("PAC Edo").run()
        self.assertEqual(list(self.app.exception), [])
        table = self.app.dataframe[-1].value
        self.assertAlmostEqual(table.loc[table["Date"].dt.year == 2027, "Original plan"].iloc[0], 10474.76)

    def test_budget_changes_only_updated_forecast(self):
        self.app.session_state["test_budget"] = {
            "income": {}, "fixed_expenses": {},
            "savings_buckets": {"Investimento": {
                "monthly_rate": 1000, "invested": True, "is_residual": False,
                "bonus_income_pct": 0, "round_annual_to": None,
            }},
        }
        self.app.run()
        self.app.selectbox(key="forecast_source_Investment").select("Investimento").run()
        self.assertEqual(list(self.app.exception), [])
        table = self.app.dataframe[-1].value
        row = table.loc[table["Date"].dt.year == 2027].iloc[0]
        self.assertAlmostEqual(row["Original plan"], 53526.26)
        self.assertAlmostEqual(row["Updated forecast"], 56126.26)


if __name__ == "__main__":
    unittest.main()
