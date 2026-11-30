from psycopg import Connection

from finstream.consumer import consume
from finstream.events import Transaction


def store(connection: Connection, event: Transaction) -> None:
    connection.execute(
        """
        INSERT INTO transactions
            (event_id, replay_id, customer_id, source_time, streamed_at,
             merchant, category, amount_usd, is_fraud)
        VALUES
            (%(event_id)s, %(replay_id)s, %(customer_id)s, %(source_time)s, %(streamed_at)s,
             %(merchant)s, %(category)s, %(amount_usd)s, %(is_fraud)s)
        ON CONFLICT (event_id) DO NOTHING
        """,
        event.__dict__,
    )


if __name__ == "__main__":
    consume("finstream-storage-v1", store)
