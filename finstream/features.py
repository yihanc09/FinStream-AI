from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from finstream.events import Purchase

HISTORY_SIZE = 20
HistoryEntry = tuple[datetime, float]


@dataclass(frozen=True)
class SpendingFeatures:
    prior_count: int
    baseline_amount: float | None
    amount_multiple: float | None
    minutes_since_previous: float | None
    purchases_last_hour: int

    def alert(self, amount_usd: float) -> str | None:
        if self.prior_count >= 3 and amount_usd >= 300 and self.amount_multiple >= 4:
            return "Large purchase vs. customer history"
        if self.purchases_last_hour >= 3 and amount_usd >= 150:
            return "Rapid repeat purchases"
        return None


def spending_features(event: Purchase, history: Sequence[HistoryEntry]) -> SpendingFeatures:
    """Use only earlier purchases, ordered from newest to oldest."""
    if not history:
        return SpendingFeatures(0, None, None, None, 0)

    minutes = [(event.source_time - source_time).total_seconds() / 60 for source_time, _ in history]
    baseline = median(amount for _, amount in history)
    return SpendingFeatures(
        prior_count=len(history),
        baseline_amount=baseline,
        amount_multiple=float(event.amount_usd) / max(baseline, 1.0),
        minutes_since_previous=max(0.0, minutes[0]),
        purchases_last_hour=sum(0 <= gap <= 60 for gap in minutes),
    )
