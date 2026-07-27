import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import *

conn = get_db()
portfolio = load_portfolio(conn)

isin_to_name = {info["isin"]: name for name, info in portfolio.items()}

# --------------------------
# Streamlit layout
# --------------------------
st.set_page_config(page_title="Portfolio Tracker", layout="wide")
# Centered title
st.markdown(
    "<h1 style='text-align: center; font-size:45px; font-weight:bold;'>📊 Portfolio Tracker</h1>",
    unsafe_allow_html=True
)

link_col1, link_col2 = st.columns(2)
with link_col1:
    st.page_link("pages/3_Add_Investment.py", label="Add Investment", icon="➕")
with link_col2:
    st.page_link("pages/4_Search_New_Investment.py", label="Search New Investment", icon="🔍")

st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

portfolio_choice = list(portfolio.keys())
# Define min and max dates for "All Period"
min_date = datetime(2021, 4, 2)
max_date = datetime.today()

# Sidebar: date range options
st.sidebar.subheader("Select Date Range")
date_option = st.sidebar.selectbox(
    "Period",
    options=["All Period", "Year-to-Date (YTD)", "1 Year", "3 Years", "Custom"]
)

# Determine start and end dates based on selection
if date_option == "All Period":
    start_date = min_date
    end_date = max_date
elif date_option == "Year-to-Date (YTD)":
    start_date = datetime(datetime.today().year, 1, 1)
    end_date = max_date
elif date_option == "1 Year":
    start_date = max_date - timedelta(days=365)
    end_date = max_date
elif date_option == "3 Years":
    start_date = max_date - timedelta(days=365 * 3)
    end_date = max_date
else:  # Custom
    start_date = st.sidebar.date_input("Start Date", value=min_date, min_value=min_date, max_value=max_date)
    end_date = st.sidebar.date_input("End Date", value=max_date, min_value=min_date, max_value=max_date)

# --------------------------
# Load trades
# --------------------------
# Recover historical data from Yahoo
dati_storici = get_yahoo_data(portfolio)

# Build trades DataFrame from the database
df_trades = build_df_trades(conn, dati_storici, portfolio)
dati_storici_merged = add_csv_histories(conn,
                                        df_trades,
                                        portfolio,
                                        dati_storici,
                                        isin_to_name)

# --------------------------
# Portfolio summary
# --------------------------
df_portfolio, totale = compute_portfolio_value(portfolio,
                                               df_trades,
                                               dati_storici_merged)

# --------------------------
# Top-level stats (for the cards)
# --------------------------
total_daily_change = (
    df_portfolio["Shares"] * (df_portfolio["Last Value"] - df_portfolio["Penultimate Value"])
).sum()

# Full (unfiltered) time series - reused for both the gain/loss stat and the chart below
patrimonio_df_full = build_portfolio_timeseries(df_trades, dati_storici_merged, isin_to_name)
total_invested = patrimonio_df_full['Invested'].iloc[-1]
total_value = patrimonio_df_full['Totale'].iloc[-1]
total_gain_loss = total_value - total_invested
pct_gain_loss = (total_gain_loss / total_invested * 100) if total_invested != 0 else 0

# Best / worst performer year-to-date (NAV-based, unaffected by contribution timing)
ytd_perf = {}
for fund_name in portfolio:
    nav_df = dati_storici_merged.get(fund_name)
    if nav_df is not None:
        r = ytd_return(nav_df)
        if r is not None:
            ytd_perf[fund_name] = r

if ytd_perf:
    best_fund = max(ytd_perf, key=ytd_perf.get)
    worst_fund = min(ytd_perf, key=ytd_perf.get)
    best_pct = ytd_perf[best_fund]
    worst_pct = ytd_perf[worst_fund]
else:
    best_fund = worst_fund = None
    best_pct = worst_pct = None

# --------------------------
# Stat cards
# --------------------------
inject_stat_card_css()

card1, card2, card3, card4 = st.columns(4)

