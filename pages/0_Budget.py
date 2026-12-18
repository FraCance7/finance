import os
import sys
from datetime import date

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from functions import *

st.set_page_config(page_title="Budget", layout="wide")
st.markdown("<style>.block-container { padding-top: 2rem; }</style>", unsafe_allow_html=True)
st.markdown(
    "<h1 style='text-align: center; font-size:45px; font-weight:bold;'>💶 Budget</h1>",
    unsafe_allow_html=True
)

conn = get_db()
config = load_budget_config(conn)
liquidity_df = load_liquidity_history(conn)
current_year = date.today().year


def _to_editor_df(d, name_col):
    df = pd.DataFrame([{name_col: k, "Amount": v} for k, v in d.items()], columns=[name_col, "Amount"])
    return df.sort_values("Amount", ascending=False, ignore_index=True)


def _from_editor_df(df, name_col):
    out = {}
    for _, row in df.iterrows():
        name = str(row[name_col]).strip()
        if name and name.lower() != "none" and pd.notna(row["Amount"]):
            out[name] = float(row["Amount"])
    return out


def _to_income_editor_df(d):
    df = pd.DataFrame(
        [{"Category": k, "Amount": v["amount"], "13th Month": v["counts_13th"],
          "13th Already in Liquidity": v.get("thirteenth_in_liquidity_year") == current_year}
         for k, v in d.items()],
        columns=["Category", "Amount", "13th Month", "13th Already in Liquidity"]
    )
    return df.sort_values("Amount", ascending=False, ignore_index=True)


def _from_income_editor_df(df):
    out = {}
    for _, row in df.iterrows():
        name = str(row["Category"]).strip()
        if name and name.lower() != "none" and pd.notna(row["Amount"]):
            out[name] = {
                "amount": float(row["Amount"]),
                "counts_13th": bool(row["13th Month"]) if pd.notna(row["13th Month"]) else True,
                "thirteenth_in_liquidity_year": (
                    current_year if pd.notna(row["13th Already in Liquidity"])
                    and bool(row["13th Already in Liquidity"]) else None
                ),
            }
    return out


# Reserve a spot for the summary cards - filled in after the editors below,
# so the cards can reflect live, unsaved edits (execution order, not visual order).
card_placeholder = st.container()
st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)

income_df_initial = _to_income_editor_df(config["income"])
expenses_df_initial = _to_editor_df(config["fixed_expenses"], "Category")
liquidity_df_initial = _to_editor_df(latest_balances(liquidity_df), "Account")
buckets_df_initial = pd.DataFrame(
    [
        {
            "Bucket": name,
            "Monthly Rate": b["monthly_rate"] or 0.0,
            "13th Month %": (b.get("bonus_income_pct", 0.0) or 0.0) * 100,
            "Invested": b["invested"],
        }
        for name, b in config["savings_buckets"].items()
    ],
    columns=["Bucket", "Monthly Rate", "13th Month %", "Invested"]
).sort_values("Monthly Rate", ascending=False, ignore_index=True)

amount_col = st.column_config.NumberColumn("Amount", format="€ %.2f")

