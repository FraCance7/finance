# Portfolio Tracker

A Streamlit app that tracks fund/ETF holdings over time using Yahoo Finance data
plus optional local NAV history CSVs, and shows current value, gain/loss and
per-fund charts.

## Setup

```
pip install -r requirements.txt
```

Fund holdings and trade history are kept outside the repository. The original
investment-plan snapshot supplied for Net Worth is included in `investment_plan.py`.
Before running, create your own local copies:

1. `cp portfolio_config.example.json portfolio_config.json` and fill in your real
   fund names, Yahoo tickers and ISINs (or add funds from the app itself, see below).
2. `cp data/acquisti_shares_new.example.csv data/acquisti_shares_new.csv` and fill
   in your real trade history. See `data/README.md` for the format.

Both `portfolio_config.json` and everything under `data/` (except the example
templates) are gitignored, so this information stays local.

## Run

```
streamlit run app.py
```

## Pages

- **Net Worth** - total net worth, mortgage, and investment plan versus actual capital.
  The original Excel plan and six confirmed opening balances (1 January 2021–2026)
  are imported once on first use. The saved plan grows the 2026 balance at 7%, then
  adds annual contributions of €1,200 for PAC Edo and €9,400 for Investment. Targets
  start in 2026; older observations have no invented historical targets.
  Record or correct dated actual capital independently, and compare the total or
  either bucket using the chart, date selector, difference columns, and CSV export.
  Actual capital means investment value including gains/losses before tax, excluding
  liquidity and home equity. The updated forecast starts from the latest observation;
  its controls are temporary previews and can use annual contributions from current
  Budget buckets or the original Excel assumptions. For a partial first year, growth is prorated
  and remaining contributions can be entered explicitly. Changing actuals, Budget,
  or forecast controls never rewrites the original plan.
- **Portfolio Tracker** (main) - global and per-fund performance, current value, gain/loss.
- **Add Investment** - record a purchase of a fund already in your portfolio: enter
  the amount invested in EUR and the date, and shares are computed automatically
  from the NAV on that date.
- **Search New Investment** - look up a new ISIN or fund name via Yahoo Finance,
  review its price history, and optionally add it to your portfolio with an
  initial investment (amount in EUR + date), the same way as Add Investment.
