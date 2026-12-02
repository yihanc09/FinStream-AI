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

CREATE TABLE IF NOT EXISTS transaction_risk (
    event_id UUID PRIMARY KEY,
    replay_id UUID NOT NULL,
    customer_id TEXT NOT NULL,
    source_time TIMESTAMP NOT NULL,
    streamed_at TIMESTAMPTZ NOT NULL,
    amount_usd NUMERIC(12, 2) NOT NULL,
    prior_count SMALLINT NOT NULL,
    baseline_amount DOUBLE PRECISION,
    amount_multiple DOUBLE PRECISION,
    minutes_since_previous DOUBLE PRECISION,
    purchases_last_hour SMALLINT NOT NULL,
    rule_alert TEXT
);

CREATE INDEX IF NOT EXISTS transaction_risk_customer_history_idx
    ON transaction_risk (replay_id, customer_id, source_time DESC, streamed_at DESC);
CREATE INDEX IF NOT EXISTS transaction_risk_streamed_at_idx
    ON transaction_risk (streamed_at DESC);

ALTER TABLE transaction_risk
    ADD COLUMN IF NOT EXISTS model_score DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS model_alert BOOLEAN;
