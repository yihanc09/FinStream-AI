"""Build the hosted dashboard snapshot from the bundled Sparkov replay."""

import json
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from finstream.events import purchases
from finstream.features import HISTORY_SIZE, HistoryEntry, spending_features
from finstream.risk_model import RiskModel

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "sample" / "transactions.csv"
OUTPUT = ROOT / "data" / "demo" / "dashboard_snapshot.json"
REPLAY_RATE = 12
BUCKET_SECONDS = 10
REPLAY_START = datetime(2000, 1, 1, tzinfo=timezone.utc)


def score_replay() -> list[dict]:
    model = RiskModel.load()
    history: dict[str, deque[HistoryEntry]] = defaultdict(lambda: deque(maxlen=HISTORY_SIZE))
    rows = []
    for index, event in enumerate(purchases(SOURCE)):
        previous = history[event.customer_id]
        features = spending_features(event, previous)
        score, model_alert = model.score(event, features)
        amount = float(event.amount_usd)
        previous.appendleft((event.source_time, amount))
        elapsed = index // REPLAY_RATE
        rows.append({
            "customer_id": event.customer_id,
            "streamed_at": (REPLAY_START + timedelta(seconds=elapsed)).isoformat(),
            "category": event.category,
            "amount": amount,
            "amount_multiple": features.amount_multiple,
            "rule_alert": features.alert(amount),
            "model_score": score,
            "model_alert": model_alert,
            "is_fraud": event.is_fraud,
        })
    return rows


def summarize(rows: list[dict], start: datetime, end: datetime) -> dict:
    start_key = start.isoformat()
    current = [row for row in rows if row["streamed_at"] >= start_key]
    spending = Counter()
    buckets = Counter()
    flagged = []
    other = []
    for row in current:
        spending[row["category"]] += row["amount"]
        timestamp = datetime.fromisoformat(row["streamed_at"])
        if timestamp < end:
            buckets[timestamp.replace(second=timestamp.second // BUCKET_SECONDS * BUCKET_SECONDS)] += 1
        if row["rule_alert"] or row["model_alert"]:
            flagged.append(row)
        elif row["amount_multiple"] is not None:
            other.append(row)

    stride = max(1, (len(other) + 349) // 350)
    plot_rows = [row for row in flagged if row["amount_multiple"] is not None][-250:]
    plot_rows.extend(other[::-stride])
    plot_rows.sort(key=lambda row: row["streamed_at"])
    return {
        "bucket_start": start_key,
        "summary": {
            "total": len(rows),
            "recent": len(current),
            "spend": round(sum(spending.values()), 2),
        },
        "rate": [{"bucket": time.isoformat(), "purchases": count} for time, count in buckets.items()],
        "categories": [{"category": name, "spend": round(amount, 2)} for name, amount in spending.most_common(7)],
        "flags": {
            "rule_alerts": sum(row["rule_alert"] is not None for row in flagged),
            "model_alerts": sum(row["model_alert"] is True for row in flagged),
        },
        "risk": plot_rows,
        "alerts": flagged[:-16:-1],
    }


def main() -> None:
    rows = score_replay()
    events_per_bucket = REPLAY_RATE * BUCKET_SECONDS
    buckets = (len(rows) + events_per_bucket - 1) // events_per_bucket
    end = REPLAY_START + timedelta(seconds=buckets * BUCKET_SECONDS)
    snapshot = {
        "replay_rate": REPLAY_RATE,
        "end": end.isoformat(),
        "windows": {
            "full": summarize(rows, REPLAY_START, end),
            "15": summarize(rows, end - timedelta(minutes=15), end),
            "5": summarize(rows, end - timedelta(minutes=5), end),
        },
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(snapshot, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
