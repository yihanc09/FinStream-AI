"""Build the bundled replay from a contiguous stretch of Sparkov's test file."""
import argparse
import csv
from itertools import islice
from pathlib import Path

from finstream.events import REPLAY_COLUMNS, purchases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/sample/transactions.csv"))
    parser.add_argument("--start", type=int, default=1300)
    parser.add_argument("--rows", type=int, default=12000)
    args = parser.parse_args()

    with args.output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=REPLAY_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for purchase in islice(purchases(args.source), args.start, args.start + args.rows):
            writer.writerow({
                **purchase.__dict__,
                "source_time": purchase.source_time.isoformat(),
                "is_fraud": int(purchase.is_fraud),
            })


if __name__ == "__main__":
    main()