with card1:
    arrow = "▲" if total_daily_change >= 0 else "▼"
    st.markdown(stat_card(
        "💰", "Total Value", format_eur(totale),
        f"{arrow} {format_eur(total_daily_change, 2)} today",
        "good" if total_daily_change >= 0 else "bad"
    ), unsafe_allow_html=True)

with card2:
    st.markdown(stat_card(
        "📈", "Total Gain/Loss", format_eur(total_gain_loss),
        f"{pct_gain_loss:+.2f}%".replace(".", ","),
        "good" if total_gain_loss >= 0 else "bad"
    ), unsafe_allow_html=True)

with card3:
    if best_fund:
        st.markdown(stat_card(
            "🏆", "Best Performer (YTD)", best_fund,
            f"{best_pct:+.2f}%".replace(".", ","),
            "good" if best_pct >= 0 else "bad"
        ), unsafe_allow_html=True)
    else:
        st.markdown(stat_card("🏆", "Best Performer (YTD)", "N/A"), unsafe_allow_html=True)

with card4:
    if worst_fund:
        st.markdown(stat_card(
            "📉", "Worst Performer (YTD)", worst_fund,
            f"{worst_pct:+.2f}%".replace(".", ","),
            "good" if worst_pct >= 0 else "bad"
        ), unsafe_allow_html=True)
    else:
        st.markdown(stat_card("📉", "Worst Performer (YTD)", "N/A"), unsafe_allow_html=True)

st.markdown("<div style='height:24px'></div>", unsafe_allow_html=True)

df_portfolio_display = df_portfolio.copy()
df_portfolio_display["Shares"] = df_portfolio_display["Shares"].apply(lambda x: format_number(x, 3))
df_portfolio_display["Value"] = df_portfolio_display["Last Value"].apply(lambda x: format_eur(x, 2))

def color_change(val):
    if val == "N/A":
        return ''
    is_negative = val.startswith("€ -") or val.startswith("-")
    if is_negative:
        return 'background-color: #F7E1E1; color: #B23434; font-weight: bold'
    else:
        return 'background-color: #DCEFE2; color: #146138; font-weight: bold'


# Initialize the per-fund columns this loop fills in
df_portfolio_display['Total Gain/Loss'] = 0.0
df_portfolio_display['Total % Gain/Loss'] = 0.0
df_portfolio_display['Yearly % Gain/Loss'] = None

for fund_name in df_portfolio_display['Name']:
    isin = portfolio[fund_name]['isin']
    trades_fund = df_trades[df_trades['ISIN'] == isin]

    # Build time series for this fund only
    ts_fund = build_portfolio_timeseries(
        trades_fund,
        dati_storici_merged,
        {isin: fund_name}
    )

    # Total Gain/Loss = last value in GainLoss series
    fund_total_gain_loss = ts_fund['GainLoss'].iloc[-1]
    invested = ts_fund['Invested'].iloc[-1]
    percentage_gain_loss = (fund_total_gain_loss / invested * 100) if invested != 0 else 0

    # Yearly % Gain/Loss = annualized (CAGR) return since the fund's first purchase
    first_purchase_date = trades_fund['purchase_date'].min()
    yearly_pct = annualized_return(dati_storici_merged[fund_name], first_purchase_date)

    # Assign to the correct row
    df_portfolio_display.loc[df_portfolio_display['Name'] == fund_name,
                              'Total Gain/Loss'] = fund_total_gain_loss
    df_portfolio_display.loc[df_portfolio_display['Name'] == fund_name,
                              'Total % Gain/Loss'] = percentage_gain_loss
    df_portfolio_display.loc[df_portfolio_display['Name'] == fund_name,
                              'Yearly % Gain/Loss'] = yearly_pct

df_portfolio_display.sort_values(
    "Total Gain/Loss", ascending=False, inplace=True
    )
df_portfolio_display["Total"] = df_portfolio_display["Total Value"].apply(format_eur)
df_portfolio_display["Total Gain/Loss"] = df_portfolio_display["Total Gain/Loss"].apply(format_eur)
df_portfolio_display["Total % Gain/Loss"] = df_portfolio_display["Total % Gain/Loss"].apply(
    lambda x: f"{x:+.2f}%".replace(".", ","))
