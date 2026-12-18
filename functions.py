import base64
import html
import math
import numbers
import sqlite3
import time
import requests
import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta
import altair as alt
import matplotlib.pyplot as plt


# ----------------------
# 0. Portfolio config (fund/ISIN mapping) - read/write, not import-cached
# ----------------------
def load_portfolio(conn):
    """Fund name -> {ticker, isin} mapping, backed by the portfolio_funds table."""
    return {
        name: {"ticker": ticker, "isin": isin}
        for name, ticker, isin in conn.execute("SELECT name, ticker, isin FROM portfolio_funds").fetchall()
    }


def save_portfolio(conn, portfolio):
    """Replace the full fund name -> {ticker, isin} mapping in the database."""
    with conn:
        conn.execute("DELETE FROM portfolio_funds")
        conn.executemany(
            "INSERT INTO portfolio_funds (name, ticker, isin) VALUES (?, ?, ?)",
            [(name, info["ticker"], info["isin"]) for name, info in portfolio.items()]
        )


# ----------------------
# 1. Download Yahoo data
# ----------------------
def get_yahoo_data(portfolio):
    dati_storici = {}
    for name, info in portfolio.items():
        ticker = info["ticker"]
        df = yf.Ticker(ticker).history(start="2020-01-01")  # or a suitable start date
        df = df[["Close"]]
        if not df.empty and df.index.tz is not None:
            df.index = df.index.tz_localize(None)
        dati_storici[name] = df
    return dati_storici

def compute_portfolio_value(portfolio, df_trades, dati_storici):
    """
    Compute current portfolio values from trades and historical NAVs.

    Args:
        portfolio (dict): {fund_name: {'ticker': ..., 'isin': ...}}
        df_trades (pd.DataFrame): trades with columns ['ISIN', 'shares']
        dati_storici (dict): {fund_name: df with 'Close'}

    Returns:
        df_portfolio (pd.DataFrame): current value per fund
        totale (float): total portfolio value
    """
    rows = []

    for name, info in portfolio.items():
        isin = info["isin"]
        df_nav = dati_storici.get(name)

        if df_nav is not None and not df_nav.empty:
            total_shares = df_trades.loc[df_trades["ISIN"] == isin, "shares"].sum()
            ultimo_valore = df_nav["Close"].iloc[-1]
            penultimo_valore = df_nav["Close"].iloc[-2] if len(df_nav) > 1 else ultimo_valore
            valore_totale = ultimo_valore * total_shares

            rows.append({
                "Name": name,
                "Last Value": round(ultimo_valore, 2),
                "Penultimate Value": round(penultimo_valore, 2),
                "Shares": total_shares,
                "Total Value": round(valore_totale, 2)
            })

    df_portfolio = pd.DataFrame(rows)
    totale = df_portfolio["Total Value"].sum().round(2)

    return df_portfolio, totale
# ----------------------
# 2. Merge fund_nav_history backfill with Yahoo data
# ----------------------
def merge_csv_history(conn, info, df_yf):
    isin = info["isin"]

    # Read the pre-2023 NAV backfill for this ISIN, if any
    rows = conn.execute(
        "SELECT date, close FROM fund_nav_history WHERE isin = ? ORDER BY date", (isin,)
    ).fetchall()
    df_csv = pd.DataFrame(rows, columns=["Date", "Close"])
    df_csv["Date"] = pd.to_datetime(df_csv["Date"])
    df_csv.set_index("Date", inplace=True)

    # Keep only relevant period
    df_csv = df_csv[(df_csv.index < "2023-01-01") & (df_csv.index > "2020-12-30")]

    # Remove timezone if present
    if df_yf.index.tz is not None:
        df_yf = df_yf.copy()
        df_yf.index = df_yf.index.tz_localize(None)

    # Merge backfill + Yahoo
    df_merged = pd.merge(
        df_csv, df_yf,
        left_index=True, right_index=True,
        how="outer", suffixes=("_CSV", "_YF")
    ).sort_index()

    df_merged["Close"] = df_merged["Close_CSV"].combine_first(df_merged["Close_YF"])
    df_merged = df_merged[["Close"]]

    return df_merged

def add_csv_histories(conn, df_trades, portfolio, dati_storici, isin_to_name):
    # Trova i fondi con almeno un acquisto prima del 2023
    fondi_pre_2023 = []
    for isin, nome in isin_to_name.items():
        acquisti = df_trades[df_trades["ISIN"] == isin]
        if not acquisti.empty:
            min_date = acquisti["purchase_date"].min()
            if min_date.year < 2023:
                fondi_pre_2023.append(nome)

    # Aggiunge lo storico se disponibile
    for nome in fondi_pre_2023:
        dati_storici[nome] = merge_csv_history(conn, portfolio[nome], dati_storici[nome])

    return dati_storici

def build_df_trades(conn, dati_storici, portfolio):
    """
    Build a df_trades DataFrame from the trades table, converting to prices using NAVs.

    Args:
        conn: database connection.
        dati_storici (dict): dict of {fund_name: DataFrame with 'Close'}.
        portfolio (dict): dict of {fund_name: {'isin': ..., 'ticker': ...}}.

    Returns:
        pd.DataFrame: df_trades with columns ['purchase_date', 'ISIN', 'shares', 'price'].
    """
    rows = conn.execute("SELECT purchase_date, isin, shares FROM trades").fetchall()
    df_trades = pd.DataFrame(rows, columns=["purchase_date", "ISIN", "shares"])
    df_trades["purchase_date"] = pd.to_datetime(df_trades["purchase_date"])

    # Map ISIN → fund name
    isin_to_name = {info["isin"]: name for name, info in portfolio.items()}

    price_list = []

    for idx, row in df_trades.iterrows():
        isin = row["ISIN"]
        shares = row["shares"]
        purchase_date = row["purchase_date"]

        # Find fund name from ISIN
        fund_name = isin_to_name[isin]

        # Get NAV history
        df_nav = dati_storici[fund_name]
        if df_nav.index.tz is not None:
            df_nav = df_nav.copy()
            df_nav.index = df_nav.index.tz_localize(None)

        # Find first available NAV at or after purchase_date
        nav = df_nav.loc[df_nav.index >= purchase_date]["Close"].iloc[0]

        # Calculate total price
        price = shares * nav
        price_list.append(price)

    df_trades["price"] = price_list
    return df_trades

