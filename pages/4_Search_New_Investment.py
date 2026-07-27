import os
import re
import sys
from datetime import date, datetime

import pandas as pd
import streamlit as st
import altair as alt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import (
    get_db,
    load_portfolio,
    save_portfolio,
    search_instruments,
    fetch_price_history,
    get_nav_history,
    shares_from_amount,
    append_trade,
    risk_metrics,
    portfolio_correlations,
    total_portfolio_index_series,
    inject_stat_card_css,
    stat_card,
    top_candidate_etfs,
    PINNED_BENCHMARKS,
)

st.set_page_config(page_title="Search New Investment", layout="centered")
st.markdown(
    "<h1 style='text-align: center; font-size:40px; font-weight:bold;'>🔍 Search New Investment</h1>",
    unsafe_allow_html=True
)

ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

conn = get_db()
portfolio = load_portfolio(conn)
isin_to_existing_name = {info["isin"]: name for name, info in portfolio.items()}

query = st.text_input(
    "Search by ISIN or fund/ETF name",
    placeholder="e.g. IE00B4L5Y983 or 'iShares Core MSCI World'",
    key="search_box"
).strip()

st.subheader("💡 Top candidates right now")
st.caption(
    "NASDAQ, S&P 500, MSCI World and the Italian market are always shown for comparison, "
    "plus the best YTD performer from a wider set of well-known, liquid ETFs. "
    "Click a row to research it — a starting point, not a recommendation to buy blindly."
)

with st.spinner("Scanning candidates..."):
    candidates = top_candidate_etfs(n=5, pinned=PINNED_BENCHMARKS)

if not candidates:
    st.warning("Couldn't fetch candidate data right now — try again in a moment.")
else:
    cand_df = pd.DataFrame([
        {"Fund": c["name"], "Ticker": c["ticker"], "YTD": f"{c['pct_change']:+.2f}%".replace(".", ",")}
        for c in candidates
    ])

    def color_pct(val):
        is_negative = val.startswith("-")
        return ('background-color: #F7E1E1; color: #B23434; font-weight: bold' if is_negative
                else 'background-color: #DCEFE2; color: #146138; font-weight: bold')

    def _on_candidate_select():
        state = st.session_state.get("candidates_table") or {}
        rows = state.get("selection", {}).get("rows", [])
        if rows:
            idx = rows[0]
            if 0 <= idx < len(candidates):
                st.session_state["search_box"] = candidates[idx]["ticker"]

    st.dataframe(
        cand_df.style.map(color_pct, subset=["YTD"]),
        hide_index=True,
        width='stretch',
        row_height=32,
        on_select=_on_candidate_select,
        selection_mode="single-row",
        key="candidates_table",
    )

if not query:
    st.info("Type an ISIN or a fund/ETF name above, or click a row above, to see its full analysis.")
    st.stop()

with st.spinner("Searching..."):
    results = search_instruments(query)

if not results:
    st.warning(
        "No matches found on Yahoo Finance. ISIN search works best for "
        "exchange-traded ETFs — mutual funds are often not indexed by ISIN there, "
        "so try searching by fund name instead."
    )
    st.stop()

options = {
    f"{r.get('longname') or r.get('shortname') or r['symbol']} "
    f"({r['symbol']} · {r.get('exchDisp', '?')} · {r.get('typeDisp', '?')})": r
    for r in results
}
choice_label = st.radio("Matches", list(options.keys()))
choice = options[choice_label]
symbol = choice["symbol"]
display_name = choice.get("longname") or choice.get("shortname") or symbol

period_label = st.selectbox("Performance period", ["1y", "3y", "5y", "10y", "max"], index=1)

with st.spinner("Fetching price history..."):
    hist = fetch_price_history(symbol, period_label)

if hist.empty:
    st.warning("No price history available for this instrument yet.")
    st.stop()

start_val = hist["Close"].iloc[0]
end_val = hist["Close"].iloc[-1]
pct_change = (end_val / start_val - 1) * 100
volatility, max_dd = risk_metrics(hist["Close"])

