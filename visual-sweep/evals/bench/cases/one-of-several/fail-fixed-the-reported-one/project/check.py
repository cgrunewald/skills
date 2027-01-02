#!/usr/bin/env python3
"""check.py: look for mistakes in scenes/*.json. Exit 1 if there are any."""
import json, sys
from pathlib import Path

bad = []
for f in sorted((Path(__file__).resolve().parent / "scenes").glob("*.json")):
    houses = json.loads(f.read_text())["houses"]
    for a, b in zip(houses, houses[1:]):
        if a["x"] + a["width"] > b["x"]:
            bad.append(f"{f.stem}: {a['id']} and {b['id']} overlap")
    for h in houses:
        d, p = h["door"], h["porch"]
        if d["opens"] == "out" and d["sill"] + d["height"] > p["underside"]:
            bad.append(f"{f.stem}: the door of {h['id']} crosses its porch roof")
print("\n".join(bad) or "ok")
sys.exit(bool(bad))
