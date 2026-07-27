# data/

This folder holds personal portfolio data and is excluded from git (see `../.gitignore`),
except for the templates below.

## Required file

- `acquisti_shares_new.csv` - your real trade history, **not tracked by git**.
  Copy `acquisti_shares_new.example.csv` to `acquisti_shares_new.csv` and fill in your
  own trades. Format: `purchase_date;ISIN;shares`, dates as `DD/MM/YYYY`, decimal comma,
  negative shares for sales.

## Optional files

- `<ISIN>_history.csv` and `<ISIN>.csv` - cached NAV price history per fund, used to
  backfill dates before Yahoo Finance coverage (see `merge_csv_history` in `functions.py`).
  Not required for funds that only have trades after Yahoo's coverage starts.

## Budget & Net Worth database

- `budget.db` - SQLite database backing the Budget and Net Worth pages (income,
  expenses, savings buckets, spending log, liquidity history, mortgage and
  projection settings). **Not tracked by git.** Created automatically on first
  use from `budget_schema.sql` (the committed table structure - no personal
  data). Fill in your real numbers via the "Edit settings" forms on those pages.
