import os
import sys
from datetime import date

import pandas as pd
import streamlit as st
import altair as alt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import *
from investment_plan_ui import render_investment_plan

st.set_page_config(page_title="Net Worth", layout="wide")
st.markdown("<style>.block-container { padding-top: 2rem; }</style>", unsafe_allow_html=True)
st.markdown(
    "<h1 style='text-align: center; font-size:45px; font-weight:bold;'>🏛️ Net Worth</h1>",
    unsafe_allow_html=True
)

conn = get_db()
budget_config = load_budget_config(conn)
mortgage_config = load_mortgage_config(conn)
projection_config = load_projection_config(conn)
liquidity_df = load_liquidity_history(conn)

# --------------------------
# Live investments total (from the existing Portfolio tracker - no duplicate
# per-fund detail here, that lives on the Portfolio page)
# --------------------------
portfolio = load_portfolio(conn)
isin_to_name = {info["isin"]: name for name, info in portfolio.items()}
dati_storici = get_yahoo_data(portfolio)
df_trades = build_df_trades(conn, dati_storici, portfolio)
dati_storici_merged = add_csv_histories(conn, df_trades, portfolio, dati_storici, isin_to_name)
df_portfolio, investments_total_value = compute_portfolio_value(portfolio, df_trades, dati_storici_merged)
investments_cost_basis = df_trades["price"].sum()
investments_net = net_of_tax_value(investments_total_value, investments_cost_basis)

total_liq = total_liquidity(liquidity_df)

if mortgage_config:
    term_months = mortgage_config["loan_term_years"] * 12
    house_value = current_house_value(mortgage_config)
    payment = monthly_payment(mortgage_config["loan_principal"], mortgage_config["loan_annual_rate"], term_months)
    months_paid = min(datedif_months(mortgage_config["loan_start_date"]), term_months)
    rem_principal = mortgage_remaining_principal(payment, mortgage_config["loan_annual_rate"], term_months, months_paid)
    rem_interest = mortgage_remaining_interest(payment, term_months, months_paid, rem_principal)
    next_interest, next_principal = next_payment_split(payment, rem_principal, mortgage_config["loan_annual_rate"])
    home_equity = house_value - rem_principal
else:
    term_months = payment = months_paid = rem_principal = rem_interest = 0
    next_interest = next_principal = house_value = home_equity = 0.0

net_worth = total_liq + investments_net + home_equity

# --------------------------
# Stat cards
# --------------------------
inject_stat_card_css()
st.markdown(stat_card("🏛️", "Total Net Worth", format_eur(net_worth)), unsafe_allow_html=True)

st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)

def _pct_of_net_worth(value):
    return f"{value / net_worth * 100:.1f}% of net worth" if net_worth else None

c2, c3, c4 = st.columns(3)
with c2:
    st.markdown(stat_card(
        "💧", "Liquidity", format_eur(total_liq), delta=_pct_of_net_worth(total_liq)
    ), unsafe_allow_html=True)
with c3:
    st.markdown(stat_card(
        "📈", "Investments (net of tax)", format_eur(investments_net), delta=_pct_of_net_worth(investments_net)
    ), unsafe_allow_html=True)
with c4:
    st.markdown(stat_card(
        "🏠", "Home Equity", format_eur(home_equity), delta=_pct_of_net_worth(home_equity)
    ), unsafe_allow_html=True)

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

render_investment_plan(conn, projection_config, budget_config)

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

# --------------------------
# Mortgage
# --------------------------
st.subheader("🏠 Mortgage")
if not mortgage_config:
    st.info("No mortgage set up yet. Add your loan details in **Edit mortgage settings** below.")
else:
    inject_stat_card_css()
    m1, m2, m3 = st.columns(3)
    with m1:
        st.markdown(stat_card("🏠", "House Value", format_eur(house_value)), unsafe_allow_html=True)
    with m2:
        st.markdown(stat_card("🏦", "Remaining Principal", format_eur(rem_principal)), unsafe_allow_html=True)
    with m3:
        st.markdown(stat_card("📉", "Remaining Interest", format_eur(rem_interest)), unsafe_allow_html=True)

    st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)

    m4, m5, m6 = st.columns(3)
    with m4:
        st.markdown(stat_card("💶", "Monthly Payment (Rata)", format_eur(payment, 2)), unsafe_allow_html=True)
    with m5:
        st.markdown(stat_card(
            "🗓️", "Months Paid / Remaining", f"{months_paid} / {max(term_months - months_paid, 0)}"
        ), unsafe_allow_html=True)
    with m6:
        st.markdown(stat_card(
            "🔀", "Next Payment (Interest / Principal)",
            f"{format_eur(next_interest, 2)} / {format_eur(next_principal, 2)}"
        ), unsafe_allow_html=True)

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

# --------------------------
# Edit mortgage settings
# --------------------------
with st.expander("🏠 Edit mortgage settings"):
    with st.form("mortgage_form"):
        mc_house_base_price = st.number_input(
            "House base price (€)", min_value=0.0, step=1000.0,
            value=float(mortgage_config["house_base_price"]) if mortgage_config else 0.0
        )
        mc_house_base_index = st.number_input(
            "House base index", min_value=0.01, step=0.1,
            value=float(mortgage_config["house_base_index"]) if mortgage_config else 100.0
        )
        mc_house_current_index = st.number_input(
            "House current index", min_value=0.01, step=0.1,
            value=float(mortgage_config["house_current_index"]) if mortgage_config else 100.0
        )
        mc_loan_principal = st.number_input(
            "Loan principal (€)", min_value=0.0, step=1000.0,
            value=float(mortgage_config["loan_principal"]) if mortgage_config else 0.0
        )
        mc_loan_start_date = st.date_input(
            "Loan start date",
            value=pd.to_datetime(mortgage_config["loan_start_date"]).date() if mortgage_config else date.today()
        )
        mc_loan_term_years = st.number_input(
            "Loan term (years)", min_value=1, step=1,
            value=int(mortgage_config["loan_term_years"]) if mortgage_config else 30
        )
        mc_loan_annual_rate = st.number_input(
            "Loan annual rate", min_value=0.0, step=0.001, format="%.4f",
            value=float(mortgage_config["loan_annual_rate"]) if mortgage_config else 0.02
        )
        mc_save = st.form_submit_button("Save mortgage settings")
    if mc_save:
        save_mortgage_config(conn, {
            "house_base_price": mc_house_base_price, "house_base_index": mc_house_base_index,
            "house_current_index": mc_house_current_index, "loan_principal": mc_loan_principal,
            "loan_start_date": mc_loan_start_date.isoformat(), "loan_term_years": int(mc_loan_term_years),
            "loan_annual_rate": mc_loan_annual_rate,
        })
        st.success("Saved.")
        st.rerun()

conn.close()
