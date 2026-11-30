import os
from pathlib import Path

import psycopg


def connect(*, read_only: bool = False) -> psycopg.Connection:
    return psycopg.connect(
        host=os.environ["PGHOST"],
        port=os.getenv("PGPORT", "5432"),
        dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
        connect_timeout=4,
        options="-c default_transaction_read_only=on" if read_only else "",
    )


if __name__ == "__main__":
    schema = Path(__file__).resolve().parents[1] / "sql" / "schema.sql"
    with connect() as connection:
        connection.execute(schema.read_text(encoding="utf-8"))
    print("PostgreSQL schema is ready.")
