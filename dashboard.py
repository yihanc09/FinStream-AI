from datetime import datetime, timedelta, timezone
from pathlib import Path

import altair as alt
import pandas as pd
import psycopg
import streamlit as st
from psycopg.rows import dict_row

from finstream.database import connect

INK = "#202a34"
MUTED = "#59636e"
NAVY = "#385572"
SLATE = "#7188a0"
RUST = "#a34837"

st.set_page_config(page_title="FinStream AI | Card transaction monitor", layout="wide")
st.html(f"<style>{Path(__file__).with_name('dashboard.css').read_text(encoding='utf-8')}</style>")


def category_names(values: pd.Series) -> pd.Series:
    channels = {"net": "Online", "pos": "In store"}
    labels = {
        "gas_transport": "Gas & transport",
        "kids_pets": "Kids & pets",
        "health_fitness": "Health & fitness",
        "food_dining": "Food & dining",
        "misc": "Other",
    }

    def name(category: str) -> str:
        stem, _, suffix = category.rpartition("_")
        if suffix in channels:
            return f"{labels.get(stem, stem.replace('_', ' ').title())} · {channels[suffix]}"
        return labels.get(category, category.replace("_", " ").title())

    return values.map(name)


@st.cache_data(ttl=1, max_entries=8, show_spinner=False)
def read_dashboard(window: int) -> tuple:
    now = datetime.now(timezone.utc)
    since = now - timedelta(minutes=window)
    bucket_end = now.replace(second=now.second // 10 * 10, microsecond=0)
    bucket_start = bucket_end - timedelta(minutes=window)
    with connect(read_only=True) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT count(*) AS total, max(streamed_at) AS latest,
                   count(*) FILTER (WHERE streamed_at >= %(since)s) AS recent,
                   coalesce(sum(amount_usd) FILTER (WHERE streamed_at >= %(since)s), 0) AS spend
            FROM transactions
            """,
            {"since": since},
        )
        summary = cursor.fetchone()

        rate = cursor.execute(
            """
            SELECT date_bin('10 seconds', streamed_at, TIMESTAMPTZ '2000-01-01+00') AS bucket,
                   count(*) AS purchases
            FROM transactions WHERE streamed_at >= %s AND streamed_at < %s
            GROUP BY bucket ORDER BY bucket
            """,
            (bucket_start, bucket_end),
        ).fetchall()

        categories = cursor.execute(
            """
            SELECT category, sum(amount_usd)::double precision AS spend
            FROM transactions WHERE streamed_at >= %s
            GROUP BY category ORDER BY spend DESC LIMIT 7
            """,
            (since,),
        ).fetchall()

        flags = cursor.execute(
            """
            SELECT count(*) FILTER (WHERE rule_alert IS NOT NULL) AS rule_alerts,
                   count(*) FILTER (WHERE model_alert IS TRUE) AS model_alerts
            FROM transaction_risk
            WHERE streamed_at >= %s
            """,
            (since,),
        ).fetchone()

        risk = cursor.execute(
            """
            WITH recent AS (
                SELECT customer_id, streamed_at, amount_usd, amount_multiple, rule_alert,
                       model_score, model_alert,
                       rule_alert IS NOT NULL OR model_alert IS TRUE AS flagged
                FROM transaction_risk
                WHERE streamed_at >= %s AND amount_multiple IS NOT NULL
            ),
            ranked AS (
                SELECT *,
                       row_number() OVER (PARTITION BY flagged ORDER BY streamed_at DESC) AS position,
                       count(*) OVER (PARTITION BY flagged) AS group_size
                FROM recent
            )
            SELECT customer_id, streamed_at, amount_usd::double precision AS amount,
                   amount_multiple, rule_alert, model_score, model_alert
            FROM ranked
            WHERE (flagged AND position <= 250)
               OR (NOT flagged AND mod(position - 1, (group_size + 349) / 350) = 0)
            ORDER BY streamed_at
            """,
            (since,),
        ).fetchall()

        alerts = cursor.execute(
            """
            SELECT r.streamed_at, r.customer_id, t.category, r.amount_usd::double precision AS amount,
                   r.amount_multiple, r.rule_alert, r.model_score, r.model_alert, t.is_fraud
            FROM transaction_risk r
            LEFT JOIN transactions t USING (event_id)
            WHERE r.streamed_at >= %s AND (r.rule_alert IS NOT NULL OR r.model_alert IS TRUE)
            ORDER BY r.streamed_at DESC LIMIT 15
            """,
            (since,),
        ).fetchall()
    return summary, rate, categories, flags, risk, alerts, bucket_start, bucket_end


def show_chart(chart: alt.Chart, height: int = 155) -> None:
    chart = (
        chart.properties(height=height, background="#ffffff")
        .configure_view(stroke=None)
        .configure_axis(
            domain=False,
            gridColor="#ebeae4",
            labelColor=MUTED,
            labelFont="Arial",
            labelPadding=5,
            tickColor="#d9d9d2",
            titleColor=MUTED,
            titleFont="Arial",
            titleFontWeight="normal",
            titlePadding=8,
        )
        .configure_legend(
            labelColor=INK,
            labelFont="Arial",
            orient="top",
            symbolSize=65,
        )
    )
    st.altair_chart(chart, use_container_width=True, theme=None)


def show_rate(rows: list[dict], bucket_start: datetime, bucket_end: datetime) -> None:
    st.subheader("Transaction flow")
    frame = pd.DataFrame(rows, columns=["bucket", "purchases"])
    buckets = pd.date_range(bucket_start, bucket_end, freq="10s", inclusive="left")
    frame = (
        frame.set_index(pd.to_datetime(frame.pop("bucket"), utc=True))
        .reindex(buckets, fill_value=0)
        .rename_axis("bucket")
        .reset_index()
    )
    frame["clock"] = frame["bucket"].dt.strftime("%H:%M:%S")
    chart = alt.Chart(frame).mark_area(color="#d4e0eb", line={"color": NAVY, "strokeWidth": 2.0}).encode(
        x=alt.X(
            "bucket:T", title="Replay time (UTC)",
            scale=alt.Scale(type="utc"), axis=alt.Axis(format="%H:%M", grid=False, tickCount=6),
        ),
        y=alt.Y("purchases:Q", title="Transactions / 10 sec"),
        tooltip=[
            alt.Tooltip("clock:N", title="Replay time (UTC)"),
            alt.Tooltip("purchases:Q", title="Transactions"),
        ],
    )
    show_chart(chart)


def show_categories(rows: list[dict]) -> None:
    st.subheader("Spending by category")
    frame = pd.DataFrame(rows)
    frame["category"] = category_names(frame["category"])
    chart = alt.Chart(frame).mark_bar(color=NAVY, cornerRadiusEnd=2, size=13).encode(
        x=alt.X("spend:Q", title="Total spend (USD)", axis=alt.Axis(format="$,.0f")),
        y=alt.Y("category:N", title=None, sort="-x", axis=alt.Axis(ticks=False, labelLimit=160)),
        tooltip=["category:N", alt.Tooltip("spend:Q", title="Spend", format="$,.2f")],
    )
    show_chart(chart)


def show_risk(rows: list[dict]) -> None:
    st.subheader("Purchase amounts vs. customer baseline")
    if not rows:
        st.info("The risk consumer is building customer histories.")
        return

    frame = pd.DataFrame(rows)
    flagged = frame["rule_alert"].notna() | frame["model_alert"].eq(True)
    frame["status"] = flagged.map({True: "Flagged", False: "Other purchase"})
    chart = alt.Chart(frame).mark_circle().encode(
        x=alt.X("amount:Q", title="Purchase amount (USD)", axis=alt.Axis(format="$,.0f", tickCount=6)),
        y=alt.Y(
            "amount_multiple:Q", title="Times prior median",
            scale=alt.Scale(type="symlog"), axis=alt.Axis(values=[0, 1, 5, 25, 100]),
        ),
        color=alt.Color(
            "status:N",
            scale=alt.Scale(domain=["Other purchase", "Flagged"], range=[SLATE, RUST]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        size=alt.condition(alt.datum.status == "Flagged", alt.value(48), alt.value(18)),
        opacity=alt.condition(alt.datum.status == "Flagged", alt.value(0.88), alt.value(0.36)),
        order=alt.Order("status:N", sort="descending"),
        tooltip=[
            alt.Tooltip("customer_id:N", title="Customer"),
            alt.Tooltip("amount:Q", title="Amount", format="$,.2f"),
            alt.Tooltip("amount_multiple:Q", title="Times prior median", format=".1f"),
            alt.Tooltip("rule_alert:N", title="Rule"),
        ],
    )
    show_chart(chart, height=164)
    st.caption("Recent flags and a sample of other purchases across the window.")


def show_model(rows: list[dict]) -> None:
    st.subheader("Anomaly scores over time")
    scored = [
        {**row, "status": "Model flag" if row["model_alert"] else "Other purchase"}
        for row in rows
        if row["model_score"] is not None
    ]
    if not scored:
        st.info("The model scores a customer after three previous purchases in the replay.")
        return

    frame = pd.DataFrame(scored)
    frame["clock"] = pd.to_datetime(frame["streamed_at"], utc=True).dt.strftime("%H:%M:%S")
    chart = alt.Chart(frame).mark_circle().encode(
        x=alt.X(
            "streamed_at:T", title="Replay time (UTC)",
            scale=alt.Scale(type="utc"), axis=alt.Axis(format="%H:%M", grid=False, tickCount=6),
        ),
        y=alt.Y("model_score:Q", title="Isolation Forest score", scale=alt.Scale(zero=False)),
        color=alt.Color(
            "status:N",
            scale=alt.Scale(domain=["Other purchase", "Model flag"], range=[SLATE, RUST]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        size=alt.condition(alt.datum.status == "Model flag", alt.value(48), alt.value(18)),
        opacity=alt.condition(alt.datum.status == "Model flag", alt.value(0.88), alt.value(0.36)),
        order=alt.Order("status:N", sort="descending"),
        tooltip=[
            alt.Tooltip("clock:N", title="Replay time (UTC)"),
            alt.Tooltip("customer_id:N", title="Customer"),
            alt.Tooltip("amount:Q", title="Amount", format="$,.2f"),
            alt.Tooltip("model_score:Q", title="Anomaly score", format=".3f"),
        ],
    )
    show_chart(chart, height=164)
    st.caption("Higher scores indicate less typical purchases.")


def show_alerts(rows: list[dict]) -> None:
    st.subheader("Recent alerts")
    if not rows:
        st.info("No rule or model alerts in this window yet.")
        return
    frame = pd.DataFrame(rows)
    frame["streamed_at"] = pd.to_datetime(frame["streamed_at"], utc=True).dt.strftime("%H:%M:%S")
    frame["category"] = category_names(frame["category"].fillna("Pending"))
    frame["model_alert"] = frame["model_alert"].map({True: "Flagged", False: "Below threshold"}).fillna("Unscored")
    frame["is_fraud"] = frame["is_fraud"].map({True: "Fraud", False: "Legitimate"}).fillna("Pending")
    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={
            "streamed_at": "Replay time (UTC)",
            "customer_id": "Customer",
            "category": "Category",
            "amount": st.column_config.NumberColumn("Amount", format="dollar"),
            "amount_multiple": st.column_config.NumberColumn("Times prior median", format="%.1f×"),
            "rule_alert": "Rule",
            "model_score": st.column_config.NumberColumn("Anomaly score", format="%.3f"),
            "model_alert": "Model",
            "is_fraud": "Sparkov label",
        },
    )


@st.fragment(run_every="2s")
def live_monitor(window: int) -> None:
    try:
        summary, rate, categories, flags, risk, recent_alerts, bucket_start, bucket_end = read_dashboard(window)
    except psycopg.Error:
        st.warning("Waiting for PostgreSQL. The dashboard will retry automatically.")
        return

    latest = summary["latest"]
    if latest is None:
        st.info("Waiting for the first transaction from Kafka.")
        return

    age = (datetime.now(timezone.utc) - latest).total_seconds()
    is_live = age <= 10
    status = "Live replay" if is_live else "Waiting for purchases"
    status_class = "stream-status" if is_live else "stream-status paused"
    st.html(
        f'<div class="{status_class}"><strong>{status}</strong>'
        f'<span>Last event {latest:%H:%M:%S} UTC · Updates every 2 seconds</span></div>'
    )

    total, recent, spend, rule, model = st.columns(5)
    total.metric("Total stored", f"{summary['total']:,}", border=True)
    recent.metric("Purchases in window", f"{summary['recent']:,}", border=True)
    spend.metric("Spend in window", f"${summary['spend']:,.0f}", border=True)
    rule.metric("Rule alerts", f"{flags['rule_alerts']:,}", border=True)
    model.metric("Model alerts", f"{flags['model_alerts']:,}", border=True)

    if categories:
        left, right = st.columns([1.2, 1])
        with left.container(border=True, key="flow"):
            show_rate(rate, bucket_start, bucket_end)
        with right.container(border=True, key="categories"):
            show_categories(categories)
    else:
        st.info("No purchases arrived during the selected window.")

    left, right = st.columns([1.2, 1])
    with left.container(border=True, key="spending"):
        show_risk(risk)
    with right.container(border=True, key="scores"):
        show_model(risk)
    with st.container(border=True, key="alerts"):
        show_alerts(recent_alerts)


with st.container(key="masthead"):
    st.markdown("**FinStream AI**")
    heading, controls = st.columns([3, 1], vertical_alignment="bottom")
    with heading:
        st.title("Card transaction monitor")
        st.write("Live replay of simulated Sparkov card purchases.")
    with controls:
        window = st.selectbox("Time window", [5, 15, 30], format_func=lambda minutes: f"Last {minutes} minutes")

live_monitor(window)
