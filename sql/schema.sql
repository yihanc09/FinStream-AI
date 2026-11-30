CREATE TABLE IF NOT EXISTS transactions (
    event_id UUID PRIMARY KEY,
    replay_id UUID NOT NULL,
    customer_id TEXT NOT NULL,
    source_time TIMESTAMP NOT NULL,
    streamed_at TIMESTAMPTZ NOT NULL,
    merchant TEXT NOT NULL,
    category TEXT NOT NULL,
    amount_usd NUMERIC(12, 2) NOT NULL CHECK (amount_usd >= 0),
    is_fraud BOOLEAN NOT NULL
);

CREATE INDEX IF NOT EXISTS transactions_streamed_at_idx ON transactions (streamed_at DESC);
