from functions import *
from portfolio_config import portfolio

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


portfolio_choice = list(portfolio.keys())
# Define min and max dates for "All Period"
min_date = datetime(2021, 4, 2)
max_date = datetime.today()

# Sidebar: date range options
st.sidebar.subheader("Select Date Range")
date_option = st.sidebar.selectbox(
    "Period",
    options=["All Period", "Year-to-Date (YTD)", "Custom"]
)

# Determine start and end dates based on selection
if date_option == "All Period":
    start_date = min_date
    end_date = max_date
elif date_option == "Year-to-Date (YTD)":
    start_date = datetime(datetime.today().year, 1, 1)
    end_date = max_date
else:  # Custom
    start_date = st.sidebar.date_input("Start Date", value=min_date, min_value=min_date, max_value=max_date)
    end_date = st.sidebar.date_input("End Date", value=max_date, min_value=min_date, max_value=max_date)
    
# --------------------------
# Load trades CSV
# --------------------------
csv_path = "data/acquisti_shares_new.csv"
# Recover historical data from Yahoo
dati_storici = get_yahoo_data(portfolio)

# Build trades DataFrame from CSV
df_trades = build_df_trades(csv_path, dati_storici, portfolio)
dati_storici_merged = add_csv_histories(df_trades, 
                                        portfolio, 
                                        dati_storici, 
                                        isin_to_name)

# --------------------------
# Portfolio summary
# --------------------------
df_portfolio, totale = compute_portfolio_value(portfolio, 
                                               df_trades, 
                                               dati_storici_merged)
# Format the "Valore Totale" column as e.g., 35.000 €
df_portfolio_display = df_portfolio.copy()
df_portfolio_display["Total Value"] = df_portfolio_display["Total Value"].apply(
    lambda x: f"€ {x:,.0f}".replace(",", ".")
    )
df_portfolio_display["Last Value"] = df_portfolio_display["Last Value"].apply(
    lambda x: f"€ {x:,.2f}".replace(".", ",")
    )
df_portfolio_display["Daily Change"] = (
    df_portfolio["Shares"]*
    (df_portfolio["Last Value"] - df_portfolio["Penultimate Value"])
    )

df_portfolio_display["Daily Change"] = df_portfolio_display[
    "Daily Change"].apply(
        lambda x: f"€ {x:,.2f}".replace(".", ",")
        )

st.markdown(
    "<h3 style='text-align: center'>💰 Current Portfolio Value</h3>",
    unsafe_allow_html=True
)
st.markdown(
    f"<p style='text-align: center; font-size:40px; font-weight:bold; color:darkgreen;'> {totale:,.0f} €</p>".replace(",", "."),
    unsafe_allow_html=True
)

def color_change(val):
    if val.startswith("€ -"):
        return 'background-color: #FF6961; color: darkred; font-weight: bold'  # rosso pastello
    else:
        return 'background-color: #77DD77; color: darkgreen; font-weight: bold'  # verde pastello




# Initialize Total Gain/Loss column
df_portfolio_display['Total Gain/Loss'] = 0.0

for fund_name in df_portfolio_display['Name']:
    # Build time series for this fund only
    ts_fund = build_portfolio_timeseries(
        df_trades[df_trades['ISIN'] == portfolio[fund_name]['isin']],
        dati_storici_merged,
        {portfolio[fund_name]['isin']: fund_name}
    )
    
    # Total Gain/Loss = last value in GainLoss series
    total_gain_loss = ts_fund['GainLoss'].iloc[-1]
    invested = ts_fund['Invested'].iloc[-1]
    percentage_gain_loss = (total_gain_loss / invested * 100) if invested != 0 else 0
    # Assign to the correct row
    df_portfolio_display.loc[df_portfolio_display['Name'] == fund_name,
                              'Total Gain/Loss'] = total_gain_loss
    df_portfolio_display.loc[df_portfolio_display['Name'] == fund_name,
                              'Percentage Gain/Loss'] = percentage_gain_loss

df_portfolio_display.sort_values(
    "Total Gain/Loss", ascending=False, inplace=True
    )
df_portfolio_display["Total Gain/Loss"] = df_portfolio_display["Total Gain/Loss"].apply(
    lambda x: f"€ {x:,.0f}".replace(".", ",")
    )

