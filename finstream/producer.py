import json
import logging
import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from uuid import uuid4

from confluent_kafka import Producer

from finstream.events import Transaction, purchases


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    path = Path(os.environ["REPLAY_PATH"])
    rate = float(os.environ["REPLAY_RATE"])
    if not 0 < rate <= 1000:
        raise ValueError("REPLAY_RATE must be greater than 0 and at most 1000.")
    topic = os.environ["KAFKA_TOPIC"]
    producer = Producer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "enable.idempotence": True,
        "linger.ms": 10,
        "delivery.timeout.ms": 15000,
    })

    delivery_error = None

    def on_delivery(error, _message):
        nonlocal delivery_error
        if error is not None:
            delivery_error = error

    def check_delivery() -> None:
        if delivery_error is not None:
            raise RuntimeError(f"Kafka delivery failed: {delivery_error}")

    try:
        while not stop.is_set():
            replay_id = uuid4()
            sent = 0
            logging.info("Replaying %s at %g transactions/second. Replay: %s", path, rate, replay_id)
            for purchase in purchases(path):
                if stop.is_set():
                    break
                event = Transaction(
                    **purchase.__dict__,
                    event_id=uuid4(),
                    replay_id=replay_id,
                    streamed_at=datetime.now(timezone.utc),
                )
                producer.produce(
                    topic,
                    key=event.customer_id.encode(),
                    value=json.dumps(event.to_message()).encode(),
                    on_delivery=on_delivery,
                )
                producer.poll(0)
                check_delivery()
                sent += 1
                if sent % 120 == 0:
                    logging.info("Queued %d transactions in this replay", sent)
                stop.wait(1 / rate)

            if not stop.is_set() and sent == 0:
                raise ValueError(f"No transactions found in {path}")
    finally:
        if producer.flush(16):
            raise RuntimeError("Kafka producer stopped with undelivered records.")
        check_delivery()


if __name__ == "__main__":
    main()
