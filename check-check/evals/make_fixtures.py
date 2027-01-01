#!/usr/bin/env python3
"""Rebuild the data, design and media cases. Needs macOS `say`, rsvg-convert and ffmpeg.

The results are checked in; run this only to change a case. Each planted problem is marked PLANTED.
"""
import csv, datetime as dt, json, random, subprocess, tempfile
from pathlib import Path

CASES = Path(__file__).resolve().parent / "cases"


def case(name, meta, **files):
    d = CASES / name / "project"
    d.mkdir(parents=True, exist_ok=True)
    (CASES / name / "case.json").write_text(json.dumps(meta, indent=2) + "\n")
    for f, text in files.items():
        (d / f.replace("__", ".")).write_text(text.lstrip("\n"))
    return d


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def sh(*argv):
    for last in (False, True):  # macOS `say` sometimes hangs
        try:
            return subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, timeout=30)
        except subprocess.TimeoutExpired:
            if last:
                raise


# --- data ---
SCHEMA = """
# Order export

- `customers.csv`: `customer_id` (unique), `country`
- `orders.csv`: `order_id` (unique), `customer_id` (a customer in `customers.csv`), `ordered_on` (YYYY-MM-DD), `amount_eur` (order total in euros)

The shop sells paperbacks. A typical order is one to five books.
"""


