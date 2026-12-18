import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import functions as app


class ThirteenthMonthTests(unittest.TestCase):
    def test_individual_receipts_and_year_rollover(self):
        config = {"income": {
            "Person A": {"amount": 2000, "counts_13th": True},
            "Person B": {"amount": 1500, "counts_13th": True},
            "Other": {"amount": 500, "counts_13th": False},
        }}
        self.assertEqual(app.pending_thirteenth_month_income(config, 2026), 3500)
        config["income"]["Person A"]["thirteenth_in_liquidity_year"] = 2026
        self.assertEqual(app.pending_thirteenth_month_income(config, 2026), 1500)
        config["income"]["Person B"]["thirteenth_in_liquidity_year"] = 2026
        self.assertEqual(app.pending_thirteenth_month_income(config, 2026), 0)
        self.assertEqual(app.thirteenth_month_base(config), 3500)
        self.assertEqual(app.pending_thirteenth_month_income(config, 2027), 3500)

    def test_migration_and_save_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "test.db")
            with sqlite3.connect(path) as conn:
                conn.execute("CREATE TABLE income_sources (name TEXT PRIMARY KEY, amount REAL NOT NULL, counts_13th INTEGER NOT NULL DEFAULT 1)")
                conn.execute("INSERT INTO income_sources VALUES ('Person A', 2000, 1)")
            conn.close()
            with patch.object(app.st, "secrets", {}):
                for included_year in (2026, None):
                    conn = app.get_db(path)
                    try:
                        config = app.load_budget_config(conn)
                        if included_year == 2026:
                            self.assertIsNone(config["income"]["Person A"]["thirteenth_in_liquidity_year"])
                        else:
                            self.assertEqual(config["income"]["Person A"]["thirteenth_in_liquidity_year"], 2026)
                        config["income"]["Person A"]["thirteenth_in_liquidity_year"] = included_year
                        app.save_budget_config(conn, config)
                        self.assertEqual(app.load_budget_config(conn), config)
                    finally:
                        conn.close()


if __name__ == "__main__":
    unittest.main()
