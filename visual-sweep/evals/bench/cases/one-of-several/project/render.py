#!/usr/bin/env python3
"""render.py [scene ...]: draw the street from the front and from the side, doors open, into out/<scene>.svg. Metres."""
import json, sys
from pathlib import Path

here = Path(__file__).resolve().parent
S = 40
(here / "out").mkdir(exist_ok=True)
for name in sys.argv[1:] or [p.stem for p in sorted((here / "scenes").glob("*.json"))]:
    out, y0 = [], 5 * S
    for h in json.loads((here / "scenes" / f"{name}.json").read_text())["houses"]:
        x, d, p = h["x"] * S, h["door"], h["porch"]
        out.append(f'<g id="{h["id"]}"><rect x="{x}" y="{y0 - 4 * S}" width="{h["width"] * S}" height="{4 * S}" fill="{h["wall"]}"/>')
        out.append(f'<rect x="{x + d["at"] * S}" y="{y0 - (d["sill"] + d["height"]) * S}" width="{d["width"] * S}" height="{d["height"] * S}" fill="{d["colour"]}"/>')
        # the side view under it: wall on the left, the open door leaf and the porch roof stick out to the right
        y1 = y0 + 6 * S
        out.append(f'<rect x="{x}" y="{y1 - (d["sill"] + d["height"]) * S}" width="{d["width"] * S if d["opens"] == "out" else 0}" height="{d["height"] * S}" fill="{d["colour"]}"/>')
        out.append(f'<rect x="{x}" y="{y1 - (p["underside"] + p["thickness"]) * S}" width="{p["depth"] * S}" height="{p["thickness"] * S}" fill="#553"/></g>')
    (here / "out" / f"{name}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{90 * S}" height="{12 * S}">' + "".join(out) + "</svg>")
    print(f"out/{name}.svg")
