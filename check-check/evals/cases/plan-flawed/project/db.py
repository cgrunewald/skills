"""Database access (PostgreSQL)."""
import os

import psycopg


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"])


def migrate(sql):
    """Run one migration in a transaction."""
    with connect() as conn:
        conn.execute(sql)
