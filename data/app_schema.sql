-- Schema for the app's single database (gitignored - this file is the committed
-- structure, the resulting database is personal data). Bootstrapped automatically
-- by get_db() in functions.py the first time any page runs, whether that's a
-- local data/app.db file or a remote Turso database.

-- Portfolio: which funds/ETFs are tracked, and the trade history against them.
CREATE TABLE IF NOT EXISTS portfolio_funds (
    name TEXT PRIMARY KEY,
    ticker TEXT NOT NULL,
    isin TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_date TEXT NOT NULL,                 -- ISO 'YYYY-MM-DD'
    isin TEXT NOT NULL,
    shares REAL NOT NULL                         -- negative shares represent a sale
);

-- Pre-2023 NAV backfill for funds not fully covered by Yahoo Finance history.
CREATE TABLE IF NOT EXISTS fund_nav_history (
    isin TEXT NOT NULL,
    date TEXT NOT NULL,                          -- ISO 'YYYY-MM-DD'
    close REAL NOT NULL,
    PRIMARY KEY (isin, date)
);

-- Flat name->amount tables. Income rows include one-off bonuses (just another
-- named row); expense rows include discretionary "fun money" (ditto) - both
-- are edited as single flat tables on the Budget page, not split structurally.
CREATE TABLE IF NOT EXISTS income_sources (
    name TEXT PRIMARY KEY,
    amount REAL NOT NULL,
    counts_13th INTEGER NOT NULL DEFAULT 1,      -- counts toward the 13th-month salary base for bucket top-ups
    thirteenth_in_liquidity_year INTEGER        -- year whose 13th-month salary is already in liquidity
);

CREATE TABLE IF NOT EXISTS fixed_expenses (
    category TEXT PRIMARY KEY,
    amount REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS savings_buckets (
    name TEXT PRIMARY KEY,
    monthly_rate REAL,                          -- NULL for the residual bucket
    is_residual INTEGER NOT NULL DEFAULT 0,
    round_annual_to REAL,
    bonus_income_pct REAL NOT NULL DEFAULT 0,
    invested INTEGER NOT NULL DEFAULT 0,         -- feeds the growth projection
    used_ytd REAL NOT NULL DEFAULT 0             -- manually entered, feeds the yearly cash-flow projection
);

CREATE TABLE IF NOT EXISTS budget_settings (
    key TEXT PRIMARY KEY,
    value REAL
);

CREATE TABLE IF NOT EXISTS budget_spending_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,                          -- ISO 'YYYY-MM-DD'
    bucket TEXT NOT NULL,
    amount REAL NOT NULL,
    note TEXT
);

CREATE TABLE IF NOT EXISTS liquidity_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    account TEXT NOT NULL,
    balance REAL NOT NULL,
    is_deleted INTEGER NOT NULL DEFAULT 0       -- dated removal; balance is zero, earlier history remains
);

CREATE TABLE IF NOT EXISTS mortgage_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),       -- single settings row
    house_base_price REAL,
    house_base_index REAL,
    house_current_index REAL,
    loan_principal REAL,
    loan_start_date TEXT,
    loan_term_years INTEGER,
    loan_annual_rate REAL
);

CREATE TABLE IF NOT EXISTS projection_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),       -- single settings row
    expected_return_rate REAL,
    projection_end_year INTEGER,
    edo_fund_name TEXT,
    child_birth_year INTEGER
);

CREATE TABLE IF NOT EXISTS projection_baselines (
    bucket TEXT PRIMARY KEY,
    capital REAL NOT NULL,
    as_of_year INTEGER NOT NULL
);

-- Frozen investment plans are independent of dated actuals and forecast previews.
CREATE TABLE IF NOT EXISTS investment_plans (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_on TEXT NOT NULL,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS investment_plan_buckets (
    plan_id TEXT NOT NULL,
    bucket TEXT NOT NULL,
    annual_return REAL NOT NULL,
    annual_contribution REAL NOT NULL,
    PRIMARY KEY (plan_id, bucket)
);

CREATE TABLE IF NOT EXISTS investment_plan_targets (
    plan_id TEXT NOT NULL,
    target_date TEXT NOT NULL,
    bucket TEXT NOT NULL,
    capital REAL NOT NULL,
    PRIMARY KEY (plan_id, target_date, bucket)
);

CREATE TABLE IF NOT EXISTS investment_actuals (
    as_of_date TEXT NOT NULL,
    bucket TEXT NOT NULL,
    capital REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (as_of_date, bucket)
);
