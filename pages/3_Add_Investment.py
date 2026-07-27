import os
import sys
from datetime import date, datetime

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import get_db, load_portfolio, get_nav_history, shares_from_amount, append_trade

st.set_page_config(page_title="Add Investment", layout="centered")

conn = get_db()
portfolio = load_portfolio(conn)
st.markdown(
    "<h1 style='text-align: center; font-size:40px; font-weight:bold;'>➕ Add Investment</h1>",
    unsafe_allow_html=True
)

with st.form("add_investment_form"):
    fund_name = st.selectbox("Fund / ETF", list(portfolio.keys()))
    purchase_date = st.date_input(
        "Purchase date",
        value=date.today(),
        min_value=datetime(2020, 1, 1),
        max_value=date.today(),
    )
    amount_eur = st.number_input(
        "Amount invested (€)", min_value=0.0, step=50.0, format="%.2f"
    )
    submitted = st.form_submit_button("Add investment")

if submitted:
    if amount_eur <= 0:
        st.error("Amount invested must be greater than 0.")
    else:
        isin = portfolio[fund_name]["isin"]
        with st.spinner("Fetching NAV data..."):
            nav_df = get_nav_history(conn, fund_name, portfolio)

        try:
            shares, nav = shares_from_amount(nav_df, purchase_date, amount_eur)
        except ValueError as e:
            st.error(str(e))
        else:
            append_trade(conn, purchase_date, isin, shares)
            st.success(
                f"Added **{shares:,.4f}** shares of **{fund_name}** "
                f"at NAV **{nav:,.4f} €** on {purchase_date.strftime('%d/%m/%Y')} "
                f"(€{amount_eur:,.2f} invested)."
            )

conn.close()