# ----------------------
# 2b. Add a trade from an invested amount (EUR), recovering shares from the NAV
# ----------------------
@st.cache_data(ttl=300, show_spinner=False)
def get_nav_history(_conn, fund_name, portfolio, start="2020-01-01"):
    """
    NAV history for a single fund: Yahoo data, merged with the fund_nav_history
    backfill if any exists for that fund. Leading underscore on `_conn` tells
    st.cache_data not to hash the (unhashable) database connection.
    """
    info = portfolio[fund_name]
    df = yf.Ticker(info["ticker"]).history(start=start)[["Close"]]
    if not df.empty and df.index.tz is not None:
        df.index = df.index.tz_localize(None)

    df = merge_csv_history(_conn, info, df)

    return df


def nav_on_or_after(nav_df, date):
    """First available NAV (Close) on or after the given date."""
    available = nav_df.loc[nav_df.index >= pd.to_datetime(date)]
    if available.empty:
        raise ValueError("No NAV data available on or after this date yet.")
    return available["Close"].iloc[0]


def shares_from_amount(nav_df, date, amount_eur):
    """Convert an invested amount (EUR) into a share quantity using the NAV on or after `date`."""
    nav = nav_on_or_after(nav_df, date)
    shares = amount_eur / nav
    return shares, nav


def ytd_return(nav_df):
    """NAV-based % return since the start of the current calendar year."""
    nav_df = nav_df.dropna(subset=["Close"])
    if nav_df.empty:
        return None
    last_date = nav_df.index.max()
    last_val = nav_df["Close"].iloc[-1]
    year_start = pd.Timestamp(year=last_date.year, month=1, day=1)

    prior = nav_df.loc[nav_df.index <= year_start]
    if not prior.empty:
        base_val = prior["Close"].iloc[-1]
    else:
        # Fund's history starts after Jan 1st this year - use its first NAV of the year instead
        this_year = nav_df.loc[nav_df.index >= year_start]
        if this_year.empty:
            return None
        base_val = this_year["Close"].iloc[0]

    if base_val == 0:
        return None
    return (last_val / base_val - 1) * 100


def annualized_return(nav_df, start_date):
    """
    CAGR (%) from start_date to the last available NAV, using the actual
    elapsed time (fractional years), NAV-based (ignores contribution timing).
    """
    nav_df = nav_df.dropna(subset=["Close"])
    if nav_df.empty:
        return None

    start_slice = nav_df.loc[nav_df.index >= pd.to_datetime(start_date)]
    if start_slice.empty:
        return None
    start_val = start_slice["Close"].iloc[0]
    start_actual_date = start_slice.index[0]

    last_date = nav_df.index.max()
    last_val = nav_df["Close"].iloc[-1]

    years = (last_date - start_actual_date).days / 365.25
    if years <= 0 or start_val == 0:
        return None
    return ((last_val / start_val) ** (1 / years) - 1) * 100


def append_trade(conn, purchase_date, isin, shares):
    """Log one trade (negative shares represent a sale)."""
    date_str = pd.to_datetime(purchase_date).strftime("%Y-%m-%d")
    with conn:
        conn.execute(
            "INSERT INTO trades (purchase_date, isin, shares) VALUES (?, ?, ?)",
            (date_str, isin, shares)
        )

# ----------------------
# 2c. Discover a new ISIN/ticker not yet in the portfolio
# ----------------------
@st.cache_data(ttl=300, show_spinner=False)
def search_instruments(query):
    """Look up a ticker by ISIN or name via Yahoo Finance. Returns a list of quote dicts."""
    if not query:
        return []
    return yf.Search(query, max_results=8).quotes


@st.cache_data(ttl=300, show_spinner=False)
def fetch_price_history(ticker, period="5y"):
    """Plain price history for a ticker that isn't (yet) in the portfolio."""
    df = yf.Ticker(ticker).history(period=period)[["Close"]]
    if not df.empty and df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df


# A curated universe of well-known, liquid ETFs to rank as candidates.
# Not Yahoo's own screener: its equity screener surfaces illiquid/junk tickers with
# nonsensical returns, and its fund screener only covers mutual funds, not ETFs -
# so "best performer" is computed ourselves from real price history instead.
CANDIDATE_ETF_UNIVERSE = {
    "Vanguard FTSE All-World": "VWCE.DE",
    "iShares Core MSCI EM IMI": "EIMI.L",
    "SPDR Gold Shares": "GLD",
    "iShares Core US Aggregate Bond": "AGG",
    "iShares MSCI Japan": "EWJ",
    "iShares MSCI EAFE": "EFA",
    "Technology Select Sector SPDR": "XLK",
    "VanEck Semiconductor ETF": "SMH",
    "iShares Global Clean Energy": "ICLN",
    "ARK Innovation ETF": "ARKK",
    "iShares Bitcoin Trust": "IBIT",
}

# Always shown in the candidates table, regardless of ranking, as fixed benchmarks to compare against.
PINNED_BENCHMARKS = {
    "Invesco QQQ (Nasdaq 100)": "QQQ",
    "SPDR S&P 500": "SPY",
    "iShares Core MSCI World": "IWDA.L",
    "iShares FTSE MIB (Italy)": "CSMIB.MI",
}


@st.cache_data(ttl=900, show_spinner=False)
def top_candidate_etfs(n=5, period="ytd", pinned=None):
    """
    Top `n` performers among CANDIDATE_ETF_UNIVERSE, ranked by real price return,
    plus every name in `pinned` (a name->ticker dict) added on top regardless of
    rank or whether it's even part of the discovery universe - so fixed benchmarks
    are always present without shrinking the n discovery slots (duplicates, if a
    pinned name is already in the top n, are dropped).
    """
    pinned = pinned or {}
    universe = {**CANDIDATE_ETF_UNIVERSE, **pinned}
    tickers = list(universe.values())
    try:
        data = yf.download(tickers, period=period, group_by="ticker",
                            auto_adjust=True, progress=False, threads=True)
    except Exception:
        return []

    results = {}
    for name, ticker in universe.items():
        try:
            close = data[ticker]["Close"].dropna()
        except Exception:
            continue
        if len(close) < 2:
            continue
        pct_change = (close.iloc[-1] / close.iloc[0] - 1) * 100
        results[name] = {"name": name, "ticker": ticker, "pct_change": pct_change}

    ranked = sorted(
        (r for name, r in results.items() if name in CANDIDATE_ETF_UNIVERSE),
        key=lambda r: r["pct_change"], reverse=True
    )
    top_n = ranked[:n]

    top_names = {r["name"] for r in top_n}
    pinned_rows = [results[name] for name in pinned if name in results and name not in top_names]

    combined = top_n + pinned_rows
    combined.sort(key=lambda r: r["pct_change"], reverse=True)
    return combined


