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

1. `cp portfolio_config.example.py portfolio_config.py` and fill in your real
   fund names, Yahoo tickers and ISINs.
2. `cp data/acquisti_shares_new.example.csv data/acquisti_shares_new.csv` and fill
   in your real trade history. See `data/README.md` for the format.

Both `portfolio_config.py` and everything under `data/` (except the example
templates) are gitignored, so this information stays local.

## Run

```
streamlit run app.py
```
