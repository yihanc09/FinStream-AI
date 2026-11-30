from datetime import datetime, timedelta, timezone

import altair as alt
import pandas as pd
import psycopg
import streamlit as st
from psycopg.rows import dict_row

from finstream.database import connect

TEAL = "#45dac1"
AMBER = "#ffbf69"

st.set_page_config(page_title="FinStream AI", page_icon="💳", layout="wide")


def category_names(values: pd.Series) -> pd.Series:
    channels = {"net": "Online", "pos": "In store"}

    def name(category: str) -> str:
        stem, _, suffix = category.rpartition("_")
        if suffix in channels:
            return f"{stem.replace('_', ' ').title()} · {channels[suffix]}"
        return category.replace("_", " ").title()

    return values.map(name)


@st.cache_data(ttl=1, max_entries=8, show_spinner=False)
def read_dashboard(window: int) -> tuple:
    since = datetime.now(timezone.utc) - timedelta(minutes=window)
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
            FROM transactions WHERE streamed_at >= %s
            GROUP BY bucket ORDER BY bucket
            """,
            (since,),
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
            SELECT customer_id, streamed_at, amount_usd::double precision AS amount,
                   amount_multiple, rule_alert, model_score, model_alert
            FROM transaction_risk
            WHERE streamed_at >= %s AND amount_multiple IS NOT NULL
            ORDER BY (rule_alert IS NOT NULL OR model_alert IS TRUE) DESC, streamed_at DESC LIMIT 600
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
    return summary, rate, categories, flags, risk, alerts


def show_rate(rows: list[dict], window: int) -> None:
    st.subheader("Transaction flow")
    frame = pd.DataFrame(rows)
    now = pd.Timestamp.now(tz="UTC").floor("10s")
    buckets = pd.date_range(now - pd.Timedelta(minutes=window), now, freq="10s")
    frame = (
        frame.set_index(pd.to_datetime(frame.pop("bucket"), utc=True))
        .reindex(buckets, fill_value=0)
        .rename_axis("bucket")
        .reset_index()
    )
    frame["clock"] = frame["bucket"].dt.strftime("%H:%M:%S")
    chart = alt.Chart(frame).mark_area(color=TEAL, opacity=0.35, line={"color": TEAL}).encode(
        x=alt.X("bucket:T", title="Replay time (UTC)", scale=alt.Scale(type="utc")),
        y=alt.Y("purchases:Q", title="Transactions / 10 sec"),
        tooltip=[
            alt.Tooltip("clock:N", title="Replay time (UTC)"),
            alt.Tooltip("purchases:Q", title="Transactions"),
        ],
    )
    st.altair_chart(chart.properties(height=245), use_container_width=True)


def show_categories(rows: list[dict]) -> None:
    st.subheader("Where customers spent")
    frame = pd.DataFrame(rows)
    frame["category"] = category_names(frame["category"])
    chart = alt.Chart(frame).mark_bar(color=TEAL, cornerRadiusEnd=3).encode(
        x=alt.X("spend:Q", title="Total spend (USD)", axis=alt.Axis(format="$,.0f")),
        y=alt.Y("category:N", title=None, sort="-x"),
        tooltip=["category:N", alt.Tooltip("spend:Q", title="Spend", format="$,.2f")],
    )
    st.altair_chart(chart.properties(height=245), use_container_width=True)


def show_risk(rows: list[dict]) -> None:
    st.subheader("Purchase size vs. usual spending")
    if not rows:
        st.info("The risk consumer is building customer histories.")
        return

    frame = pd.DataFrame(rows)
    flagged = frame["rule_alert"].notna() | frame["model_alert"].eq(True)
    frame["status"] = flagged.map({True: "Flagged", False: "Other purchase"})
    chart = alt.Chart(frame).mark_circle(size=55, opacity=0.72).encode(
        x=alt.X("amount:Q", title="Purchase amount (USD)", axis=alt.Axis(format="$,.0f")),
        y=alt.Y("amount_multiple:Q", title="Times the customer's prior median", scale=alt.Scale(type="symlog")),
        color=alt.Color(
            "status:N",
            scale=alt.Scale(domain=["Other purchase", "Flagged"], range=[TEAL, AMBER]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        order=alt.Order("status:N", sort="descending"),
        tooltip=[
            alt.Tooltip("customer_id:N", title="Customer"),
            alt.Tooltip("amount:Q", title="Amount", format="$,.2f"),
            alt.Tooltip("amount_multiple:Q", title="Times prior median", format=".1f"),
            alt.Tooltip("rule_alert:N", title="Rule"),
        ],
    )
    st.altair_chart(chart.properties(height=260), use_container_width=True)
    st.caption("Up to 600 purchases with a spending baseline. The sample prioritizes flagged purchases.")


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

    chart = alt.Chart(pd.DataFrame(scored)).mark_circle(size=60, opacity=0.72).encode(
        x=alt.X("streamed_at:T", title="Replay time (UTC)", scale=alt.Scale(type="utc")),
        y=alt.Y("model_score:Q", title="Isolation Forest score", scale=alt.Scale(zero=False)),
        color=alt.Color(
            "status:N",
            scale=alt.Scale(domain=["Other purchase", "Model flag"], range=[TEAL, AMBER]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=[
            alt.Tooltip("customer_id:N", title="Customer"),
            alt.Tooltip("amount:Q", title="Amount", format="$,.2f"),
            alt.Tooltip("model_score:Q", title="Anomaly score", format=".3f"),
        ],
    )
    st.altair_chart(chart.properties(height=260), use_container_width=True)
    st.caption("Higher scores indicate less typical purchases. Points use the same sample as the spending chart.")


def show_alerts(rows: list[dict]) -> None:
    st.subheader("Recent alerts")
    if not rows:
        st.info("No rule or model alerts in this window yet.")
        return
    frame = pd.DataFrame(rows)
    frame["streamed_at"] = pd.to_datetime(frame["streamed_at"], utc=True).dt.strftime("%H:%M:%S")
    frame["category"] = category_names(frame["category"].fillna("Pending"))
    frame["model_alert"] = frame["model_alert"].map({True: "Flagged", False: "Clear"}).fillna("Unscored")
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
        summary, rate, categories, flags, risk, recent_alerts = read_dashboard(window)
    except psycopg.Error:
        st.warning("Waiting for PostgreSQL. The dashboard will retry automatically.")
        return

    latest = summary["latest"]
    if latest is None:
        st.info("Waiting for the first transaction from Kafka.")
        return

    age = (datetime.now(timezone.utc) - latest).total_seconds()
    status = "Receiving transactions" if age <= 10 else "Waiting for new transactions"
    st.caption(f"{status} · Last purchase at {latest:%H:%M:%S} UTC · Refreshes every 2 seconds")

    total, recent, spend, rule, model = st.columns(5)
    total.metric("Transactions stored", f"{summary['total']:,}", border=True)
    recent.metric(f"Purchases · {window} min", f"{summary['recent']:,}", border=True)
    spend.metric(f"Spend · {window} min", f"${summary['spend']:,.0f}", border=True)
    rule.metric(f"Rule alerts · {window} min", f"{flags['rule_alerts']:,}", border=True)
    model.metric(f"Model alerts · {window} min", f"{flags['model_alerts']:,}", border=True)

    if rate:
        left, right = st.columns(2)
        with left:
            show_rate(rate, window)
        with right:
            show_categories(categories)
    else:
        st.info("No purchases arrived during the selected window.")

    left, right = st.columns(2)
    with left:
        show_risk(risk)
    with right:
        show_model(risk)
    show_alerts(recent_alerts)


st.title("FinStream AI")
st.write("Watch simulated card purchases arrive and see which ones stand out from a customer's usual spending.")
window = st.selectbox("Replay window", [5, 15, 30], format_func=lambda minutes: f"Last {minutes} minutes")
live_monitor(window)