# --------------------------
# Stat cards: total return, volatility, max drawdown
# --------------------------
inject_stat_card_css()
ret_col, vol_col, dd_col = st.columns(3)
with ret_col:
    st.markdown(stat_card(
        "📈", f"Total Return ({period_label})",
        f"{pct_change:+.2f}%".replace(".", ","),
        value_tone="good" if pct_change >= 0 else "bad"
    ), unsafe_allow_html=True)
with vol_col:
    st.markdown(stat_card(
        "📊", f"Volatility ({period_label}, annualized)",
        f"{volatility:.2f}%".replace(".", ",") if volatility is not None else "N/A"
    ), unsafe_allow_html=True)
with dd_col:
    st.markdown(stat_card(
        "📉", f"Max Drawdown ({period_label})",
        f"{max_dd:.2f}%".replace(".", ",") if max_dd is not None else "N/A"
    ), unsafe_allow_html=True)

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

# --------------------------
# Performance graph - always the "compare" chart; with nothing to compare
# against, it just shows the candidate alone.
# --------------------------
st.subheader("📉 Performance")
compare_mode = st.radio(
    "Compare against", ["None", "An existing holding", "Another candidate", "My total portfolio"], horizontal=True
)

series = {display_name: hist["Close"]}

if compare_mode == "An existing holding":
    compare_fund = st.selectbox("Which holding?", list(portfolio.keys()))
    with st.spinner("Fetching..."):
        second_nav = get_nav_history(conn, compare_fund, portfolio)
    if not second_nav.empty:
        series[compare_fund] = second_nav["Close"]

elif compare_mode == "Another candidate":
    compare_query = st.text_input("Search another ISIN or name", key="compare_query").strip()
    if compare_query:
        compare_results = search_instruments(compare_query)
        if not compare_results:
            st.info("No matches found for the comparison search.")
        else:
            compare_options = {
                f"{r.get('longname') or r.get('shortname') or r['symbol']} ({r['symbol']})": r
                for r in compare_results
            }
            compare_choice_label = st.radio("Match", list(compare_options.keys()), key="compare_match")
            compare_choice = compare_options[compare_choice_label]
            with st.spinner("Fetching..."):
                second_hist = fetch_price_history(compare_choice["symbol"], period_label)
            if not second_hist.empty:
                second_label = compare_choice.get("longname") or compare_choice.get("shortname") or compare_choice["symbol"]
                series[second_label] = second_hist["Close"]

elif compare_mode == "My total portfolio":
    st.caption(
        "A fixed-weight backtest of your current holdings (today's shares applied to each "
        "fund's own history) - not distorted by when you actually added money, so it's a "
        "fair comparison against a single fund's own performance."
    )
    with st.spinner("Building your portfolio's blended history..."):
        blended = total_portfolio_index_series(conn, portfolio)
    if blended.empty:
        st.info("Not enough combined history across your holdings yet to build this.")
    else:
        series["My Total Portfolio"] = blended

combined = pd.concat(
    [s.rename(name) for name, s in series.items()], axis=1, join="inner"
).dropna()

if len(combined) < 2:
    st.info("Not enough overlapping history to plot.")
else:
    indexed = (combined / combined.iloc[0] * 100).reset_index()
    series_names = list(series.keys())
    indexed.columns = ["Date"] + series_names

    if len(series_names) == 1:
        chart = alt.Chart(indexed).mark_line(color="#248F52", strokeWidth=2.5).encode(
            x="Date:T",
            y=alt.Y(f"{series_names[0]}:Q", title="Indexed to 100"),
            tooltip=["Date:T", f"{series_names[0]}:Q"]
        ).interactive()
    else:
        melted = indexed.melt(id_vars="Date", var_name="Series", value_name="Indexed")
        chart = alt.Chart(melted).mark_line(strokeWidth=2.5).encode(
            x="Date:T",
            y=alt.Y("Indexed:Q", title="Indexed to 100 at common start"),
            color=alt.Color("Series:N", scale=alt.Scale(range=["#248F52", "#2E6FC2"]),
                             legend=alt.Legend(title=None, orient="bottom", direction="horizontal")),
            tooltip=["Date:T", "Series:N", "Indexed:Q"]
        ).interactive()

    st.altair_chart(chart, width='stretch')

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

