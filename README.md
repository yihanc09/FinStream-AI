# FinStream AI

**[Open the interactive Streamlit demo](https://finstream-ai-demo.streamlit.app/)** · [Run the live pipeline locally](#run-locally)

<sub>The hosted demo uses a fixed replay of 12,000 simulated purchases. If Streamlit shows a sleep screen, click “Yes, get this app back up!” or watch the <a href="#dashboard-walkthrough">recorded walkthrough</a>.</sub>

FinStream AI replays simulated credit card purchases and flags transactions that stand out from a customer's recent spending. I wanted to see how much context a few previous purchases can add. A $300 charge might be routine for one customer and several times the usual amount for another.

## Dashboard walkthrough

[![Dashboard preview showing purchase counts, category spending, customer baselines, and anomaly scores](docs/finstream-dashboard.png)](docs/finstream-walkthrough.gif?raw=true)

[▶ Click here to watch the 22-second walkthrough](docs/finstream-walkthrough.gif?raw=true)

<sub>The recording shows the local live pipeline updating transaction counts and displaying rule and model alerts as the time window changes.</sub>

## Run locally

You need Docker Desktop or Docker Engine with Compose v2. The sample data comes with the repository.

```bash
git clone https://github.com/yihanc09/FinStream-AI.git
cd FinStream-AI
cp .env.example .env
```

Set `POSTGRES_PASSWORD` in `.env` to a local password of your choice, then start the pipeline.

```bash
docker compose up --build -d
```

Open [the local dashboard](http://localhost:8501). The producer sends about 12 records per second by default and loops the sample as long as it runs. The dashboard refreshes every two seconds. Give the analytics consumer a moment to build a history for each customer.

```bash
docker compose logs -f producer storage analytics
docker compose down
```

The last command stops the services and keeps the Kafka and PostgreSQL data volumes.

## Repository layout

| Path | Contents |
| --- | --- |
| [`finstream/`](finstream/) | Kafka producer and consumers, transaction features, and model scoring |
| [`finstream/dashboard/`](finstream/dashboard/) | Streamlit app and stylesheet |
| [`finstream/sql/`](finstream/sql/) | PostgreSQL schema used at startup |
| [`data/sample/`](data/sample/) | Bundled transaction extract for the default replay |
| [`data/demo/`](data/demo/) | Precomputed replay snapshot for the hosted dashboard |
| [`models/`](models/) | Trained Isolation Forest and evaluation results |
| [`scripts/`](scripts/) | Sample preparation, model training, and snapshot generation |
| [`docs/`](docs/) | Dashboard screenshot and walkthrough recording |

The Dockerfile, Compose files, and Python dependency list are at the repository root. Download the full Sparkov CSV files into `data/` for a full replay or model training.

## Data source

I used the [Credit Card Transactions Fraud Detection Dataset](https://www.kaggle.com/datasets/kartik2112/fraud-detection), published by Kartik Shenoy and generated with Sparkov. The default replay uses 12,000 consecutive rows from `fraudTest.csv`. At the default rate, one pass takes about 17 minutes. The bundled extract keeps the merchant, category, amount, source timestamp and simulated fraud label. It also replaces the simulated card number with a stable customer alias. Names, card numbers, addresses and coordinates stay out of the pipeline.

To replay the entire test file, download it into `data/fraudTest.csv` and use the Compose override.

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

The storage consumer writes all nine event fields to `transactions`. The columns are `event_id`, `replay_id`, `customer_id`, `source_time`, `streamed_at`, `merchant`, `category`, `amount_usd` and `is_fraud`. The analytics consumer reads the same topic independently and writes one risk record per event to `transaction_risk`. Both consumers commit their Kafka offsets after PostgreSQL commits. A redelivered event keeps the same `event_id`, which prevents it from creating a second row.

The analytics consumer looks back at up to 20 earlier purchases for the same customer in the same replay. It flags a purchase of at least $300 if there are at least three earlier purchases and the amount is four times the previous median or higher. It also flags purchases of at least $150 if the same customer made three or more purchases in the previous hour of source time. The known Sparkov label is shown alongside alerts for comparison.

## Check the stream

The stored row counts should rise when the producer and both consumers are running. Run this query twice a few seconds apart.

```bash
docker compose exec postgres psql -U finstream -d finstream -c \
  "SELECT (SELECT count(*) FROM transactions) AS purchases,
          (SELECT count(*) FROM transaction_risk) AS risk_records,
          (SELECT count(*) FROM transaction_risk WHERE rule_alert IS NOT NULL) AS rule_alerts;"
```

During a 5-minute, 8-second check, both tables grew from 15,598 to 18,995 rows. The rule alert count rose from 213 to 280 and the model alert count rose from 143 to 194.

The dashboard shows the same flow through the transaction count, recent purchase count, total spend, rule alerts and model alerts. The charts track transaction volume, spending by category, the size of purchases relative to the customer's history and anomaly scores over time.

## Sequential model

I wanted to find out whether recent card activity would help an Isolation Forest pick up simulated fraud. For each purchase, the model uses the log amount, the amount relative to the customer's rolling median, the time since the previous purchase and the number of recent purchases in the previous source hour. The consumer calculates those features before adding the current purchase to the history. Scoring begins once a customer has three previous purchases in the same replay. The anomaly score and model flag are saved in `transaction_risk` alongside the rule result.

I fit both the amount-only and sequence models on a sample of legitimate purchases from the early part of `fraudTrain.csv`. For each model I set the alert threshold at the 99th percentile of scores on later legitimate training purchases, starting May 1, 2020. I then replayed the full `fraudTest.csv` in order with a fresh history. The test scored 552,947 purchases, including 2,086 labeled fraud cases, and skipped 2,772 purchases while customer histories were warming up.

| Test result | Amount only | Amount + customer history |
| --- | ---: | ---: |
| Average precision | 0.133 | 0.093 |
| Alert precision | 15.7% | 9.8% |
| Fraud recall | 48.5% | 34.8% |
| False positive rate | 0.98% | 1.22% |
| Labeled fraud caught | 1,012 | 726 |

The amount-only model caught more fraud at this alert budget. One possible reason is that unusual gaps or purchase bursts occur in legitimate activity too, so the sequence model spends some of its alerts on that behavior. I kept the rule and model alerts visible on the dashboard to see why a purchase drew attention and check it against the simulated label.

The trained model is bundled with the app. To reproduce the [evaluation](models/evaluation.json), put both original CSVs in `data/` and run these commands with Python 3.11.

```bash
python -m pip install -r requirements.txt
python -m scripts.train_model
```

## Snapshot demo

The snapshot is an interactive Streamlit app backed by a fixed replay of all 12,000 bundled purchases. Use the replay window selector to explore spending, compare purchase amounts against customer baselines, and review rule and model alerts. The snapshot runs from a precomputed file and needs no database, Kafka broker, or secrets.

To run the snapshot on your computer, install the dashboard dependencies and launch Streamlit from the repository root.

```bash
python -m pip install -r finstream/dashboard/requirements.txt
python -m streamlit run finstream/dashboard/app.py
```

For [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), deploy `main` with `finstream/dashboard/app.py` as the entrypoint and Python 3.11. For new transactions and automatic refreshes, use the [local Docker Compose pipeline](#run-locally).

To regenerate the snapshot after changing the bundled data or model, install the root `requirements.txt` and run `python -m scripts.build_snapshot`.