def risk_metrics(close_series):
    """Annualized volatility (%) and max drawdown (%) from a price series."""
    returns = close_series.pct_change().dropna()
    if returns.empty:
        return None, None
    volatility = returns.std() * (252 ** 0.5) * 100
    cummax = close_series.cummax()
    drawdown = (close_series / cummax - 1) * 100
    return volatility, drawdown.min()


def portfolio_correlations(conn, candidate_close, portfolio, min_overlap_days=20):
    """
    Correlation between a candidate's daily returns and each existing holding's
    daily returns, over their overlapping history.
    Returns {fund_name: (correlation, n_overlapping_days)}, skipping funds with
    too little overlap to be meaningful.
    """
    candidate_returns = candidate_close.pct_change().dropna().rename("candidate")
    results = {}
    for fund_name in portfolio:
        try:
            nav_df = get_nav_history(conn, fund_name, portfolio)
        except Exception:
            continue
        fund_returns = nav_df["Close"].pct_change().dropna().rename("fund")
        aligned = pd.concat([candidate_returns, fund_returns], axis=1, join="inner").dropna()
        if len(aligned) >= min_overlap_days:
            results[fund_name] = (aligned["candidate"].corr(aligned["fund"]), len(aligned))
    return results


def total_portfolio_index_series(conn, portfolio):
    """
    Hypothetical value over time of TODAY's exact share holdings (a fixed-weight
    backtest of the current portfolio mix using each fund's own NAV history).

    This is deliberately NOT the real historical portfolio value (which is shaped
    by *when* contributions were actually made, e.g. it jumps whenever new money
    is added regardless of market performance) - it's a "what if I'd always held
    today's mix" series, so once indexed to 100 it's directly comparable to a
    single fund/candidate's own NAV-based performance line.
    """
    df_trades = pd.DataFrame(
        conn.execute("SELECT isin, shares FROM trades").fetchall(), columns=["ISIN", "shares"]
    )

    contributions = {}
    for name, info in portfolio.items():
        shares_now = df_trades.loc[df_trades["ISIN"] == info["isin"], "shares"].sum()
        if shares_now == 0:
            continue
        nav_df = get_nav_history(conn, name, portfolio)
        if nav_df.empty:
            continue
        contributions[name] = nav_df["Close"] * shares_now

    if not contributions:
        return pd.Series(dtype=float, name="My Total Portfolio")

    all_dates = sorted(set().union(*(s.index for s in contributions.values())))
    wide = pd.DataFrame(index=all_dates)
    for name, s in contributions.items():
        wide[name] = s.reindex(all_dates).ffill()

    blended = wide.sum(axis=1, min_count=len(contributions)).dropna()
    blended.name = "My Total Portfolio"
    return blended


# ----------------------
# UI helpers - shared "stat card" tiles and formatting used across pages
# ----------------------
def format_number(x, decimals=0):
    """European number style: period thousands separator, comma decimal."""
    s = f"{x:,.{decimals}f}"
    if decimals:
        s = s.replace(",", "§").replace(".", ",").replace("§", ".")
    else:
        s = s.replace(",", ".")
    return s


def format_eur(x, decimals=0):
    """format_number with a euro sign prefix."""
    return f"€ {format_number(x, decimals)}"


def inject_stat_card_css():
    st.markdown("""
    <style>
    .stat-card {
        background: #FFFFFF;
        border: 1px solid #D9E6DD;
        border-radius: 14px;
        padding: 18px 16px;
        text-align: center;
        box-shadow: 0 1px 2px rgba(16,32,26,0.06);
        min-height: 132px;
        box-sizing: border-box;
        display: flex;
        flex-direction: column;
        justify-content: center;
    }
    .stat-icon { font-size: 22px; margin-bottom: 6px; }
    .stat-label {
        font-size: 11.5px; font-weight: 700; letter-spacing: 0.06em;
        text-transform: uppercase; color: #7C8B81; margin-bottom: 6px;
    }
    .stat-value {
        font-size: 23px; font-weight: 700; color: #10201A; line-height: 1.25;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .stat-delta { font-size: 13px; font-weight: 600; margin-top: 6px; }
    .stat-delta.good, .stat-value.good { color: #146138; }
    .stat-delta.bad, .stat-value.bad { color: #B23434; }
    @media (prefers-color-scheme: dark) {
        .stat-card { background: #14211B; border-color: #223229; box-shadow: 0 1px 2px rgba(0,0,0,0.35); }
        .stat-label { color: #6E8078; }
        .stat-value { color: #EDF3EF; }
        .stat-delta.good, .stat-value.good { color: #0CA30C; }
        .stat-delta.bad, .stat-value.bad { color: #E66767; }
    }
    </style>
    """, unsafe_allow_html=True)


def stat_card(icon, label, value, delta=None, tone="", value_tone=""):
    delta_html = f'<div class="stat-delta {tone}">{delta}</div>' if delta else ""
    title_attr = html.escape(str(value), quote=True)
    value_class = f"stat-value {value_tone}".strip()
    return (
        f'<div class="stat-card">'
        f'<div class="stat-icon">{icon}</div>'
        f'<div class="stat-label">{label}</div>'
        f'<div class="{value_class}" title="{title_attr}">{value}</div>'
        f'{delta_html}'
        f'</div>'
    )

