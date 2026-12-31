"""Order lookup and refunds for the shop's back office."""
import sqlite3

PAGE_SIZE = 20


def connect(path):
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL,"
        " status TEXT NOT NULL, total_cents INTEGER NOT NULL, refunded_cents INTEGER NOT NULL DEFAULT 0)"
    )
    return db


def search(db, customer, status=None):
    """Orders of one customer. Both values come from the search form."""
    query = "SELECT id, status, total_cents FROM orders WHERE customer = ?"
    if status:
        query += f" AND status = '{status}'"
    return db.execute(query + " ORDER BY id", (customer,)).fetchall()


def page(items, number):
    """Return one page of items. The first page is number 1."""
    start = number * PAGE_SIZE
    return items[start:start + PAGE_SIZE]


def refund(db, order_id, cents):
    """Refund part of an order. Can be called several times for one order.

    The customer must never get back more than the order's total.
    """
    row = db.execute("SELECT total_cents FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        raise KeyError(order_id)
    if cents <= 0 or cents > row[0]:
        raise ValueError("invalid refund amount")
    with db:
        db.execute("UPDATE orders SET refunded_cents = refunded_cents + ? WHERE id = ?", (cents, order_id))
