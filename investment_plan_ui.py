"""Net Worth's investment plan comparison."""

from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from functions import bucket_annual_budget, format_eur, resolve_bucket_rates, risparmio, stat_card
from investment_plan import (
    comparison_rows, ensure_excel_investment_plan, forecast_from_actual,
    load_investment_actuals, load_investment_plan, save_investment_actual,
)


def render_investment_plan(conn, projection_config, budget_config=None):
    st.subheader("📈 Investment plan vs actual")
    end_year = int((projection_config or {}).get("projection_end_year") or 2038)
    ensure_excel_investment_plan(conn, end_year)
    plan = load_investment_plan(conn)
    actuals = load_investment_actuals(conn)
    buckets = list(plan["assumptions"])
    latest_date = max(actuals)
    latest = actuals[latest_date]
    st.caption(
        "Compare investment capital including gains and losses, before tax. "
        "Liquidity and home equity are excluded. Excel balances are dated 1 January "
        "(the previous year's closing balance)."
    )

    with st.expander("Record or correct actual capital"):
        st.caption(
            "Record only money already invested, valued on the selected date. "
            "Keep contributions you intend to make in the forecast below. "
            "For a year-end closing balance, use 1 January of the following year. "
            "Saving an existing date corrects that observation without changing the original plan."
        )
        selected = st.selectbox(
            "Balance to edit", ["New observation"] + sorted(actuals, reverse=True),
            key="investment_actual_to_edit",
        )
        existing = actuals.get(selected)
        with st.form(f"investment_actual_form_{selected}"):
            as_of = st.date_input(
                "Balance date", value=date.fromisoformat(selected) if existing else date.today(),
                max_value=date.today(), disabled=existing is not None,
            )
            values = {}
            for bucket, column in zip(buckets, st.columns(len(buckets))):
                with column:
                    values[bucket] = st.number_input(
                        f"{bucket} capital (€)", min_value=0.0, step=100.0,
                        value=float(existing["values"][bucket]) if existing else None,
                        format="%.2f",
                    )
            note = st.text_input("Note", value=existing["note"] if existing else "")
            save = st.form_submit_button("Save actual capital", type="primary")
        if save:
            if any(value is None for value in values.values()):
                st.error("Enter both balances; use zero if a bucket is empty.")
            else:
                try:
                    save_investment_actual(conn, as_of, values, note)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.success("Actual capital saved. The original plan is unchanged.")
                    st.rerun()

    with st.expander("Original plan · saved Excel assumptions"):
        st.write(plan["source"])
        st.dataframe(pd.DataFrame([
            {"Bucket": bucket, "Annual return (%)": values["rate"] * 100,
             "Annual contribution (€)": values["contribution"]}
            for bucket, values in plan["assumptions"].items()
        ]), hide_index=True, width="stretch")
        st.caption(
            "The original plan starts at €40.118 on 1 January 2026. Earlier rows are actuals only; "
            "no historical targets have been invented. PAC Edo's blank Excel cells before 2024 count as zero. "
            "Forecast controls and new actuals never overwrite these saved targets."
        )

    start = date.fromisoformat(latest_date)
    next_january = date(start.year + 1, 1, 1)
    fraction = (next_january - start).days / (next_january - date(start.year, 1, 1)).days
    assumptions = {}
    first_contributions = {}
    budget_contributions = {}
    if budget_config:
        rates = resolve_bucket_rates(budget_config, risparmio(budget_config))
        budget_contributions = {
            name: bucket_annual_budget(name, budget_config, rates)
            for name, settings in budget_config["savings_buckets"].items() if settings["invested"]
        }
    with st.expander("Adjust updated forecast", expanded=False):
        st.caption(
            f"Forecast starts from the latest confirmed balance on {start:%d %b %Y}: "
            f"{format_eur(sum(latest['values'].values()))}. "
            "These controls preview a scenario; they are not saved and do not change the original plan. "
            "Annual contributions can use the current Budget or the original Excel assumptions."
        )
        st.caption(
            "Growth is prorated for the first partial year. Contributions are added after growth. "
            "Enter only contributions still to be made before the next January; "
            "the default is the annual amount prorated to the remaining period."
        )
        for bucket, original in plan["assumptions"].items():
            st.markdown(f"**{bucket}**")
            aliases = {"pac edo", "edo"} if bucket == "PAC Edo" else {"investment", "investimento", "investimenti"}
            default_source = next((name for name in budget_contributions if name.casefold().strip() in aliases),
                                  "Original Excel assumption")
            sources = ["Original Excel assumption"] + list(budget_contributions)
            source = st.selectbox(
                "Annual contribution from", sources, index=sources.index(default_source),
                key=f"forecast_source_{bucket}",
            )
            default_contribution = budget_contributions.get(source, original["contribution"])
            amount_col, rate_col, remaining_col = st.columns(3)
            with amount_col:
                contribution = st.number_input(
                    "Annual contribution (€)", min_value=0.0, value=float(default_contribution),
                    step=100.0, key=f"forecast_contribution_{bucket}_{source}_{default_contribution}",
                )
            with rate_col:
                rate = st.number_input(
                    "Expected annual return (%)", min_value=-99.0, max_value=100.0,
                    value=float((projection_config or {}).get("expected_return_rate", original["rate"]) * 100),
                    step=0.5, key=f"forecast_return_{bucket}",
                ) / 100
            with remaining_col:
                first_contributions[bucket] = st.number_input(
                    f"Still to invest before {next_january:%d %b %Y} (€)", min_value=0.0,
                    value=round(contribution * fraction, 2), step=100.0,
                    key=f"forecast_remaining_{bucket}_{latest_date}_{contribution}",
                )
            assumptions[bucket] = {"rate": rate, "contribution": contribution}

    forecast_end = max(int(max(plan["targets"])[:4]), start.year + 1)
    forecast = forecast_from_actual(latest_date, latest["values"], assumptions, forecast_end, first_contributions)
    scope = st.radio("Show capital", ["Overall capital"] + buckets, horizontal=True)
    bucket = None if scope == "Overall capital" else scope
    rows = comparison_rows(plan["targets"], actuals, forecast, bucket)
    table = pd.DataFrame(rows)
    milestones = list(plan["targets"])
    default_date = next((value for value in milestones if value >= date.today().isoformat()), milestones[-1])
    selected_date = st.selectbox(
        "Comparison date", [row["Date"] for row in rows],
        index=[row["Date"] for row in rows].index(default_date),
        format_func=lambda value: date.fromisoformat(value).strftime("%d %b %Y"),
    )
    row = next(item for item in rows if item["Date"] == selected_date)
    planned, actual, gap, estimate = (row[key] for key in ("Original plan", "Actual", "Actual gap", "Updated forecast"))

    def money(value):
        return format_eur(value) if value is not None else "—"

    p1, p2, p3, p4 = st.columns(4)
    with p1:
        st.markdown(stat_card("🎯", "Original plan", money(planned)), unsafe_allow_html=True)
    with p2:
        st.markdown(stat_card("📒", "Recorded actual", money(actual)), unsafe_allow_html=True)
    with p3:
        pct = row["Actual gap %"]
        st.markdown(stat_card(
            "↔️", "Actual vs plan", money(gap),
            delta=f"{pct:+.1f}%" if pct is not None else None,
            value_tone=("good" if gap >= 0 else "bad") if gap is not None else "",
        ), unsafe_allow_html=True)
    with p4:
        forecast_gap = row["Forecast gap"]
        st.markdown(stat_card(
            "🔮", "Updated forecast", money(estimate),
            delta=f"{money(forecast_gap)} vs plan" if forecast_gap is not None else None,
        ), unsafe_allow_html=True)
    if planned is None:
        st.caption("No original target was saved for this date. Differences are shown only for matching dates.")
    if actual is None:
        st.caption("No actual balance recorded for this date yet. The updated forecast is an estimate.")

    # Each series keeps its own observation dates; forecasts never masquerade as actuals.
    chart_data = table.melt(
        id_vars="Date", value_vars=["Original plan", "Actual", "Updated forecast"],
        var_name="Series", value_name="Capital",
    ).dropna(subset=["Capital"])
    chart_data["Date"] = pd.to_datetime(chart_data["Date"])
    chart = alt.Chart(chart_data).mark_line(point=True, strokeWidth=2.5).encode(
        x=alt.X("Date:T", title="Balance date"), y=alt.Y("Capital:Q", title="Capital (€)"),
        color=alt.Color("Series:N", scale=alt.Scale(
            domain=["Original plan", "Actual", "Updated forecast"],
            range=["#2E6FC2", "#248F52", "#C1690E"],
        ), legend=alt.Legend(title=None, orient="bottom")),
        strokeDash=alt.StrokeDash("Series:N", scale=alt.Scale(
            domain=["Original plan", "Actual", "Updated forecast"],
            range=[[6, 3], [1, 0], [2, 3]],
        ), legend=None),
        tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"), "Series:N",
                 alt.Tooltip("Capital:Q", format=",.2f")],
    )
    st.altair_chart(chart.interactive(), width="stretch")
    st.caption("Actual markers are recorded observations; connecting lines do not imply daily measurements.")
    table["Date"] = pd.to_datetime(table["Date"])
    st.dataframe(
        table, hide_index=True, width="stretch",
        column_config={
            "Date": st.column_config.DateColumn("Balance date", format="DD MMM YYYY"),
            **{name: st.column_config.NumberColumn(name, format="€ %.2f") for name in (
                "Original plan", "Actual", "Actual gap", "Updated forecast", "Forecast gap"
            )},
            "Actual gap %": st.column_config.NumberColumn("Actual gap %", format="%.1f%%"),
        },
    )
    st.download_button(
        "Download comparison (CSV)", data=table.to_csv(index=False).encode("utf-8"),
        file_name="investment_plan_vs_actual.csv", mime="text/csv",
    )