with st.expander("Budget Details", expanded=False):
    st.caption("Edit any number below to see the summary update live. Nothing is saved until you click 'Save changes'.")
    st.subheader("Income")
    income_editor = st.data_editor(
        income_df_initial, num_rows="dynamic", hide_index=True, width='stretch',
        column_config={
            "Amount": amount_col,
            "13th Month": st.column_config.CheckboxColumn(
                "13th Month", default=True,
                help="Counts toward the combined salary base used for buckets' 13th-month top-up."
            ),
            "13th Already in Liquidity": st.column_config.CheckboxColumn(
                f"13th already in liquidity ({current_year})", default=False,
                help="Check if this income's 13th-month salary is already included in Current Liquidity. "
                     "It will not be added again to the projected bank account. Applies only to this year; "
                     "annual bucket budgets are unchanged."
            ),
        },
        key="income_editor"
    )

    st.subheader("Liquidity")
    liquidity_editor = st.data_editor(
        liquidity_df_initial, num_rows="dynamic", hide_index=True, width='stretch',
        column_config={"Amount": amount_col}, key="liquidity_editor"
    )

    st.subheader("Expenses")
    expenses_editor = st.data_editor(
        expenses_df_initial, num_rows="dynamic", hide_index=True, width='stretch',
        column_config={"Amount": amount_col}, key="expenses_editor"
    )

    st.subheader("Saving Buckets")
    buckets_editor = st.data_editor(
        buckets_df_initial, num_rows="dynamic", hide_index=True, width='stretch',
        column_config={
            "Monthly Rate": st.column_config.NumberColumn("Monthly Rate", format="€ %.2f"),
            "13th Month %": st.column_config.NumberColumn(
                "13th Month %", format="%.0f%%", min_value=0, max_value=100,
                help="Percentage of the combined 13th-month salary base added to this bucket's annual budget."
            ),
            "Invested": st.column_config.CheckboxColumn("Feeds projection", default=False),
        },
        key="buckets_editor"
    )

    # --------------------------
    # Live totals from the CURRENT editor state (before saving)
    # --------------------------
    income_live = income_editor["Amount"].fillna(0).sum()
    expenses_live = ceiling_to(expenses_editor["Amount"].fillna(0).sum(), 50)
    savings_live = income_live - expenses_live
    liquidity_live = liquidity_editor["Amount"].fillna(0).sum()
    allocated = buckets_editor["Monthly Rate"].fillna(0).sum()

    gap = savings_live - allocated
    st.caption(
        f"Saving buckets allocate {format_eur(allocated)} of {format_eur(savings_live)} Monthly Savings — "
        + (f"€{format_number(-gap, 2)} over-allocated." if gap < 0 else f"€{format_number(gap, 2)} unallocated.")
    )

with card_placeholder:
    inject_stat_card_css()
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(stat_card("💰", "Total Income", format_eur(income_live)), unsafe_allow_html=True)
    with c2:
        st.markdown(stat_card("🧾", "Fixed Expenses", format_eur(expenses_live)), unsafe_allow_html=True)
    with c3:
        st.markdown(stat_card(
            "💾", "Monthly Savings", format_eur(savings_live),
            value_tone="good" if savings_live >= 0 else "bad"
        ), unsafe_allow_html=True)
    with c4:
        st.markdown(stat_card(
            "🛟", "Current Liquidity", format_eur(liquidity_live),
            tone="good" if liquidity_live >= 0 else "bad"
        ), unsafe_allow_html=True)



st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)

# --------------------------
# Yearly Projection: from today's liquidity to a projected year-end figure,
# after setting aside the emergency fund and funding every bucket's remaining
# annual budget.
# --------------------------
st.subheader("📅 Yearly Projection")

# Reserve a spot for the projection cards - filled in after used_editor below, so the
# cards can reflect live values while still rendering visually above the table.
projection_cards_placeholder = st.container()
st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)

emergency_target = st.number_input(
    "Emergency fund target (€)", min_value=0.0, step=100.0,
    value=float(config["emergency_fund_target"]), format="%.2f"
)

st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)

used_df_initial = pd.DataFrame(
    [
        {
            "Bucket": name,
            "Annual Budget": (b["monthly_rate"] or 0.0) * 12,
            "Used So Far": b.get("used_ytd", 0.0),
        }
        for name, b in config["savings_buckets"].items()
    ],
    columns=["Bucket", "Annual Budget", "Used So Far"]
).sort_values("Annual Budget", ascending=False, ignore_index=True)

# Keep Annual Budget in sync with the (possibly just-edited) Income/Saving Buckets tables
# above: monthly_rate * 12 plus each bucket's share of the 13th-month salary base.
thirteenth_base_live = income_editor.loc[
    income_editor["13th Month"].fillna(True).astype(bool), "Amount"
].fillna(0).sum()
live_annual = {}
for _, row in buckets_editor.iterrows():
    name = str(row["Bucket"]).strip()
    if not name:
        continue
    monthly = float(row["Monthly Rate"]) if pd.notna(row["Monthly Rate"]) else 0.0
    pct = float(row["13th Month %"]) if pd.notna(row["13th Month %"]) else 0.0
    live_annual[name] = monthly * 12 + thirteenth_base_live * (pct / 100.0)
