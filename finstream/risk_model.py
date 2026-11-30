from dataclasses import dataclass
from math import log1p
from pathlib import Path

import joblib
from sklearn.ensemble import IsolationForest

from finstream.events import Purchase
from finstream.features import SpendingFeatures

MIN_HISTORY = 3
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "sequence.joblib"


def model_inputs(event: Purchase, features: SpendingFeatures) -> tuple[float, ...] | None:
    if features.prior_count < MIN_HISTORY:
        return None
    return (
        log1p(float(event.amount_usd)),
        log1p(features.amount_multiple),
        log1p(min(features.minutes_since_previous, 7 * 24 * 60)),
        float(features.purchases_last_hour),
    )


@dataclass(frozen=True)
class RiskModel:
    forest: IsolationForest
    threshold: float

    @classmethod
    def load(cls) -> "RiskModel":
        forest, threshold = joblib.load(MODEL_PATH)
        return cls(forest, threshold)

    def score(self, event: Purchase, features: SpendingFeatures) -> tuple[float | None, bool | None]:
        values = model_inputs(event, features)
        if values is None:
            return None, None
        score = float(-self.forest.score_samples([values])[0])
        return score, score >= self.threshold
