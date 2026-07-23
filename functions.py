import os
import json
import html
import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta
import altair as alt
import matplotlib.pyplot as plt


# ----------------------
# 0. Portfolio config (fund/ISIN mapping) - read/write, not import-cached
# ----------------------
def load_portfolio(path="portfolio_config.json"):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_portfolio(portfolio, path="portfolio_config.json"):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(portfolio, f, indent=4, ensure_ascii=False)
        f.write("\n")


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
# 2. Load CSV & merge
# ----------------------
def merge_csv_history(info, df_yf):
    isin = info["isin"]

    # Read CSV
    df_csv = pd.read_csv(f"data/{isin}_history.csv")
    df_csv["Date"] = pd.to_datetime(df_csv["Date"])
    df_csv.set_index("Date", inplace=True)
    df_csv.sort_index(inplace=True)

    # Keep only relevant period
    df_csv = df_csv[(df_csv.index < "2023-01-01") & (df_csv.index > "2020-12-30")]
    df_csv.rename(columns={"NAV": "Close"}, inplace=True)

    # Fix decimal separator
    df_csv["Close"] = df_csv["Close"].astype(str).str.replace(",", ".", regex=False).astype(float)

    # Remove timezone if present
    if df_yf.index.tz is not None:
        df_yf = df_yf.copy()
        df_yf.index = df_yf.index.tz_localize(None)

    # Merge CSV + Yahoo
    df_merged = pd.merge(
        df_csv, df_yf,
        left_index=True, right_index=True,
        how="outer", suffixes=("_CSV", "_YF")
    ).sort_index()

    df_merged["Close"] = df_merged["Close_CSV"].combine_first(df_merged["Close_YF"])
    df_merged = df_merged[["Close"]]

    return df_merged

def add_csv_histories(df_trades, portfolio, dati_storici, isin_to_name):
    # Trova i fondi con almeno un acquisto prima del 2023
    fondi_pre_2023 = []
    for isin, nome in isin_to_name.items():
        acquisti = df_trades[df_trades["ISIN"] == isin]
        if not acquisti.empty:
            min_date = acquisti["purchase_date"].min()
            if min_date.year < 2023:
                fondi_pre_2023.append(nome)

    # Aggiunge CSV storico se disponibile
    for nome in fondi_pre_2023:
        dati_storici[nome] = merge_csv_history(portfolio[nome], dati_storici[nome])

    return dati_storici

def build_df_trades(csv_path, dati_storici, portfolio):
    """
    Build a df_trades DataFrame from a CSV with shares, converting to prices using NAVs.

    Args:
        csv_path (str): path to CSV with columns ['purchase_date', 'ISIN', 'shares'].
        dati_storici (dict): dict of {fund_name: DataFrame with 'Close'}.
        portfolio (dict): dict of {fund_name: {'isin': ..., 'ticker': ...}}.

    Returns:
        pd.DataFrame: df_trades with columns ['purchase_date', 'ISIN', 'shares', 'price'].
    """
    # Load CSV
    df_trades = pd.read_csv(csv_path, sep=';')
    df_trades["purchase_date"] = pd.to_datetime(df_trades["purchase_date"],dayfirst=True)
    df_trades["shares"] = df_trades["shares"].astype(str).str.replace(",", ".").astype(float)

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
def get_nav_history(fund_name, portfolio, start="2020-01-01"):
    """
    NAV history for a single fund: Yahoo data, merged with the local
    <ISIN>_history.csv backfill if one exists for that fund.
    """
    info = portfolio[fund_name]
    df = yf.Ticker(info["ticker"]).history(start=start)[["Close"]]
    if not df.empty and df.index.tz is not None:
        df.index = df.index.tz_localize(None)

    history_path = f"data/{info['isin']}_history.csv"
    if os.path.exists(history_path):
        df = merge_csv_history(info, df)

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


def format_shares(shares):
    """Match the trades CSV's existing number style: comma decimal, no trailing zeros."""
    s = f"{shares:.4f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def append_trade(csv_path, purchase_date, isin, shares):
    """Append one trade row, matching the CSV's existing date/delimiter/decimal conventions."""
    date_str = pd.to_datetime(purchase_date).strftime("%d/%m/%Y")
    line = f"{date_str};{isin};{format_shares(shares)}"

    with open(csv_path, "a", encoding="utf-8", newline="") as f:
        f.write(f"\r\n{line}")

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


def portfolio_correlations(candidate_close, portfolio, min_overlap_days=20):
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
            nav_df = get_nav_history(fund_name, portfolio)
        except Exception:
            continue
        fund_returns = nav_df["Close"].pct_change().dropna().rename("fund")
        aligned = pd.concat([candidate_returns, fund_returns], axis=1, join="inner").dropna()
        if len(aligned) >= min_overlap_days:
            results[fund_name] = (aligned["candidate"].corr(aligned["fund"]), len(aligned))
    return results


# ----------------------
# UI helpers - shared "stat card" tiles used on the Portfolio and Search pages
# ----------------------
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
