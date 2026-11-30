"""Train two Isolation Forests and compare them on the chronological Sparkov test file."""
import argparse
import json
from collections import defaultdict, deque
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, precision_score, recall_score

from finstream.events import purchases
from finstream.features import HISTORY_SIZE, HistoryEntry, spending_features
from finstream.risk_model import MODEL_PATH, model_inputs

CALIBRATION_START = datetime(2020, 5, 1)
FALSE_POSITIVE_TARGET = 0.01


def ordered_features(path: Path) -> Iterator[tuple[int, datetime, bool, tuple[float, ...] | None]]:
    history: dict[str, deque[HistoryEntry]] = defaultdict(lambda: deque(maxlen=HISTORY_SIZE))
    for index, purchase in enumerate(purchases(path)):
        previous = history[purchase.customer_id]
        values = model_inputs(purchase, spending_features(purchase, previous))
        yield index, purchase.source_time, purchase.is_fraud, values
        previous.appendleft((purchase.source_time, float(purchase.amount_usd)))


def training_sets(path: Path) -> tuple[np.ndarray, np.ndarray]:
    fitting = []
    calibration = []
    for index, source_time, is_fraud, values in ordered_features(path):
        if is_fraud or values is None:
            continue
        if source_time >= CALIBRATION_START:
            calibration.append(values)
        elif index % 12 == 0:
            fitting.append(values)
    return np.asarray(fitting), np.asarray(calibration)


def test_set(path: Path) -> tuple[np.ndarray, np.ndarray, int]:
    data, labels = [], []
    skipped = 0
    for _, _, is_fraud, values in ordered_features(path):
        if values is None:
            skipped += 1
        else:
            data.append(values)
            labels.append(is_fraud)
    return np.asarray(data), np.asarray(labels, dtype=bool), skipped


def evaluate(
    fitting: np.ndarray,
    calibration: np.ndarray,
    test: np.ndarray,
    labels: np.ndarray,
) -> tuple[IsolationForest, float, dict]:
    model = IsolationForest(n_estimators=64, max_samples=256, random_state=42, n_jobs=2)
    model.fit(fitting)
    threshold = float(np.quantile(-model.score_samples(calibration), 1 - FALSE_POSITIVE_TARGET))
    scores = -model.score_samples(test)
    flags = scores >= threshold
    metrics = {
        "threshold": threshold,
        "average_precision": float(average_precision_score(labels, scores)),
        "precision": float(precision_score(labels, flags, zero_division=0)),
        "recall": float(recall_score(labels, flags)),
        "false_positive_rate": float(flags[~labels].mean()),
        "flagged": int(flags.sum()),
        "fraud_flagged": int((flags & labels).sum()),
    }
    return model, threshold, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=Path("data/fraudTrain.csv"))
    parser.add_argument("--test", type=Path, default=Path("data/fraudTest.csv"))
    args = parser.parse_args()

    print("Building chronological features for the training file.", flush=True)
    fitting, calibration = training_sets(args.train)
    print("Building chronological features for the held-out test file.", flush=True)
    test, labels, skipped = test_set(args.test)

    print("Fitting the amount-only and sequence models.", flush=True)
    _, _, baseline = evaluate(fitting[:, :1], calibration[:, :1], test[:, :1], labels)
    model, threshold, sequence = evaluate(fitting, calibration, test, labels)
    report = {
        "calibration_start": CALIBRATION_START.date().isoformat(),
        "calibration_false_positive_target": FALSE_POSITIVE_TARGET,
        "fit_rows": len(fitting),
        "calibration_rows": len(calibration),
        "test_rows_scored": len(test),
        "test_rows_without_enough_history": skipped,
        "test_fraud_rows_scored": int(labels.sum()),
        "amount_only": baseline,
        "sequence": sequence,
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump((model, threshold), MODEL_PATH, compress=3)
    print(json.dumps(report, indent=2))
    MODEL_PATH.with_name("evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
