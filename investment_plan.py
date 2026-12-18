"""Saved investment targets, confirmed balances, and independent forecasts."""

from datetime import date
import math


EXCEL_PLAN_ID = "original_excel_2026"
EXCEL_BUCKETS = {"PAC Edo": (0.07, 1200.0), "Investment": (0.07, 9400.0)}
# User-confirmed: each Excel year is the balance on 1 January of that year.
# Blank PAC Edo cells before 2024 contribute zero to the supplied total.
EXCEL_ACTUALS = {
    2021: (0.0, 10000.0),
    2022: (0.0, 10680.0),
    2023: (0.0, 8360.0),
    2024: (2100.0, 9888.0),
    2025: (3250.0, 26100.0),
    2026: (8668.0, 31450.0),
}


def ensure_excel_investment_plan(conn, end_year=2038):
    """Import once; never rebuild saved targets or overwrite corrected actuals."""
    with conn:
        if conn.execute("SELECT id FROM investment_plans WHERE id = ?", (EXCEL_PLAN_ID,)).fetchone():
            return
        conn.execute(
            "INSERT INTO investment_plans (id, name, created_on, source) VALUES (?, ?, ?, ?)",
            (EXCEL_PLAN_ID, "Original Excel plan", date.today().isoformat(),
             "Excel screenshot; all balances dated 1 January. Targets start from the confirmed 2026 balance. "
             "7% yearly return; contributions added after growth. Earlier blank PAC Edo cells treated as zero."),
        )
        for index, (bucket, (rate, contribution)) in enumerate(EXCEL_BUCKETS.items()):
            conn.execute(
                "INSERT INTO investment_plan_buckets VALUES (?, ?, ?, ?)",
                (EXCEL_PLAN_ID, bucket, rate, contribution),
            )
            capital = EXCEL_ACTUALS[2026][index]
            for year in range(2026, max(2038, end_year) + 1):
                conn.execute(
                    "INSERT INTO investment_plan_targets VALUES (?, ?, ?, ?)",
                    (EXCEL_PLAN_ID, f"{year}-01-01", bucket, capital),
                )
                capital = capital * (1 + rate) + contribution
            for year, values in EXCEL_ACTUALS.items():
                conn.execute(
                    "INSERT INTO investment_actuals (as_of_date, bucket, capital, note) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(as_of_date, bucket) DO NOTHING",
                    (f"{year}-01-01", bucket, values[index], "Confirmed Excel opening balance"),
                )


def load_investment_plan(conn):
    plan = conn.execute(
        "SELECT name, source FROM investment_plans WHERE id = ?", (EXCEL_PLAN_ID,)
    ).fetchone()
    assumptions = {
        bucket: {"rate": rate, "contribution": contribution}
        for bucket, rate, contribution in conn.execute(
            "SELECT bucket, annual_return, annual_contribution FROM investment_plan_buckets "
            "WHERE plan_id = ? ORDER BY bucket", (EXCEL_PLAN_ID,)
        ).fetchall()
    }
    targets = {}
    for target_date, bucket, capital in conn.execute(
        "SELECT target_date, bucket, capital FROM investment_plan_targets WHERE plan_id = ? ORDER BY target_date",
        (EXCEL_PLAN_ID,),
    ).fetchall():
        targets.setdefault(target_date, {})[bucket] = capital
    return {"name": plan[0], "source": plan[1], "assumptions": assumptions, "targets": targets}


def load_investment_actuals(conn):
    actuals = {}
    for as_of, bucket, capital, note in conn.execute(
        "SELECT as_of_date, bucket, capital, note FROM investment_actuals ORDER BY as_of_date"
    ).fetchall():
        snapshot = actuals.setdefault(as_of, {"values": {}, "note": note})
        snapshot["values"][bucket] = capital
    return actuals


def save_investment_actual(conn, as_of, values, note="", today=None):
    """Save a complete dated observation, never changing the original plan."""
    as_of = date.fromisoformat(str(as_of))
    if as_of > (today or date.today()):
        raise ValueError("Future balances belong in the forecast, not recorded actuals.")
    if set(values) != set(EXCEL_BUCKETS):
        raise ValueError("Enter both PAC Edo and Investment, using zero if a bucket is empty.")
    if any(not math.isfinite(value) or value < 0 for value in values.values()):
        raise ValueError("Capital must be a finite, non-negative amount.")
    with conn:
        for bucket, capital in values.items():
            conn.execute(
                "INSERT INTO investment_actuals (as_of_date, bucket, capital, note) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(as_of_date, bucket) DO UPDATE SET capital=excluded.capital, note=excluded.note",
                (as_of.isoformat(), bucket, capital, note),
            )


def forecast_from_actual(as_of, values, assumptions, end_year, first_contributions=None):
    """Forecast January milestones; prorate growth for the first partial year.

    Contributions arrive at period end. The first period's remaining contributions
    can be entered explicitly; otherwise the annual contribution is prorated.
    """
    start = date.fromisoformat(str(as_of))
    next_january = date(start.year + 1, 1, 1)
    fraction = (next_january - start).days / (next_january - date(start.year, 1, 1)).days
    capital = dict(values)
    result = {start.isoformat(): dict(capital)}
    for year in range(start.year + 1, end_year + 1):
        for bucket, settings in assumptions.items():
            if year == start.year + 1:
                contribution = (first_contributions[bucket] if first_contributions is not None
                                else settings["contribution"] * fraction)
                growth_period = fraction
            else:
                contribution = settings["contribution"]
                growth_period = 1
            capital[bucket] = capital[bucket] * (1 + settings["rate"]) ** growth_period + contribution
        result[f"{year}-01-01"] = dict(capital)
    return result


def comparison_rows(targets, actuals, forecast, bucket=None):
    """Only compare observations with targets for the exact same date."""
    def amount(values):
        if values is None:
            return None
        return values[bucket] if bucket else sum(values.values())

    rows = []
    for as_of in sorted(set(targets) | set(actuals) | set(forecast)):
        planned = amount(targets.get(as_of))
        actual = amount(actuals[as_of]["values"]) if as_of in actuals else None
        estimated = amount(forecast.get(as_of))
        gap = actual - planned if actual is not None and planned is not None else None
        rows.append({
            "Date": as_of, "Original plan": planned, "Actual": actual,
            "Actual gap": gap, "Actual gap %": gap / planned * 100 if gap is not None and planned else None,
            "Updated forecast": estimated,
            "Forecast gap": estimated - planned if estimated is not None and planned is not None else None,
        })
    return rows
