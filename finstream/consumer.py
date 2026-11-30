import json
import logging
import os
import signal
from collections.abc import Callable
from threading import Event

from confluent_kafka import Consumer, KafkaException
from psycopg import Connection

from finstream.database import connect
from finstream.events import Transaction


def consume(group: str, handle: Callable[[Connection, Transaction], None]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    topic = os.environ["KAFKA_TOPIC"]
    consumer = Consumer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "group.id": group,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
    })

    try:
        consumer.subscribe([topic])
        logging.info("Subscribed to %s as %s", topic, group)
        with connect() as connection:
            while not stop.is_set():
                message = consumer.poll(1.0)
                if message is None:
                    continue
                if message.error():
                    raise KafkaException(message.error())

                event = Transaction.from_message(json.loads(message.value()))
                with connection.transaction():
                    handle(connection, event)
                # A crash between these commits can replay the same event ID.
                consumer.commit(message=message, asynchronous=False)
    finally:
        consumer.close()
