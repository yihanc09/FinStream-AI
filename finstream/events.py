import csv
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import blake2b
from pathlib import Path
from uuid import UUID

REPLAY_COLUMNS = (
    "customer_id", "source_time", "merchant", "category", "amount_usd", "is_fraud"
)


@dataclass(frozen=True)
class Purchase:
    customer_id: str
    source_time: datetime
    merchant: str
    category: str
    amount_usd: Decimal
    is_fraud: bool


@dataclass(frozen=True)
class Transaction(Purchase):
    event_id: UUID
    replay_id: UUID
    streamed_at: datetime

    def to_message(self) -> dict:
        return {
            **self.__dict__,
            "amount_usd": float(self.amount_usd),
            "source_time": self.source_time.isoformat(),
            "streamed_at": self.streamed_at.isoformat(),
            "event_id": str(self.event_id),
            "replay_id": str(self.replay_id),
        }

    @classmethod
    def from_message(cls, data: dict) -> "Transaction":
        return cls(
            **{
                **data,
                "amount_usd": Decimal(str(data["amount_usd"])),
                "source_time": datetime.fromisoformat(data["source_time"]),
                "streamed_at": datetime.fromisoformat(data["streamed_at"]),
                "event_id": UUID(data["event_id"]),
                "replay_id": UUID(data["replay_id"]),
            }
        )


def purchases(path: Path) -> Iterator[Purchase]:
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if set(REPLAY_COLUMNS).issubset(reader.fieldnames or []):
            for row in reader:
                yield Purchase(
                    customer_id=row["customer_id"],
                    source_time=datetime.fromisoformat(row["source_time"]),
                    merchant=row["merchant"],
                    category=row["category"],
                    amount_usd=Decimal(row["amount_usd"]),
                    is_fraud=row["is_fraud"] == "1",
                )
        else:
            for row in reader:
                card = blake2b(row["cc_num"].encode(), digest_size=8, person=b"finstream")
                yield Purchase(
                    customer_id=card.hexdigest(),
                    source_time=datetime.fromisoformat(row["trans_date_trans_time"]),
                    merchant=row["merchant"].removeprefix("fraud_"),
                    category=row["category"],
                    amount_usd=Decimal(row["amt"]),
                    is_fraud=row["is_fraud"] == "1",
                )
