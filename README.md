# FinStream AI

FinStream AI replays simulated credit card purchases and flags transactions that stand out from a customer's recent spending. I wanted to see how much context a few previous purchases can add. A $300 charge might be routine for one customer and several times the usual amount for another.

## Run locally

You need Docker Desktop or Docker Engine with Compose v2. The sample data comes with the repository.

```bash
git clone https://github.com/yihanc09/FinStream-AI.git
cd FinStream-AI
cp .env.example .env
```

Set `POSTGRES_PASSWORD` in `.env` to a local password of your choice, then start the pipeline:

```bash
docker compose up --build -d
```

Open [the local dashboard](http://localhost:8501). The producer sends about 12 records per second by default and loops the sample as long as it runs. The dashboard refreshes every two seconds. Give the analytics consumer a moment to build a history for each customer.

```bash
docker compose logs -f producer storage analytics
docker compose down
```

The last command stops the services and keeps the Kafka and PostgreSQL data volumes.

## Data source

I used the [Credit Card Transactions Fraud Detection Dataset](https://www.kaggle.com/datasets/kartik2112/fraud-detection), published by Kartik Shenoy and generated with Sparkov. The default replay uses 12,000 consecutive rows from `fraudTest.csv`. At the default rate, one pass takes about 17 minutes. The bundled extract keeps the merchant, category, amount, source timestamp and simulated fraud label. It also replaces the simulated card number with a stable customer alias. Names, card numbers, addresses and coordinates stay out of the pipeline.

To replay the entire test file, download it into `data/fraudTest.csv` and use the Compose override:

```bash
docker compose -f compose.yaml -f compose.replay.yaml up --build -d
```

The producer adds a fresh `event_id` for each send and a `replay_id` for each pass through the file. It keeps the original `source_time` for customer behavior and adds the current UTC `streamed_at` time for the live dashboard.

## How it works

```mermaid
flowchart LR
    source["Sparkov CSV replay"] --> producer["Python producer"]
    producer --> topic["Kafka topic: financial_transactions"]
    topic --> storage["Consumer group: finstream-storage-v1"]
    topic --> analytics["Consumer group: finstream-analytics-v1"]
    storage --> transactions[("PostgreSQL: transactions")]
    analytics --> risk[("PostgreSQL: transaction_risk")]
    transactions --> dashboard["Streamlit dashboard"]
    risk --> dashboard
```

The Kafka key is `customer_id` so all purchases for a customer land in the same partition and the analytics consumer can process them in order.

The storage consumer writes all nine event fields to `transactions`. The analytics consumer reads the same topic independently and writes one risk record per event to `transaction_risk`. Both consumers commit their Kafka offsets after PostgreSQL commits. A redelivered event keeps the same `event_id`, which prevents it from creating a second row.

The analytics consumer looks back at up to 20 earlier purchases for the same customer in the same replay. It flags a purchase of at least $300 if there are at least three earlier purchases and the amount is four times the previous median or higher. It also flags purchases of at least $150 if the same customer made three or more purchases in the previous hour of source time. The known Sparkov label is shown alongside alerts for comparison.

## Check the stream

The stored row counts should rise when the producer and both consumers are running. Run this query twice a few seconds apart:

```bash
docker compose exec postgres psql -U finstream -d finstream -c \
  "SELECT (SELECT count(*) FROM transactions) AS purchases,
          (SELECT count(*) FROM transaction_risk) AS risk_records,
          (SELECT count(*) FROM transaction_risk WHERE rule_alert IS NOT NULL) AS rule_alerts;"
```

The dashboard shows the same flow through the transaction count, purchase volume, total spend and alert count. The charts show transactions per 10 seconds, spending by category and how far purchases sit from a customer's usual amount.
