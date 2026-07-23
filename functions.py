import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime
import altair as alt
import matplotlib.pyplot as plt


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
    plt.plot(patrimonio_df.index, patrimonio_df["Totale"], label="Valore di Mercato", color="blue", linewidth=2)
    plt.plot(patrimonio_df.index, patrimonio_df["Invested"], label="Capitale Investito", color="orange", linewidth=2)
    plt.fill_between(
        patrimonio_df.index,
        patrimonio_df["Invested"],
        patrimonio_df["Totale"],
        where=patrimonio_df["Totale"] >= patrimonio_df["Invested"],
        interpolate=True, color="green", alpha=0.3, label="Gain"
    )
    plt.fill_between(
        patrimonio_df.index,
        patrimonio_df["Totale"],
        patrimonio_df["Invested"],
        where=patrimonio_df["Totale"] < patrimonio_df["Invested"],
        interpolate=True, color="red", alpha=0.3, label="Loss"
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
        plt.plot(patrimonio_df.index, patrimonio_df[fund], label=f"{fund} Value", color="blue", linewidth=2)

        # Plot invested for this fund
        plt.plot(patrimonio_df.index, invested_series, label=f"{fund} Invested", color="orange", linewidth=2, linestyle="--")

        # Gain/Loss shading
        plt.fill_between(
            patrimonio_df.index,
            invested_series,
            patrimonio_df[fund],
            where=patrimonio_df[fund] >= invested_series,
            interpolate=True, color="green", alpha=0.3, label="Gain"
        )
        plt.fill_between(
            patrimonio_df.index,
            patrimonio_df[fund],
            invested_series,
            where=patrimonio_df[fund] < invested_series,
            interpolate=True, color="red", alpha=0.3, label="Loss"
        )

        plt.title(f"{fund} – Performance vs Invested")
        plt.xlabel("Date")
        plt.ylabel("Value (€)")
        plt.legend()
        plt.grid(True)
        plt.tight_layout()
        plt.show()
