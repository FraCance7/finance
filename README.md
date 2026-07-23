# Portfolio Tracker

A Streamlit app that tracks fund/ETF holdings over time using Yahoo Finance data
plus optional local NAV history CSVs, and shows current value, gain/loss and
per-fund charts.

## Setup

```
pip install -r requirements.txt
```

This repo does not include personal portfolio data (which funds/ETFs, quantities,
or values). Before running, create your own local copies:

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

- **Portfolio Tracker** (main) - global and per-fund performance, current value, gain/loss.
- **Add Investment** - record a purchase of a fund already in your portfolio: enter
  the amount invested in EUR and the date, and shares are computed automatically
  from the NAV on that date.
- **Search New Investment** - look up a new ISIN or fund name via Yahoo Finance,
  review its price history, and optionally add it to your portfolio with an
  initial investment (amount in EUR + date), the same way as Add Investment.
