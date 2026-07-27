# data/

This folder holds personal financial data and is excluded from git (see
`../.gitignore`), except for the schema template below.

## The database

- `app.db` - a single SQLite database backing the whole app: portfolio funds,
  trade history, NAV backfill history, budget (income/expenses/savings
  buckets), liquidity history, mortgage settings, and projection settings.
  **Not tracked by git** - this is where all your real data lives.

  Created automatically on first run from `app_schema.sql` (the committed
  table structure - no personal data in it). Nothing to copy or configure by
  hand: add funds and record trades from the Add Investment / Search New
  Investment pages, and fill in your real numbers via the Budget page's
  editable tables and the Net Worth page's settings forms.

  When `TURSO_DATABASE_URL` / `TURSO_AUTH_TOKEN` are set in `.streamlit/secrets.toml`
  (or the deployed app's secrets), the app connects to that Turso database
  instead of this local file - see `get_db()` in `functions.py`.

## Superseded files

- `portfolio_config.json` (repo root) and `acquisti_shares_new.csv` - the old
  JSON/CSV storage this app used before everything moved into `app.db`. Kept
  around locally as a backup only; the app no longer reads them.