df_portfolio_display["Percentage Gain/Loss"] = df_portfolio_display["Percentage Gain/Loss"].apply(
    lambda x: f"{x:,.2f}%".replace(".", ","))

df_portfolio_display = df_portfolio_display[["Name", 
                                             "Last Value", 
                                             "Daily Change",  
                                             "Total Value", 
                                             "Total Gain/Loss",
                                             "Percentage Gain/Loss",]
                                             ].reset_index(drop=True)

st.dataframe(
    df_portfolio_display.style.applymap(
        color_change, subset=['Total Gain/Loss'])
        )

# --------------------------
# Portfolio time series
# --------------------------
patrimonio_df = build_portfolio_timeseries(df_trades,
                                           dati_storici_merged, 
                                           isin_to_name)

patrimonio_df = patrimonio_df[(patrimonio_df.index >= pd.to_datetime(start_date)) &
                              (patrimonio_df.index <= pd.to_datetime(end_date))].copy()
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

# --------------------------
# Compute Total Portfolio Gain/Loss
# --------------------------
# Build full time series of portfolio
patrimonio_df = build_portfolio_timeseries(df_trades,
                                           dati_storici_merged, 
                                           isin_to_name)

# Get latest totals
total_invested = patrimonio_df['Invested'].iloc[-1]
total_value = patrimonio_df['Totale'].iloc[-1]
total_gain_loss = total_value - total_invested
pct_gain_loss = (total_gain_loss / total_invested * 100) if total_invested != 0 else 0

color = "darkgreen" if total_gain_loss >= 0 else "darkred"
st.markdown(
    f"<p style='text-align:center; font-size:30px; font-weight:bold; color:{color};'>"
    f"Total Gain/Loss: {total_gain_loss:,.0f} € ({pct_gain_loss:,.2f}%)</p>".replace(",", "."),
    unsafe_allow_html=True
)

import altair as alt

st.subheader("")
st.markdown(
    f"<p style='text-align: center; font-size:40px; font-weight:bold;'>📈 Portfolio Over Time</p>",
    unsafe_allow_html=True
)



base = alt.Chart(df_plot).encode(x='Date:T')

total_line = base.mark_line(color='blue').encode(
    y=alt.Y('Totale:Q', title='Value [€]'),
    tooltip=['Date:T','Totale:Q','Invested:Q','GainLoss:Q']
)
invested_line = base.mark_line(color='orange').encode(
    y=alt.Y('Invested:Q', title='Value [€]')
)
gain = base.mark_area(opacity=0.3, color='green').encode(
    y=alt.Y('Invested_Gain:Q', title='Value [€]'),
    y2='Gain:Q'
)
loss = base.mark_area(opacity=0.3, color='red').encode(
    y=alt.Y('Loss:Q', title='Value [€]'),
    y2='Invested_Loss:Q'
)

# Combine everything, make interactive
st.altair_chart((total_line + invested_line + gain + loss).interactive(), use_container_width=True)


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
    total_line_fund = base_fund.mark_line(color='blue').encode(
        y=alt.Y(f'{fund}:Q', title='Value [€]'),
        tooltip=['Date:T', f'{fund}:Q']
    )
    invested_line_fund = base_fund.mark_line(color='orange').encode(
        y=alt.Y('Invested:Q', title='Value [€]')
    )
    gain_fund = base_fund.mark_area(opacity=0.3, color='green').encode(
        y=alt.Y('Invested_Gain:Q', title='Value [€]'),
        y2='Gain:Q'
    )
    loss_fund = base_fund.mark_area(opacity=0.3, color='red').encode(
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
    color = "green" if abs_perf >= 0 else "red"
    st.markdown(
        f"<h4 style='text-align: center; color:{color};'>"
        f"{'Gain' if color == 'green' else 'Loss'}: {abs_perf:,.2f} €  ({pct_perf:+.2f}%)"
        f"</h4>",
        unsafe_allow_html=True
    )
    st.altair_chart((total_line_fund + invested_line_fund + gain_fund + loss_fund).interactive(), use_container_width=True)
    st.write(f"invested in timeframe: {invested_during_period}, start_value = {start_val}, end_value = {end_val}" )