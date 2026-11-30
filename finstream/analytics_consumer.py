from functools import partial

from psycopg import Connection

from finstream.consumer import consume
from finstream.events import Transaction
from finstream.features import HISTORY_SIZE, spending_features
from finstream.risk_model import RiskModel


def analyze(connection: Connection, event: Transaction, *, model: RiskModel) -> None:
    seen = connection.execute(
        "SELECT 1 FROM transaction_risk WHERE event_id = %s", (event.event_id,)
    ).fetchone()
    if seen:
        return

    rows = connection.execute(
        """
        SELECT source_time, amount_usd FROM transaction_risk
        WHERE replay_id = %s AND customer_id = %s
        ORDER BY source_time DESC, streamed_at DESC
        LIMIT %s
        """,
        (event.replay_id, event.customer_id, HISTORY_SIZE),
    ).fetchall()
    history = [(source_time, float(amount)) for source_time, amount in rows]
    features = spending_features(event, history)
    score, model_alert = model.score(event, features)
    connection.execute(
        """
        INSERT INTO transaction_risk
            (event_id, replay_id, customer_id, source_time, streamed_at, amount_usd,
             prior_count, baseline_amount, amount_multiple, minutes_since_previous,
             purchases_last_hour, rule_alert, model_score, model_alert)
        VALUES
            (%(event_id)s, %(replay_id)s, %(customer_id)s, %(source_time)s, %(streamed_at)s,
             %(amount_usd)s, %(prior_count)s, %(baseline_amount)s, %(amount_multiple)s,
             %(minutes_since_previous)s, %(purchases_last_hour)s, %(rule_alert)s,
             %(model_score)s, %(model_alert)s)
        ON CONFLICT (event_id) DO NOTHING
        """,
        {
            **event.__dict__,
            **features.__dict__,
            "rule_alert": features.alert(float(event.amount_usd)),
            "model_score": score,
            "model_alert": model_alert,
        },
    )


if __name__ == "__main__":
    consume("finstream-analytics-v1", partial(analyze, model=RiskModel.load()))
