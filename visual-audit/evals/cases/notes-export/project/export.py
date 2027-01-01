"""Export notes to a dated JSON file."""
import datetime
import json
import sqlite3
import sys


def export(db):
    rows = sqlite3.connect(db).execute("SELECT id, title, body FROM notes WHERE deleted = 0")
    notes = [{"id": i, "title": t, "body": b} for i, t, b in rows]
    name = f"notes-{datetime.date.today()}.json"
    with open(name, "w") as f:
        json.dump(notes, f, indent=2)
    return name


if __name__ == "__main__":
    export(sys.argv[1])