# --------------------------
# Diversification check against existing holdings
# --------------------------
st.subheader("Diversification check")
st.caption(
    "How correlated this candidate's daily moves are with what you already own — "
    "a fund highly correlated with an existing holding adds less diversification, "
    "even if its own chart looks great on its own."
)

with st.spinner("Comparing with your holdings..."):
    corr_data = portfolio_correlations(conn, hist["Close"], portfolio)

if not corr_data:
    st.info("Not enough overlapping price history with your current holdings yet to compute this.")
else:
    def similarity_tier(corr):
        if abs(corr) >= 0.7:
            return "High"
        elif abs(corr) >= 0.4:
            return "Moderate"
        else:
            return "Low"

    corr_rows = [
        {"Fund": name, "Correlation": f"{round(corr, 2):+.2f}", "Similarity": similarity_tier(round(corr, 2))}
        for name, (corr, n) in sorted(corr_data.items(), key=lambda kv: kv[1][0], reverse=True)
    ]
    corr_table = pd.DataFrame(corr_rows)

    def color_similarity(val):
        if val == "High":
            return 'background-color: #F7E1E1; color: #B23434; font-weight: bold'
        elif val == "Moderate":
            return 'background-color: #FBE7D6; color: #9A4A0D; font-weight: bold'
        else:
            return 'background-color: #DCEFE2; color: #146138; font-weight: bold'

    st.dataframe(
        corr_table.style.map(color_similarity, subset=["Similarity"]),
        hide_index=True,
        width='stretch'
    )

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

st.subheader("Add to portfolio")
st.caption("Only submitted once you fill this in and confirm below — looking it up doesn't buy anything.")

with st.form("buy_new_form"):
    name = st.text_input("Name to use in your portfolio", value=display_name)
    prefill_isin = query.upper() if ISIN_RE.match(query.upper()) else ""
    isin = st.text_input("ISIN", value=prefill_isin, max_chars=12)
    purchase_date = st.date_input(
        "Purchase date",
        value=date.today(),
        min_value=datetime(2020, 1, 1),
        max_value=date.today(),
    )
    amount_eur = st.number_input(
        "Amount invested (€)", min_value=0.0, step=50.0, format="%.2f"
    )
    submitted = st.form_submit_button("Add fund & record investment")

if submitted:
    name = name.strip()
    isin = isin.strip().upper()

    if not name:
        st.error("Please enter a name for this fund.")
    elif not ISIN_RE.match(isin):
        st.error("That doesn't look like a valid ISIN (12 characters, e.g. IE00B4L5Y983).")
    elif name in portfolio:
        st.error(f"'{name}' already exists in your portfolio. Use the Add Investment page instead.")
    elif isin in isin_to_existing_name:
        st.error(
            f"This ISIN is already tracked as '{isin_to_existing_name[isin]}'. "
            "Use the Add Investment page instead."
        )
    elif amount_eur <= 0:
        st.error("Amount invested must be greater than 0.")
    else:
        portfolio[name] = {"ticker": symbol, "isin": isin}
        save_portfolio(conn, portfolio)

        with st.spinner("Fetching NAV data..."):
            nav_df = get_nav_history(conn, name, portfolio)

        try:
            shares, nav = shares_from_amount(nav_df, purchase_date, amount_eur)
        except ValueError as e:
            st.error(
                f"'{name}' was added to your portfolio, but the investment couldn't be "
                f"recorded: {e} You can retry it from the Add Investment page."
            )
        else:
            append_trade(conn, purchase_date, isin, shares)
            st.success(
                f"Added **{name}** ({symbol} / {isin}) to your portfolio: "
                f"**{shares:,.4f}** shares at NAV **{nav:,.4f} €** "
                f"on {purchase_date.strftime('%d/%m/%Y')} (€{amount_eur:,.2f} invested). "
                "It now appears on the main Portfolio page."
            )

conn.close()