# ----------------------
# 3. Build total portfolio over time
# ----------------------
def build_portfolio_timeseries(df_trades, dati_storici, isin_to_name, exclude=None):
    # Date range globale: da primo acquisto a ultima data disponibile
    min_date = df_trades["purchase_date"].min().date()
    max_date = max(df.index.max().date() for df in dati_storici.values())
    all_dates = pd.date_range(start=min_date, end=max_date)

    patrimonio_df = pd.DataFrame(index=all_dates)
    invested_series = pd.Series(0.0, index=all_dates)

    # Per ogni ISIN, calcolo le posizioni cumulative
    for isin, trades_isin in df_trades.groupby("ISIN"):
        fund_name = isin_to_name[isin]
        if exclude == fund_name:
            continue

        df_nav = dati_storici[fund_name]
        if df_nav.index.tz is not None:
            df_nav = df_nav.copy()
            df_nav.index = df_nav.index.tz_localize(None)

        df_nav["Close"] = pd.to_numeric(df_nav["Close"], errors="coerce")
        df_nav = df_nav.dropna(subset=["Close"])

        # Serie delle shares cumulative nel tempo
        shares_series = pd.Series(0.0, index=all_dates)
        cum_shares = 0.0

        for _, row in trades_isin.sort_values("purchase_date").iterrows():
            trade_date = pd.to_datetime(row["purchase_date"])
            shares = row["shares"]
            cum_shares += shares
            shares_series.loc[shares_series.index >= trade_date] = cum_shares
            # Invested capital (solo quando compra, vendite riducono shares ma non reinvestono)
            nav = df_nav.loc[df_nav.index >= row["purchase_date"]]["Close"].iloc[0]
            if shares > 0:
                invested_series.loc[invested_series.index >= trade_date] += shares * nav

        # Valore del fondo = shares cumulative × NAV giornaliero
        valore = (shares_series * df_nav["Close"].reindex(all_dates).ffill())
        patrimonio_df[fund_name] = valore

    # Totale + invested + gain/loss
    patrimonio_df["Totale"] = patrimonio_df.sum(axis=1)
    patrimonio_df["Invested"] = invested_series
    patrimonio_df["GainLoss"] = patrimonio_df["Totale"] - patrimonio_df["Invested"]

    return patrimonio_df

def plot_portfolio_with_gains(patrimonio_df, title="Patrimonio e Guadagno/Perdita", start_date=None):
    if start_date:
        patrimonio_df = patrimonio_df[patrimonio_df.index >= pd.to_datetime(start_date)]

    plt.figure(figsize=(12,6))
    plt.plot(patrimonio_df.index, patrimonio_df["Totale"], label="Valore di Mercato", color="#248F52", linewidth=2)
    plt.plot(patrimonio_df.index, patrimonio_df["Invested"], label="Capitale Investito", color="#C1690E", linewidth=2, linestyle=":")
    plt.fill_between(
        patrimonio_df.index,
        patrimonio_df["Invested"],
        patrimonio_df["Totale"],
        where=patrimonio_df["Totale"] >= patrimonio_df["Invested"],
        interpolate=True, color="#1E8449", alpha=0.25, label="Gain"
    )
    plt.fill_between(
        patrimonio_df.index,
        patrimonio_df["Totale"],
        patrimonio_df["Invested"],
        where=patrimonio_df["Totale"] < patrimonio_df["Invested"],
        interpolate=True, color="#B23434", alpha=0.22, label="Loss"
    )
    plt.title(title)
    plt.xlabel("Data")
    plt.ylabel("Valore (€)")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    plt.show()

def plot_funds_with_gains(patrimonio_df, start_date=None):
    if start_date:
        patrimonio_df = patrimonio_df[patrimonio_df.index >= pd.to_datetime(start_date)]

    # Exclude the summary columns to get only individual funds
    fund_columns = [c for c in patrimonio_df.columns if c not in ["Totale", "Invested", "GainLoss"]]

    for fund in fund_columns:
        plt.figure(figsize=(12,6))

        # Assume invested for each fund is in column like 'Invested_<fund>'
        invested_col = f"Invested_{fund}"
        if invested_col not in patrimonio_df.columns:
            print(f"No invested series found for {fund}, skipping shading.")
            invested_series = pd.Series(0.0, index=patrimonio_df.index)
        else:
            invested_series = patrimonio_df[invested_col]

        # Plot fund value
        plt.plot(patrimonio_df.index, patrimonio_df[fund], label=f"{fund} Value", color="#248F52", linewidth=2)

        # Plot invested for this fund
        plt.plot(patrimonio_df.index, invested_series, label=f"{fund} Invested", color="#C1690E", linewidth=2, linestyle=":")

        # Gain/Loss shading
        plt.fill_between(
            patrimonio_df.index,
            invested_series,
            patrimonio_df[fund],
            where=patrimonio_df[fund] >= invested_series,
            interpolate=True, color="#1E8449", alpha=0.25, label="Gain"
        )
        plt.fill_between(
            patrimonio_df.index,
            patrimonio_df[fund],
            invested_series,
            where=patrimonio_df[fund] < invested_series,
            interpolate=True, color="#B23434", alpha=0.22, label="Loss"
        )

        plt.title(f"{fund} – Performance vs Invested")
        plt.xlabel("Date")
        plt.ylabel("Value (€)")
        plt.legend()
        plt.grid(True)
        plt.tight_layout()
        plt.show()

# The libsql package's native Hrana client turned out to be unreliable
# against Turso (consistent "cursor error"/"502 upstream forward failed"
# failures, reproduced both on Streamlit Cloud and locally, across libsql
# versions) while plain HTTP requests to the same Hrana /v2/pipeline endpoint
# succeed every time. So instead of the libsql binding, this talks to Turso
# directly over HTTP.
_HRANA_TRANSIENT_STATUSES = (502, 503, 504)


class HranaError(Exception):
    """A real error reported by Turso/SQLite itself (bad SQL, constraint
    violation, etc.) - as opposed to a network/gateway failure, which is
    retried instead of raised."""


def _encode_hrana_value(v):
    """Encode a Python value as a Hrana typed Value. Checks numbers.Integral/Real
    rather than int/float directly since pandas/numpy scalars (e.g. numpy.int64)
    aren't subclasses of the builtin types but do register with those ABCs."""
    if v is None:
        return {"type": "null"}
    if isinstance(v, bool):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, numbers.Integral):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, numbers.Real):
        return {"type": "float", "value": float(v)}
    if isinstance(v, bytes):
        return {"type": "blob", "base64": base64.b64encode(v).decode("ascii")}
    return {"type": "text", "value": str(v)}