df_portfolio_display["Yearly % Gain/Loss"] = df_portfolio_display["Yearly % Gain/Loss"].apply(
    lambda x: f"{x:+.2f}%".replace(".", ",") if x is not None else "N/A")

df_portfolio_display = df_portfolio_display[["Name",
                                             "Shares",
                                             "Value",
                                             "Total",
                                             "Total Gain/Loss",
                                             "Total % Gain/Loss",
                                             "Yearly % Gain/Loss",]
                                             ].reset_index(drop=True)

st.dataframe(
    df_portfolio_display.style.map(
        color_change, subset=['Total Gain/Loss', 'Total % Gain/Loss', 'Yearly % Gain/Loss'])
        )

# --------------------------
# Portfolio time series
# --------------------------
patrimonio_df = patrimonio_df_full[(patrimonio_df_full.index >= pd.to_datetime(start_date)) &
                              (patrimonio_df_full.index <= pd.to_datetime(end_date))].copy()
patrimonio_df.reset_index(inplace=True)
patrimonio_df.rename(columns={"index": "Date"}, inplace=True)



import numpy as np

# Make copies to avoid modifying the original
df_plot = patrimonio_df.copy()

# Gain: Totale above Invested
df_plot['Gain'] = np.where(
    df_plot['Totale'] >= df_plot['Invested'],
    df_plot['Totale'], np.nan
    )

df_plot['Invested_Gain'] = np.where(
    df_plot['Totale'] >= df_plot['Invested'],
    df_plot['Invested'], np.nan
    )

# Loss: Totale below Invested
df_plot['Loss'] = np.where(
    df_plot['Totale'] < df_plot['Invested'],
    df_plot['Totale'], np.nan
    )

df_plot['Invested_Loss'] = np.where(
    df_plot['Totale'] < df_plot['Invested'],
    df_plot['Invested'], np.nan
    )

import altair as alt

st.subheader("")
st.markdown(
    f"<p style='text-align: center; font-size:40px; font-weight:bold;'>📈 Portfolio Over Time</p>",
    unsafe_allow_html=True
)

# --------------------------
# Gain/Loss over the selected period (same calc as each individual fund below)
# --------------------------
period_start_val = df_plot['Totale'].iloc[0]
period_end_val = df_plot['Totale'].iloc[-1]

period_start_invested = df_plot['Invested'].iloc[0]
period_end_invested = df_plot['Invested'].iloc[-1]
period_invested_during = period_end_invested - period_start_invested

period_abs_perf = (period_end_val - period_end_invested) - (period_start_val - period_start_invested)

if period_end_val == 0:
    period_pct_perf = 0
elif period_invested_during == 0:
    period_pct_perf = (period_end_val - period_start_val) / period_start_val * 100
else:
    period_pct_perf = (period_end_val - period_start_val - period_invested_during) / (period_end_val - period_invested_during) * 100

period_is_gain = period_abs_perf >= 0
period_color = "#248F52" if period_is_gain else "#B23434"
st.markdown(
    f"<h4 style='text-align: center; color:{period_color};'>"
    f"{'Gain' if period_is_gain else 'Loss'}: {period_abs_perf:,.2f} €  ({period_pct_perf:+.2f}%)"
    f"</h4>",
    unsafe_allow_html=True
)

base = alt.Chart(df_plot).encode(x='Date:T')

total_line = base.mark_line(color='#248F52', strokeWidth=2.5).encode(
    y=alt.Y('Totale:Q', title='Value [€]'),
    tooltip=['Date:T','Totale:Q','Invested:Q','GainLoss:Q']
)
invested_line = base.mark_line(color='#C1690E', strokeWidth=2, strokeDash=[2, 3]).encode(
    y=alt.Y('Invested:Q', title='Value [€]')
)
gain = base.mark_area(opacity=0.25, color='#1E8449').encode(
    y=alt.Y('Invested_Gain:Q', title='Value [€]'),
    y2='Gain:Q'
)
loss = base.mark_area(opacity=0.22, color='#B23434').encode(
    y=alt.Y('Loss:Q', title='Value [€]'),
    y2='Invested_Loss:Q'
)

