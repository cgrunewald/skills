"""Store bookings for the beginner class."""
import json
import pathlib

FILE = pathlib.Path("bookings.json")
LIMIT = 8


def book(date, name, phone):
    data = json.loads(FILE.read_text()) if FILE.exists() else {}
    people = data.setdefault(date, [])
    if len(people) > LIMIT:
        return "Sorry, this class is full."
    people.append({"name": name, "phone": phone})
    FILE.write_text(json.dumps(data))
    return "You are booked. Wear loose clothes. Climbing shoes are included."