def _decode_hrana_value(v):
    t = v.get("type")
    if t == "null":
        return None
    if t == "integer":
        return int(v["value"])
    if t == "float":
        return float(v["value"])
    if t == "blob":
        return base64.b64decode(v["base64"])
    return v.get("value")


class _HranaCursor:
    """Cursor over a Hrana StmtResult - the subset of the sqlite3/libsql
    cursor interface this codebase uses (.description, .fetchall(), .fetchone())."""

    def __init__(self, result):
        self.description = [(col.get("name"), None, None, None, None, None, None) for col in result.get("cols", [])]
        self._rows = [tuple(_decode_hrana_value(v) for v in row) for row in result.get("rows", [])]
        self._pos = 0

    def fetchall(self):
        rows, self._pos = self._rows[self._pos:], len(self._rows)
        return rows

    def fetchone(self):
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row


class _HranaConnection:
    """Minimal Hrana HTTP client for Turso, replacing the libsql package for
    the remote case. Each call is a self-contained one-shot pipeline request
    (open + execute + close) unless inside a `with conn:` block, which keeps
    the stream open across calls with an explicit BEGIN/COMMIT/ROLLBACK so
    those blocks stay atomic."""

    def __init__(self, database_url, auth_token):
        self._auth_token = auth_token
        origin = database_url.replace("libsql://", "https://").replace("wss://", "https://").replace("ws://", "http://")
        self._pipeline_url = origin.rstrip("/") + "/v2/pipeline"
        self._session = self._new_session()
        self._baton = None
        self._in_transaction = False

    def _new_session(self):
        session = requests.Session()
        session.headers["Authorization"] = f"Bearer {self._auth_token}"
        return session

    def _post(self, body, retries=4, delay=0.4):
        """POST to the pipeline endpoint, retrying network/gateway failures
        (not real errors) with a fresh session and exponential backoff."""
        for i in range(retries + 1):
            try:
                resp = self._session.post(self._pipeline_url, json=body, timeout=30)
                if resp.status_code not in _HRANA_TRANSIENT_STATUSES:
                    resp.raise_for_status()
                    return resp
                exc = requests.exceptions.HTTPError(f"{resp.status_code} {resp.reason}", response=resp)
            except requests.exceptions.RequestException as e:
                exc = e
            if i == retries:
                raise exc
            self._session.close()
            self._session = self._new_session()
            time.sleep(delay * (2 ** i))

    def _pipeline(self, stream_requests):
        resp = self._post({"baton": self._baton, "requests": stream_requests})
        data = resp.json()
        self._baton = data.get("baton")
        if data.get("base_url"):
            self._pipeline_url = data["base_url"].rstrip("/") + "/v2/pipeline"
        results = data["results"]
        for r in results:
            if r["type"] == "error":
                raise HranaError(r["error"].get("message", str(r["error"])))
        return results

    def _run(self, stream_requests):
        if not self._in_transaction:
            self._baton = None
            stream_requests = [*stream_requests, {"type": "close"}]
        return self._pipeline(stream_requests)

    def execute(self, sql, params=None):
        stmt = {"sql": sql, "want_rows": True}
        if params:
            stmt["args"] = [_encode_hrana_value(p) for p in params]
        results = self._run([{"type": "execute", "stmt": stmt}])
        return _HranaCursor(results[0]["response"]["result"])

    def executemany(self, sql, seq_of_params):
        stream_requests = [
            {"type": "execute", "stmt": {"sql": sql, "args": [_encode_hrana_value(p) for p in params], "want_rows": False}}
            for params in seq_of_params
        ]
        self._run(stream_requests)

    def executescript(self, script):
        self._run([{"type": "sequence", "sql": script}])

    def commit(self):
        pass  # each one-shot call already committed; `with conn:` commits explicitly on __exit__

    def close(self):
        self._session.close()

    def __enter__(self):
        self._in_transaction = True
        self._baton = None
        self._pipeline([{"type": "execute", "stmt": {"sql": "BEGIN"}}])
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._pipeline([
                {"type": "execute", "stmt": {"sql": "ROLLBACK" if exc_type else "COMMIT"}},
                {"type": "close"},
            ])
        finally:
            self._in_transaction = False
        return False


