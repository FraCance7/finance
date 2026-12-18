import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import functions as app


class LiquidityTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(Path("data/app_schema.sql").read_text(encoding="utf-8"))
        app.append_liquidity_balance(self.conn, "2026-01-01", "Bank", 100)
        app.append_liquidity_balance(self.conn, "2026-01-01", "Cash", 20)

    def tearDown(self):
        self.conn.close()

    def test_removal_preserves_history_and_updates_totals(self):
        app.save_liquidity_balances(self.conn, "2026-01-02", {"Bank": 110}, ["Bank", "Cash"])
        history = app.load_liquidity_history(self.conn)
        self.assertEqual(app.latest_balances(history, "2026-01-02"), {"Bank": 110})
        self.assertEqual(app.latest_balances(history, "2026-01-01"), {"Bank": 100, "Cash": 20})
        self.assertEqual(app.total_liquidity(history, "2026-01-02"), 110)
        series = app.build_liquidity_timeseries(history, "2026-01-01", "2026-01-03")
        self.assertEqual(series["Totale"].tolist(), [120, 110, 110])

    def test_remove_all_and_readd_same_day(self):
        app.save_liquidity_balances(self.conn, "2026-01-02", {}, ["Bank", "Cash"])
        self.assertEqual(app.latest_balances(app.load_liquidity_history(self.conn)), {})
        app.save_liquidity_balances(self.conn, "2026-01-02", {"Cash": 0}, [])
        self.assertEqual(app.latest_balances(app.load_liquidity_history(self.conn)), {"Cash": 0})

    def test_rename_removes_old_account(self):
        app.save_liquidity_balances(self.conn, "2026-01-02", {"New Bank": 100, "Cash": 20}, ["Bank", "Cash"])
        self.assertEqual(
            app.latest_balances(app.load_liquidity_history(self.conn)),
            {"New Bank": 100, "Cash": 20},
        )

    def test_existing_database_migration_is_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "test.db")
            with sqlite3.connect(path) as conn:
                conn.execute("CREATE TABLE liquidity_history (id INTEGER PRIMARY KEY, date TEXT NOT NULL, account TEXT NOT NULL, balance REAL NOT NULL)")
                conn.execute("INSERT INTO liquidity_history VALUES (1, '2026-01-01', 'Bank', 100)")
            conn.close()
            with patch.object(app.st, "secrets", {}):
                for _ in range(2):
                    conn = app.get_db(path)
                    try:
                        self.assertEqual(app.latest_balances(app.load_liquidity_history(conn)), {"Bank": 100})
                        self.assertEqual(conn.execute("SELECT is_deleted FROM liquidity_history").fetchone(), (0,))
                    finally:
                        conn.close()


if __name__ == "__main__":
    unittest.main()