# Combine everything, make interactive
st.altair_chart((total_line + invested_line + gain + loss).interactive(), width='stretch')


# --------------------------
# Individual funds
# --------------------------
st.subheader("🏦 Individual Funds")
for fund in portfolio_choice:
    st.markdown(f"### {fund}")
    isin = portfolio[fund]["isin"]
    trades_single = df_trades[df_trades["ISIN"] == isin]

    # Build portfolio time series
    single_df = build_portfolio_timeseries(trades_single, dati_storici_merged, {isin: fund})
    single_df = single_df[(single_df.index >= pd.to_datetime(start_date)) &
                          (single_df.index <= pd.to_datetime(end_date))].copy()
    single_df.reset_index(inplace=True)
    single_df.rename(columns={"index": "Date"}, inplace=True)

    # Compute invested per fund
    invested_series = pd.Series(0.0, index=single_df.index)
    for _, row in trades_single.iterrows():
        purchase_date = row["purchase_date"]
        shares = row["shares"]
        nav = dati_storici_merged[fund].loc[dati_storici_merged[fund].index >= purchase_date]["Close"].iloc[0]
        if shares > 0:
            invested_series.loc[single_df['Date'] >= purchase_date] += shares * nav
    single_df["Invested"] = invested_series.values

    # --------------------------
    # Compute Gain/Loss columns
    # --------------------------
    import numpy as np
    single_df['Gain'] = np.where(single_df[fund] >= single_df['Invested'], single_df[fund], np.nan)
    single_df['Invested_Gain'] = np.where(single_df[fund] >= single_df['Invested'], single_df['Invested'], np.nan)
    single_df['Loss'] = np.where(single_df[fund] < single_df['Invested'], single_df[fund], np.nan)
    single_df['Invested_Loss'] = np.where(single_df[fund] < single_df['Invested'], single_df['Invested'], np.nan)

    # --------------------------
    # Altair chart
    # --------------------------
    base_fund = alt.Chart(single_df).encode(x='Date:T')
    total_line_fund = base_fund.mark_line(color='#248F52', strokeWidth=2.5).encode(
        y=alt.Y(f'{fund}:Q', title='Value [€]'),
        tooltip=['Date:T', f'{fund}:Q']
    )
    invested_line_fund = base_fund.mark_line(color='#C1690E', strokeWidth=2, strokeDash=[2, 3]).encode(
        y=alt.Y('Invested:Q', title='Value [€]')
    )
    gain_fund = base_fund.mark_area(opacity=0.25, color='#1E8449').encode(
        y=alt.Y('Invested_Gain:Q', title='Value [€]'),
        y2='Gain:Q'
    )
    loss_fund = base_fund.mark_area(opacity=0.22, color='#B23434').encode(
        y=alt.Y('Loss:Q', title='Value [€]'),
        y2='Invested_Loss:Q'
    )

    # --------------------------
    # Compute performance (adjusted for invested capital)
    # --------------------------
    start_val = single_df[fund].iloc[0]
    end_val = single_df[fund].iloc[-1]

    start_invested = single_df["Invested"].iloc[0]
    end_invested = single_df["Invested"].iloc[-1]
    invested_during_period = end_invested-start_invested

    # Absolute profit relative to invested capital
    abs_perf = (end_val - end_invested) - (start_val - start_invested)

    if end_val == 0:
        pct_perf = 0
    elif invested_during_period == 0:
        pct_perf = (end_val - start_val) / start_val * 100
    else:
        pct_perf = (end_val - start_val - invested_during_period) / (end_val - invested_during_period) * 100


    # Centered + colored text
    is_gain = abs_perf >= 0
    color = "#248F52" if is_gain else "#B23434"
    st.markdown(
        f"<h4 style='text-align: center; color:{color};'>"
        f"{'Gain' if is_gain else 'Loss'}: {abs_perf:,.2f} €  ({pct_perf:+.2f}%)"
        f"</h4>",
        unsafe_allow_html=True
    )
    st.altair_chart((total_line_fund + invested_line_fund + gain_fund + loss_fund).interactive(), width='stretch')

conn.close()