# ----------------------
# 4. App database (single SQLite file locally, or Turso when configured)
# ----------------------
def get_db(path="data/app.db"):
    """
    Open the app's database, creating/upgrading its schema from data/app_schema.sql
    if needed. Connects to Turso when TURSO_DATABASE_URL/TURSO_AUTH_TOKEN secrets
    are set (st.secrets raises if no secrets.toml exists at all, hence the guard),
    otherwise falls back to a local SQLite file.
    """
    try:
        turso_url = st.secrets.get("TURSO_DATABASE_URL")
        turso_token = st.secrets.get("TURSO_AUTH_TOKEN")
    except Exception:
        turso_url = turso_token = None

    if turso_url and turso_token:
        conn = _HranaConnection(turso_url, turso_token)
    else:
        conn = sqlite3.connect(path)

    with open("data/app_schema.sql", encoding="utf-8") as f:
        conn.executescript(f.read())
    # Lightweight migration for columns added after a database already existed
    # (CREATE TABLE IF NOT EXISTS above doesn't add columns to an existing table).
    # Caught broadly since libsql's exception hierarchy isn't guaranteed to
    # mirror sqlite3's - the only thing that matters is "column already exists".
    try:
        conn.execute("ALTER TABLE savings_buckets ADD COLUMN used_ytd REAL NOT NULL DEFAULT 0")
        conn.commit()
    except Exception:
        pass  # column already exists
    try:
        conn.execute("ALTER TABLE income_sources ADD COLUMN counts_13th INTEGER NOT NULL DEFAULT 1")
        conn.commit()
    except Exception:
        pass  # column already exists
    income_columns = {row[1] for row in conn.execute("PRAGMA table_info(income_sources)").fetchall()}
    if "thirteenth_in_liquidity_year" not in income_columns:
        conn.execute("ALTER TABLE income_sources ADD COLUMN thirteenth_in_liquidity_year INTEGER")
        conn.commit()
    liquidity_columns = {row[1] for row in conn.execute("PRAGMA table_info(liquidity_history)").fetchall()}
    if "is_deleted" not in liquidity_columns:
        conn.execute("ALTER TABLE liquidity_history ADD COLUMN is_deleted INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    return conn


def _query_df(conn, sql):
    """Run a SELECT and return a DataFrame - works uniformly on sqlite3 and Turso (Hrana) connections."""
    cursor = conn.execute(sql)
    columns = [d[0] for d in cursor.description]
    return pd.DataFrame(cursor.fetchall(), columns=columns)


def load_budget_config(conn):
    """Read the full budget configuration (income, expenses, savings buckets, settings)."""
    income = {
        name: {"amount": amount, "counts_13th": bool(counts_13th),
               "thirteenth_in_liquidity_year": included_year}
        for name, amount, counts_13th, included_year in conn.execute(
            "SELECT name, amount, counts_13th, thirteenth_in_liquidity_year FROM income_sources"
        ).fetchall()
    }
    fixed_expenses = dict(conn.execute("SELECT category, amount FROM fixed_expenses").fetchall())

    savings_buckets = {}
    for name, monthly_rate, is_residual, round_annual_to, bonus_income_pct, invested, used_ytd in conn.execute(
        "SELECT name, monthly_rate, is_residual, round_annual_to, bonus_income_pct, invested, used_ytd "
        "FROM savings_buckets"
    ).fetchall():
        savings_buckets[name] = {
            "monthly_rate": monthly_rate,
            "is_residual": bool(is_residual),
            "round_annual_to": round_annual_to,
            "bonus_income_pct": bonus_income_pct,
            "invested": bool(invested),
            "used_ytd": used_ytd,
        }

    settings = dict(conn.execute("SELECT key, value FROM budget_settings").fetchall())

    return {
        "income": income,
        "fixed_expenses": fixed_expenses,
        "savings_buckets": savings_buckets,
        "emergency_fund_target": settings.get("emergency_fund_target", 0.0),
    }


def save_budget_config(conn, config):
    """Replace the full budget configuration in the database with `config` (same shape as load_budget_config)."""
    with conn:
        conn.execute("DELETE FROM income_sources")
        conn.executemany(
            "INSERT INTO income_sources (name, amount, counts_13th, thirteenth_in_liquidity_year) VALUES (?, ?, ?, ?)",
            [(name, v["amount"], int(v["counts_13th"]), v.get("thirteenth_in_liquidity_year"))
             for name, v in config["income"].items()]
        )

        conn.execute("DELETE FROM fixed_expenses")
        conn.executemany(
            "INSERT INTO fixed_expenses (category, amount) VALUES (?, ?)",
            list(config["fixed_expenses"].items())
        )

        conn.execute("DELETE FROM savings_buckets")
        conn.executemany(
            "INSERT INTO savings_buckets "
            "(name, monthly_rate, is_residual, round_annual_to, bonus_income_pct, invested, used_ytd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (name, b["monthly_rate"], int(b["is_residual"]), b["round_annual_to"],
                 b["bonus_income_pct"], int(b["invested"]), b.get("used_ytd", 0.0))
                for name, b in config["savings_buckets"].items()
            ]
        )

        conn.execute(
            "INSERT INTO budget_settings (key, value) VALUES ('emergency_fund_target', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (config["emergency_fund_target"],)
        )


def load_mortgage_config(conn):
    """Read the mortgage/house configuration from the database."""
    row = conn.execute(
        "SELECT house_base_price, house_base_index, house_current_index, "
        "loan_principal, loan_start_date, loan_term_years, loan_annual_rate "
        "FROM mortgage_config WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    keys = ["house_base_price", "house_base_index", "house_current_index",
            "loan_principal", "loan_start_date", "loan_term_years", "loan_annual_rate"]
    return dict(zip(keys, row))


def save_mortgage_config(conn, config):
    """Write the mortgage/house configuration to the database (single settings row)."""
    with conn:
        conn.execute(
            "INSERT INTO mortgage_config "
            "(id, house_base_price, house_base_index, house_current_index, "
            "loan_principal, loan_start_date, loan_term_years, loan_annual_rate) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "house_base_price=excluded.house_base_price, house_base_index=excluded.house_base_index, "
            "house_current_index=excluded.house_current_index, loan_principal=excluded.loan_principal, "
            "loan_start_date=excluded.loan_start_date, loan_term_years=excluded.loan_term_years, "
            "loan_annual_rate=excluded.loan_annual_rate",
            (config["house_base_price"], config["house_base_index"], config["house_current_index"],
             config["loan_principal"], config["loan_start_date"], config["loan_term_years"],
             config["loan_annual_rate"])
        )


def load_projection_config(conn):
    """Read the projection assumptions (return rate, horizon, Edo's fund, birth year, baselines)."""
    row = conn.execute(
        "SELECT expected_return_rate, projection_end_year, edo_fund_name, child_birth_year "
        "FROM projection_config WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    config = dict(zip(
        ["expected_return_rate", "projection_end_year", "edo_fund_name", "child_birth_year"], row
    ))
    config["baselines"] = {
        bucket: {"capital": capital, "as_of_year": as_of_year}
        for bucket, capital, as_of_year in conn.execute(
            "SELECT bucket, capital, as_of_year FROM projection_baselines"
        ).fetchall()
    }
    return config


def save_projection_config(conn, config):
    """Write the projection assumptions (return rate, horizon, Edo's fund, birth year) to the database."""
    with conn:
        conn.execute(
            "INSERT INTO projection_config "
            "(id, expected_return_rate, projection_end_year, edo_fund_name, child_birth_year) "
            "VALUES (1, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "expected_return_rate=excluded.expected_return_rate, "
            "projection_end_year=excluded.projection_end_year, "
            "edo_fund_name=excluded.edo_fund_name, child_birth_year=excluded.child_birth_year",
            (config["expected_return_rate"], config["projection_end_year"],
             config["edo_fund_name"], config["child_birth_year"])
        )


# ---- Budget math ----

