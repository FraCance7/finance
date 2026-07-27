import os
import sys
from datetime import date

import pandas as pd
import streamlit as st
import altair as alt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import *

st.set_page_config(page_title="Net Worth", layout="wide")
st.markdown("<style>.block-container { padding-top: 2rem; }</style>", unsafe_allow_html=True)
st.markdown(
    "<h1 style='text-align: center; font-size:45px; font-weight:bold;'>🏛️ Net Worth</h1>",
    unsafe_allow_html=True
)

conn = get_budget_db()
budget_config = load_budget_config(conn)
mortgage_config = load_mortgage_config(conn)
projection_config = load_projection_config(conn)
liquidity_df = load_liquidity_history(conn)

# --------------------------
# Live investments total (from the existing Portfolio tracker - no duplicate
# per-fund detail here, that lives on the Portfolio page)
# --------------------------
portfolio = load_portfolio()
isin_to_name = {info["isin"]: name for name, info in portfolio.items()}
dati_storici = get_yahoo_data(portfolio)
df_trades = build_df_trades("data/acquisti_shares_new.csv", dati_storici, portfolio)
dati_storici_merged = add_csv_histories(df_trades, portfolio, dati_storici, isin_to_name)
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

# --------------------------
# Projection
# --------------------------
st.subheader("📈 Investment Projection")

if not projection_config:
    st.info("No projection settings configured yet.")
else:
    # Reserve a spot for the year picker + Projected Capital card - filled in after
    # proj_table is built below, so it reflects the live rate sliders while still
    # rendering right under the title.
    projected_capital_placeholder = st.container()
    st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)

    invested_bucket_names_proj = [name for name, b in budget_config["savings_buckets"].items() if b["invested"]]
    live_rates = {}
    live_contributions = {}
    if invested_bucket_names_proj:
        default_rate = projection_config["expected_return_rate"]
        bucket_alloc_rates_proj = resolve_bucket_rates(budget_config, risparmio(budget_config))
        default_contributions = {
            name: bucket_annual_budget(name, budget_config, bucket_alloc_rates_proj)
            for name in invested_bucket_names_proj
        }

        st.caption("Adjust each bucket's yearly investment and expected annual return to see the projection update live.")

        for bucket_name in invested_bucket_names_proj:
            st.markdown(f"**{bucket_name}**")
            amount_col, rate_col = st.columns(2)

            with amount_col:
                default_amount = default_contributions[bucket_name]
                max_amount = float(max(5000.0, ceiling_to(default_amount * 4, 1000)))
                amount = st.slider(
                    "💶 Yearly investment (€)", 0.0, max_amount, float(default_amount),
                    step=100.0, format="€ %.0f", key=f"contribution_slider_{bucket_name}"
                )
                live_contributions[bucket_name] = amount

            with rate_col:
                pct = st.slider(
                    "📈 Expected annual return", 0, 30, int(round(default_rate * 100)),
                    format="%d%%", key=f"rate_slider_{bucket_name}"
                )
                live_rates[bucket_name] = pct / 100.0

            st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

    proj_table = build_projection_table(
        budget_config, projection_config, bucket_rates=live_rates, annual_contributions=live_contributions
    )
    if proj_table.empty:
        with projected_capital_placeholder:
            st.info(
                "No invested buckets configured yet - mark a savings bucket as "
                "'feeds the projection' on the Budget page."
            )
    else:
        available_years = proj_table["Anno"].tolist()
        with projected_capital_placeholder:
            selected_year = st.select_slider(
                "Year", options=available_years, value=available_years[-1], key="projection_year_select"
            )
            selected_capital = proj_table.loc[proj_table["Anno"] == selected_year, "Capitale Totale"].iloc[0]
            st.markdown(stat_card(
                "🔮", f"Projected Capital ({selected_year})", format_eur(selected_capital)
            ), unsafe_allow_html=True)

        invested_buckets = [c for c in proj_table.columns if c not in ("Anno", "Età Edo", "Capitale Totale")]
        series_names = invested_buckets + ["Capitale Totale"]
        series_labels = {"Capitale Totale": "Overall Capital"}

        color_map = {"Overall Capital": "#248F52"}
        other_colors = ["#2E6FC2", "#C1690E", "#9A4A0D", "#6E8078"]
        for i, name in enumerate(invested_buckets):
            color_map[name] = other_colors[i % len(other_colors)]
        color_scale = alt.Scale(domain=list(color_map.keys()), range=list(color_map.values()))

        melted = proj_table.melt(
            id_vars=["Anno", "Età Edo"], value_vars=series_names,
            var_name="Series", value_name="Capitale"
        )
        melted["Series"] = melted["Series"].replace(series_labels)
        melted["Value"] = melted["Capitale"].apply(lambda v: format_eur(v))
        current_year = pd.Timestamp.today().year
        melted["Period"] = melted["Anno"].apply(lambda y: "Actual" if y <= current_year else "Projected")

        tooltip_fields = [
            alt.Tooltip("Series:N", title="Series"),
            alt.Tooltip("Anno:O", title="Year"),
            alt.Tooltip("Value:N", title="Value"),
        ]

        actual_layer = alt.Chart(melted).transform_filter(
            alt.datum.Period == "Actual"
        ).mark_line(strokeWidth=2.5, point=True).encode(
            x=alt.X("Anno:O", title="Year"),
            y=alt.Y("Capitale:Q", title="€"),
            color=alt.Color("Series:N", scale=color_scale,
                             legend=alt.Legend(title=None, orient="bottom", direction="horizontal")),
            tooltip=tooltip_fields
        )
        projected_layer = alt.Chart(melted).transform_filter(
            alt.datum.Period == "Projected"
        ).mark_line(strokeWidth=2.5, point=True, opacity=0.7).encode(
            x=alt.X("Anno:O", title="Year"),
            y=alt.Y("Capitale:Q", title="€"),
            color=alt.Color("Series:N", scale=color_scale, legend=None),
            tooltip=tooltip_fields
        )
        st.altair_chart((actual_layer + projected_layer).interactive(), width='stretch')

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