used_df_initial["Annual Budget"] = used_df_initial["Bucket"].map(live_annual).fillna(used_df_initial["Annual Budget"])
used_df_initial["Remaining"] = (used_df_initial["Annual Budget"] - used_df_initial["Used So Far"].fillna(0)).clip(lower=0)

used_editor = st.data_editor(
    used_df_initial, hide_index=True, width='stretch',
    column_config={
        "Annual Budget": st.column_config.NumberColumn("Annual Budget", format="€ %.2f"),
        "Used So Far": st.column_config.NumberColumn("Used So Far", format="€ %.2f"),
        "Remaining": st.column_config.NumberColumn("Remaining", format="€ %.2f"),
    },
    disabled=["Bucket", "Annual Budget", "Remaining"],
    key="used_ytd_editor"
)
used_editor["Remaining"] = (used_editor["Annual Budget"] - used_editor["Used So Far"].fillna(0)).clip(lower=0)

# Remaining Bucket Budget: the part of each bucket's annual budget not yet used,
# regardless of when - still needs to be funded (spent/invested) by year end.
remaining_bucket_budget = used_editor["Remaining"].sum()

# Projected Bank Account: today's liquidity, plus ordinary monthly savings still to
# come for the REST of the year (today's liquidity already reflects whatever
# accumulated Jan-now, so only the remaining months count here), plus eligible
# 13th-month salaries not already included in this year's current liquidity.
remaining_months = 12 - months_elapsed_this_year()
pending_thirteenth_live = pending_thirteenth_month_income(
    {"income": _from_income_editor_df(income_editor)}, current_year
)
projected_bank_account = (
    liquidity_live + (savings_live * remaining_months) + pending_thirteenth_live
)
# Available Liquidity (End of Year): the same figure with the emergency fund set aside again.
available_liquidity_eoy = projected_bank_account - emergency_target - remaining_bucket_budget

with projection_cards_placeholder:
    inject_stat_card_css()
    p1, p2, p3, p4 = st.columns(4)
    with p1:
        st.markdown(stat_card("🏦", "Projected Bank Account", format_eur(projected_bank_account)), unsafe_allow_html=True)
    with p2:
        st.markdown(stat_card("📦", "Remaining Bucket Budget", format_eur(- remaining_bucket_budget)), unsafe_allow_html=True)
    with p3:
        st.markdown(stat_card(
            "🛟", "End of Year Liquidity", format_eur(available_liquidity_eoy),
            tone="good" if available_liquidity_eoy >= 0 else "bad"
        ), unsafe_allow_html=True)
    with p4:
        st.markdown(stat_card("🆘", "Emergency Fund", format_eur(emergency_target)), unsafe_allow_html=True)

st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

# --------------------------
# Save
# --------------------------
_, save_col = st.columns([5, 1])
with save_col:
    save_clicked = st.button("💾 Save changes", type="primary", width="stretch")

if save_clicked:
    used_ytd_by_bucket = {
        str(row["Bucket"]).strip(): float(row["Used So Far"]) if pd.notna(row["Used So Far"]) else 0.0
        for _, row in used_editor.iterrows() if str(row["Bucket"]).strip()
    }
    new_config = {
        "income": _from_income_editor_df(income_editor),
        "fixed_expenses": _from_editor_df(expenses_editor, "Category"),
        "savings_buckets": {
            str(row["Bucket"]).strip(): {
                "monthly_rate": float(row["Monthly Rate"]) if pd.notna(row["Monthly Rate"]) else 0.0,
                "is_residual": False,
                "round_annual_to": None,
                "bonus_income_pct": (float(row["13th Month %"]) if pd.notna(row["13th Month %"]) else 0.0) / 100.0,
                "invested": bool(row["Invested"]) if pd.notna(row["Invested"]) else False,
                "used_ytd": used_ytd_by_bucket.get(str(row["Bucket"]).strip(), 0.0),
            }
            for _, row in buckets_editor.iterrows() if str(row["Bucket"]).strip()
        },
        "emergency_fund_target": emergency_target,
    }
    save_budget_config(conn, new_config)

    save_liquidity_balances(
        conn, date.today(), _from_editor_df(liquidity_editor, "Account"),
        liquidity_df_initial["Account"],
    )

    st.success("Saved.")
    st.rerun()

conn.close()