def ceiling_to(value, step):
    """Round `value` up to the nearest multiple of `step` (Excel CEILING equivalent)."""
    if not step:
        return value
    return math.ceil(value / step) * step


def round_to_nearest(value, step):
    """Round `value` to the nearest multiple of `step`."""
    if not step:
        return value
    return round(value / step) * step


def datedif_months(start_date, end_date=None):
    """Whole months elapsed between two dates, matching Excel DATEDIF(...,"m")."""
    start = pd.to_datetime(start_date)
    end = pd.to_datetime(end_date) if end_date is not None else pd.Timestamp.today()
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return max(months, 0)


def months_elapsed_this_year(as_of_date=None):
    """Whole months elapsed since Jan 1st of `as_of_date`'s year (defaults to today)."""
    as_of = pd.to_datetime(as_of_date) if as_of_date is not None else pd.Timestamp.today()
    year_start = pd.Timestamp(year=as_of.year, month=1, day=1)
    return datedif_months(year_start, as_of)


def income_total(config):
    """Total monthly income (includes any one-off bonuses entered as their own named row)."""
    return sum(v["amount"] for v in config["income"].values())


def pending_thirteenth_month_income(config, year=None):
    """Eligible 13th-month salaries not yet included in this year's liquidity."""
    year = datetime.today().year if year is None else year
    return sum(
        v["amount"] for v in config["income"].values()
        if v["counts_13th"] and v.get("thirteenth_in_liquidity_year") != year
    )


def thirteenth_month_base(config):
    """Combined income counted toward the 13th-month salary base (excludes rows unchecked as such, e.g. one-off bonuses)."""
    return sum(v["amount"] for v in config["income"].values() if v["counts_13th"])


def fixed_expenses_total(config):
    """Total expenses (includes discretionary 'fun money' entered as its own named row), rounded up to the nearest 50."""
    return ceiling_to(sum(config["fixed_expenses"].values()), 50)


def risparmio(config):
    """Monthly savings available to allocate across buckets: income - expenses."""
    return income_total(config) - fixed_expenses_total(config)


def resolve_bucket_rates(config, risparmio_amount):
    """Each bucket's effective monthly rate, resolving the residual bucket as risparmio minus the others."""
    buckets = config["savings_buckets"]
    rates = {name: b["monthly_rate"] for name, b in buckets.items() if not b["is_residual"]}
    residual_names = [name for name, b in buckets.items() if b["is_residual"]]
    remaining = risparmio_amount - sum(rates.values())
    for name in residual_names:
        rates[name] = remaining
    return rates


def bucket_annual_budget(bucket_name, config, bucket_rates):
    """Annual budget for one bucket: monthly_rate*12, plus its bonus top-up and/or rounding rule."""
    bucket = config["savings_buckets"][bucket_name]
    annual = bucket_rates[bucket_name] * 12
    if bucket["bonus_income_pct"]:
        annual += thirteenth_month_base(config) * bucket["bonus_income_pct"]
    if bucket["round_annual_to"]:
        annual = ceiling_to(annual, bucket["round_annual_to"])
    return annual


def bucket_target_ytd(bucket_name, config, bucket_rates, as_of_date=None):
    """Year-to-date target for one bucket: monthly_rate * months elapsed this year, plus bonus/rounding rules."""
    bucket = config["savings_buckets"][bucket_name]
    months = months_elapsed_this_year(as_of_date)
    target = bucket_rates[bucket_name] * months
    if bucket["bonus_income_pct"]:
        target += thirteenth_month_base(config) * bucket["bonus_income_pct"]
    if bucket["round_annual_to"]:
        target = ceiling_to(target, bucket["round_annual_to"])
    return target


# ---- Budget actuals (manual log) ----

def append_bucket_spend(conn, entry_date, bucket, amount, note=""):
    """Log one dated spend/contribution against a budget bucket."""
    note = str(note).replace(";", ",").replace("\n", " ").replace("\r", " ")
    with conn:
        conn.execute(
            "INSERT INTO budget_spending_log (date, bucket, amount, note) VALUES (?, ?, ?, ?)",
            (pd.to_datetime(entry_date).strftime("%Y-%m-%d"), bucket, amount, note)
        )


def load_bucket_spend_log(conn):
    """All logged bucket spending as a DataFrame with a parsed `date` column."""
    df = _query_df(conn, "SELECT * FROM budget_spending_log")
    df["date"] = pd.to_datetime(df["date"])
    return df


def bucket_actual_ytd(bucket_name, spend_log_df, as_of_date=None):
    """Sum of a bucket's logged spending in the current calendar year."""
    as_of = pd.to_datetime(as_of_date) if as_of_date is not None else pd.Timestamp.today()
    year_start = pd.Timestamp(year=as_of.year, month=1, day=1)
    mask = (
        (spend_log_df["bucket"] == bucket_name)
        & (spend_log_df["date"] >= year_start)
        & (spend_log_df["date"] <= as_of)
    )
    return spend_log_df.loc[mask, "amount"].sum()


# ---- Liquidity ----

def append_liquidity_balance(conn, entry_date, account, balance):
    """Log one dated balance for a bank account (or credit/debt ledger entry)."""
    with conn:
        conn.execute(
            "INSERT INTO liquidity_history (date, account, balance) VALUES (?, ?, ?)",
            (pd.to_datetime(entry_date).strftime("%Y-%m-%d"), account, balance)
        )


def save_liquidity_balances(conn, entry_date, balances, previous_accounts):
    """Save edited balances and dated removals without erasing earlier history."""
    entry_date = pd.to_datetime(entry_date).strftime("%Y-%m-%d")
    rows = [(entry_date, account, balance, 0) for account, balance in balances.items()]
    rows.extend(
        (entry_date, account, 0.0, 1)
        for account in set(previous_accounts) - balances.keys()
    )
    if rows:
        with conn:
            conn.executemany(
                "INSERT INTO liquidity_history (date, account, balance, is_deleted) VALUES (?, ?, ?, ?)",
                rows,
            )


def load_liquidity_history(conn):
    """All logged liquidity balances as a DataFrame with a parsed `date` column."""
    df = _query_df(conn, "SELECT * FROM liquidity_history")
    df["date"] = pd.to_datetime(df["date"])
    return df