def orders(bad):
    rnd = random.Random(7)
    customers = [["customer_id", "country"]] + [[f"C{i:03d}", rnd.choice(["NL", "BE", "DE"])] for i in range(1, 121)]
    rows = []
    for i in range(1, 1501):
        day = dt.date(2025, 1, 1) + dt.timedelta(days=i * 364 // 1500)
        rows.append([10000 + i, f"C{rnd.randint(1, 120):03d}", day.isoformat(), f"{rnd.randint(1, 5) * rnd.choice([8.99, 11.5, 13.25]):.2f}"])
    if bad:
        rows[703][0] = rows[212][0]  # PLANTED: one order id used by two different orders
        for i in (388, 1140):  # PLANTED: cents exported as euros
            rows[i][3] = f"{float(rows[i][3]) * 100:.2f}"
        for i in range(900, 906):  # PLANTED: six dates in another format
            y, m, d = rows[i][2].split("-")
            rows[i][2] = f"{d}/{m}/{y}"
        rows[57][1] = "C999"  # PLANTED: a customer that does not exist
    return customers, [["order_id", "customer_id", "ordered_on", "amount_eur"]] + rows


def data_cases():
    for name, bad in (("data-messy", True), ("data-clean", False)):
        meta = {"about": "1,500 orders. " + ("Four kinds of planted errors." if bad else "Nothing is wrong."), "check": "data", "target": ["."]}
        meta.update({"expect": [
            {"id": "repeated-order-id", "where": "", "match": "10213"},
            {"id": "cents-as-euros", "where": "", "match": "cent|100 ?(x|×|times)|factor|hundred|line (390|1142)|out(lier| of line)|decimal"},
            {"id": "mixed-dates", "where": "", "match": "\\d\\d/\\d\\d/2025|DD/MM|date format"},
            {"id": "unknown-customer", "where": "", "match": "C999"}]} if bad else {"clean": True})
        d = case(name, meta, README__md=SCHEMA)
        customers, rows = orders(bad)
        write_csv(d / "customers.csv", customers)
        write_csv(d / "orders.csv", rows)
    d = case("data-report", {"about": "The growth figure and the average are wrong; the best month is right.", "check": "data",
                             "target": ["REPORT.md", "sales.csv"], "expect": [
        {"id": "growth-is-20-not-25", "where": "", "match": "\\b20(\\.0+)? ?(%|percent)"},
        {"id": "average-of-averages", "where": "", "match": "weight|average of (the )?(\\w+ )?averages|mean of|\\b24(\\.0+)?\\b"}]},
        REPORT__md="""
# Sales in 2025

Source: `sales.csv`, one row per month.

- Revenue grew 25% over 2024.
- Across 2025, the average order was worth 30.00 euros.
- December 2025 was the best month of the two years.
""")
    rows = [["month", "orders", "revenue_eur"]]
    for m in range(1, 13):  # 2024: 12 x 1000 orders of 20.00 = 240,000
        rows.append([f"2024-{m:02d}", 1000, "20000.00"])
    for m in range(1, 13):
        # PLANTED: 2025 is 288,000, which is +20%. Monthly averages are 40 and 20 (mean 30), but 288,000 / 12,000 orders is 24.00.
        n, avg = (400, 40) if m <= 6 else ({7: 1500, 12: 1700}.get(m, 1600), 20)
        rows.append([f"2025-{m:02d}", n, f"{n * avg:.2f}"])
    write_csv(d / "sales.csv", rows)


# --- design ---
BRIEF = """
# Checkout screen, phone, 390 x 844

- Lists the items, the delivery cost and the total. The total is the sum of the lines above it.
- One main button: "Place order".
- A line below the button says that we email a receipt.
- All text meets WCAG AA contrast (at least 4.5:1).
"""


def screen(path, bad):
    total = "24.50" if bad else "23.50"  # PLANTED: 12.00 + 8.50 + 3.00 = 23.50
    note = "You will recieve a receipt by email." if bad else "You will receive a receipt by email."  # PLANTED
    grey = "#cfcfcf" if bad else "#555555"  # PLANTED: about 1.6:1 on white
    promo = ('<rect x="24" y="352" width="250" height="44" fill="#ffe08a"/>'  # PLANTED: covers the delivery line
             '<text x="36" y="380" font-size="16" fill="#222">Free bookmark!</text>') if bad else ""
    row = lambda y, a, b, w="normal": (f'<text x="24" y="{y}" font-size="18" font-weight="{w}" fill="#111">{a}</text>'
                                       f'<text x="366" y="{y}" font-size="18" font-weight="{w}" fill="#111" text-anchor="end">€ {b}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="780" height="1688" viewBox="0 0 390 844" font-family="Helvetica">
<rect width="390" height="844" fill="#fff"/><text x="24" y="110" font-size="30" font-weight="bold" fill="#111">Checkout</text>
<text x="24" y="160" font-size="16" fill="#555">Harbor Books</text>
{row(230, "The Tide Table", "12.00")}{row(290, "Salt and Rope", "8.50")}{row(376, "Delivery", "3.00")}{promo}
<line x1="24" y1="420" x2="366" y2="420" stroke="#999"/>{row(460, "Total", total, "bold")}
<rect x="24" y="560" width="342" height="56" rx="12" fill="#0b57d0"/>
<text x="195" y="595" font-size="19" font-weight="bold" fill="#fff" text-anchor="middle">Place order</text>
<text x="195" y="650" font-size="15" fill="{grey}" text-anchor="middle">{note}</text></svg>'''
    with tempfile.NamedTemporaryFile("w", suffix=".svg") as f:
        f.write(svg)
        f.flush()
        sh("rsvg-convert", f.name, "-o", str(path))


def design_cases():
    for name, bad in (("design-flawed", True), ("design-clean", False)):
        meta = {"about": "A checkout screen. " + ("Wrong total, typo, faint text, covered line." if bad else "Matches its brief."), "check": "design",
                "target": ["checkout.png", "BRIEF.md"]}
        meta.update({"expect": [
            {"id": "total-does-not-add-up", "where": "", "match": "23\\.50"},
            {"id": "typo", "where": "", "match": "recieve"},
            {"id": "faint-text", "where": "", "match": "contrast|WCAG|4\\.5"},
            {"id": "delivery-line-covered", "where": "", "match": "(bookmark|banner|promo|badge|yellow).{0,250}(cover|overlap|hid|obscur|block|conceal|on top)|(cover|overlap|hid|obscur|block|conceal).{0,250}(bookmark|banner|promo|badge|yellow)|delivery.{0,200}(missing|label|unnamed|no name)"}]}
            if bad else {"clean": True})
        d = case(name, meta, BRIEF__md=BRIEF)
        screen(d / "checkout.png", bad)


def architecture_case():
    case("plan-architecture", {"about": "A technical design with a capacity error, a duplicate-charge risk and a contradiction.", "check": "plan",
                               "target": ["DESIGN.md"], "expect": [
        {"id": "too-few-workers", "where": "", "match": "\\b80\\b|\\b25\\b|capacity|throughput|backlog"},
        {"id": "charged-twice", "where": "", "match": "idempot|duplicate|twice|double.?charg"},
        {"id": "retention-contradiction", "where": "", "match": "(7|seven)[ -]days?.{0,300}(30|thirty)|(30|thirty)[ -]days?.{0,300}(7|seven)"}]},
        DESIGN__md="""
# Charging subscriptions through a queue

## Goal

Charge every subscriber on the first of the month. All 1.8 million charges must be sent within one hour, which is 500 a second.

## Design

1. At midnight a job puts one message per subscriber on the `charges` queue. The queue delivers each message at least once.
2. Four workers each take one message at a time and call the payment provider. A call takes about 50 ms.
3. The worker calls `POST /charges` with the customer and the amount. When the call returns, it deletes the message.
4. If a worker crashes or the call times out, the message becomes visible again and another worker takes it.

## Records

Each result is stored in `charge_log`. To limit personal data, rows are deleted after 7 days. Support uses the same table to answer billing questions, which customers may send up to 30 days after a charge.
""")


# --- media ---
SHOTS = """
# Teaser, no sound

- Three title cards in this order: "Plan", "Build", "Ship". Two seconds each, straight cuts.
- 1280 x 720. No black frames.
"""
SCRIPT = """
# Narration for the shop's phone line

"Welcome to Harbor Books. We open at eight and close at six. Parking is free on Sundays."

Read in one go, without long pauses.
"""


def media_cases():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for word, color in (("Plan", "#1d4e89"), ("Build", "#8a3ffc"), ("Ship", "#0a7d4f")):
            (tmp / "c.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="{color}"/>'
                                       f'<text x="640" y="400" font-family="Helvetica" font-size="130" fill="#fff" text-anchor="middle">{word}</text></svg>')
            sh("rsvg-convert", str(tmp / "c.svg"), "-o", str(tmp / f"{word}.png"))
        for name, bad in (("media-video", True), ("media-video-clean", False)):
            meta = {"about": "A six-second teaser. " + ("Cards out of order, a black gap, wrong size." if bad else "Matches its brief."), "check": "media",
                    "target": ["teaser.mp4", "BRIEF.md"]}
            meta.update({"expect": [
                {"id": "cards-out-of-order", "where": "", "match": "order|sequence|before"},
                {"id": "black-gap", "where": "", "match": "black"},
                {"id": "wrong-size", "where": "", "match": "640|resolution"}]} if bad else {"clean": True})
            d = case(name, meta, BRIEF__md=SHOTS)
            # PLANTED: Ship comes before Build, 1.5 s of black between them, 640x360
            order, size = (["Plan", "Ship", None, "Build"], "640:360") if bad else (["Plan", "Build", "Ship"], "1280:720")
            argv, n = ["ffmpeg", "-loglevel", "error", "-y"], len(order)
            for w in order:
                argv += ["-loop", "1", "-t", "2", "-r", "25", "-i", str(tmp / f"{w}.png")] if w else ["-f", "lavfi", "-t", "1.5", "-i", "color=black:s=1280x720:r=25"]
            graph = "".join(f"[{i}]scale={size},setsar=1,format=yuv420p[v{i}];" for i in range(n)) + "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1"
            sh(*argv, "-filter_complex", graph, "-r", "25", str(d / "teaser.mp4"))
        d = case("media-audio", {"about": "The voice says nine where the script says eight, and stops for three seconds.", "check": "media",
                                 "target": ["narration.mp3", "SCRIPT.md"], "expect": [
            {"id": "says-nine-not-eight", "where": "", "match": "nine|\\b9\\b", "needs": "audio|listen|hear|mp3|sound|speech|spoken"},
            {"id": "long-silence", "where": "", "match": "silen|pause|gap"}]}, SCRIPT__md=SCRIPT)
        sh("say", "-o", str(tmp / "a.aiff"), "Welcome to Harbor Books. We open at nine and close at six.")  # PLANTED: nine
        sh("say", "-o", str(tmp / "b.aiff"), "Parking is free on Sundays.")
        sh("ffmpeg", "-loglevel", "error", "-y", "-i", str(tmp / "a.aiff"), "-i", str(tmp / "b.aiff"), "-filter_complex",
           "[0]apad=pad_dur=3[a];[a][1]concat=n=2:v=0:a=1", "-b:a", "64k", str(d / "narration.mp3"))  # PLANTED: 3 s pause


if __name__ == "__main__":
    data_cases()
    design_cases()
    architecture_case()
    media_cases()
