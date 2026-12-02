from datetime import datetime, timedelta, timezone

import streamlit as st
from psycopg.rows import dict_row

from finstream.database import connect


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