def latest_balances(liquidity_df, as_of_date=None):
    """Most recent logged balance per account, as of a given date."""
    if liquidity_df.empty:
        return {}
    as_of = pd.to_datetime(as_of_date) if as_of_date is not None else pd.Timestamp.today()
    df = liquidity_df[liquidity_df["date"] <= as_of]
    if df.empty:
        return {}
    latest = df.sort_values(["date", "id"]).groupby("account").last()
    if "is_deleted" in latest.columns:
        latest = latest[latest["is_deleted"] == 0]
    return latest["balance"].to_dict()


def total_liquidity(liquidity_df, as_of_date=None):
    """Sum of the most recently logged balance per account, as of a given date."""
    return sum(latest_balances(liquidity_df, as_of_date).values())


def build_liquidity_timeseries(liquidity_df, start_date=None, end_date=None):
    """Daily forward-filled balance per account plus a Totale column, for charting."""
    if liquidity_df.empty:
        return pd.DataFrame(columns=["Totale"])
    start = pd.to_datetime(start_date) if start_date is not None else liquidity_df["date"].min()
    end = pd.to_datetime(end_date) if end_date is not None else pd.Timestamp.today()
    all_dates = pd.date_range(start=start, end=end)

    wide = pd.DataFrame(index=all_dates)
    for account, group in liquidity_df.groupby("account"):
        daily = group.sort_values(["date", "id"]).groupby("date").last()["balance"]
        wide[account] = daily.reindex(all_dates).ffill()

    wide["Totale"] = wide.sum(axis=1)
    return wide


# ---- Mortgage ----

def current_house_value(config):
    """Index-linked house value: base price scaled by the ratio of current to base index."""
    return config["house_base_price"] * (config["house_current_index"] / config["house_base_index"])


def monthly_payment(principal, annual_rate, term_months):
    """Standard level monthly mortgage payment (annuity formula)."""
    r = annual_rate / 12
    if r == 0:
        return principal / term_months
    return principal * r / (1 - (1 + r) ** -term_months)


def mortgage_remaining_principal(payment, annual_rate, term_months, months_paid):
    """Outstanding principal after `months_paid` payments (present value of the remaining payments)."""
    r = annual_rate / 12
    remaining_months = max(term_months - months_paid, 0)
    if remaining_months == 0:
        return 0.0
    if r == 0:
        return payment * remaining_months
    return payment / r * (1 - (1 + r) ** -remaining_months)


def mortgage_remaining_interest(payment, term_months, months_paid, remaining_principal_amount):
    """Total interest still embedded in the remaining payments."""
    remaining_months = max(term_months - months_paid, 0)
    return payment * remaining_months - remaining_principal_amount


def next_payment_split(payment, remaining_principal_amount, annual_rate):
    """(interest, principal) portions of the very next monthly payment."""
    r = annual_rate / 12
    interest = remaining_principal_amount * r
    return interest, payment - interest


# ---- Net worth ----

def net_of_tax_value(total_value, cost_basis, tax_rate=0.26):
    """Value net of capital-gains tax, applied only to the gain (never to a loss)."""
    gain = max(total_value - cost_basis, 0)
    return total_value - tax_rate * gain


# ---- Projection ----

def project_bucket_growth(baseline_capital, baseline_year, annual_contribution, rate, end_year):
    """Forward-compound one bucket's capital from a stored baseline; years before baseline_year aren't recomputed."""
    capital = {baseline_year: baseline_capital}
    for year in range(baseline_year + 1, end_year + 1):
        capital[year] = capital[year - 1] * (1 + rate) + annual_contribution
    return capital


def reset_projection_baseline(conn, bucket, capital, as_of_date=None):
    """Lock in a bucket's current capital as the new forward-projection starting point."""
    as_of = pd.to_datetime(as_of_date) if as_of_date is not None else pd.Timestamp.today()
    with conn:
        conn.execute(
            "INSERT INTO projection_baselines (bucket, capital, as_of_year) VALUES (?, ?, ?) "
            "ON CONFLICT(bucket) DO UPDATE SET capital=excluded.capital, as_of_year=excluded.as_of_year",
            (bucket, capital, as_of.year)
        )


def build_projection_table(budget_config, projection_config, bucket_rates=None, annual_contributions=None):
    """
    Year-by-year projection (Anno, Età Edo, per-invested-bucket capital, Capitale Totale)
    through projection_end_year. `bucket_rates` optionally overrides each invested bucket's
    expected annual return (e.g. live slider values) - falls back to projection_config's
    global expected_return_rate for any bucket not in it. `annual_contributions` optionally
    overrides each invested bucket's yearly contribution (e.g. live slider values) - falls
    back to the budget's own computed bucket_annual_budget for any bucket not in it.
    """
    end_year = projection_config["projection_end_year"]
    child_birth_year = projection_config["child_birth_year"]
    default_rate = projection_config["expected_return_rate"]
    rate_overrides = bucket_rates if bucket_rates is not None else {}
    contribution_overrides = annual_contributions if annual_contributions is not None else {}

    invested_buckets = [name for name, b in budget_config["savings_buckets"].items() if b["invested"]]
    bucket_alloc_rates = resolve_bucket_rates(budget_config, risparmio(budget_config))

    per_bucket = {}
    min_baseline_year = end_year
    for bucket_name in invested_buckets:
        baseline = projection_config["baselines"].get(bucket_name, {"capital": 0.0, "as_of_year": end_year})
        annual_contribution = contribution_overrides.get(
            bucket_name, bucket_annual_budget(bucket_name, budget_config, bucket_alloc_rates)
        )
        rate = rate_overrides.get(bucket_name, default_rate)
        per_bucket[bucket_name] = project_bucket_growth(
            baseline["capital"], baseline["as_of_year"], annual_contribution, rate, end_year
        )
        min_baseline_year = min(min_baseline_year, baseline["as_of_year"])

    rows = []
    for year in range(min_baseline_year, end_year + 1):
        row = {"Anno": year, "Età Edo": year - child_birth_year}
        total = 0.0
        for bucket_name in invested_buckets:
            value = per_bucket[bucket_name].get(year)
            row[bucket_name] = value
            if value is not None:
                total += value
        row["Capitale Totale"] = total
        rows.append(row)

    return pd.DataFrame(rows)
