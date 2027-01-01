"""Turn files that reviewers cannot read well into facts they can: profiles of data, frames and timing of media.

Everything here only reads the originals. It states facts and leaves judgement to the reviewers.
"""
import collections, concurrent.futures as cf, csv, json, math, re, shutil, sqlite3, subprocess
from pathlib import Path

IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tiff", ".bmp", ".svg"}
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".opus"}
DATA = {".csv", ".tsv", ".jsonl", ".ndjson", ".json", ".sqlite", ".sqlite3", ".db"}
MAX_ROWS = 1_000_000
csv.field_size_limit(10_000_000)


def kind_of(path):
    ext = Path(path).suffix.lower()
    return next((k for k, exts in (("image", IMAGE), ("video", VIDEO), ("audio", AUDIO), ("data", DATA)) if ext in exts), None)


# --- data --------------------------------------------------------------------

def shape_of(text):
    return re.sub(r"[^\W\d_]+", "a", re.sub(r"\d+", lambda m: "9" * min(len(m[0]), 4), text))[:40]


def number(text):
    try:
        x = float(text)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def profile_column(name, counts, first, n):
    """counts: how often each distinct text occurs. first: where it first occurs. n: rows that have the column."""
    counts = collections.Counter({t: c for t, c in counts.items() if t.strip()})
    filled = sum(counts.values())
    out = [f"### {name}", f"- {filled} filled, {n - filled} empty, {len(counts)} distinct"]
    if not filled:
        return out
    numbers = sorted((x, t) for t in counts if (x := number(t)) is not None)
    count = sum(counts[t] for _, t in numbers)
    if count >= 0.9 * filled:
        total, seen, median = math.fsum(x * counts[t] for x, t in numbers), 0, None
        for x, t in numbers:
            seen += counts[t]
            if seen * 2 >= count:
                median = x
                break
        show = lambda part: ", ".join(f"{t} ({first[t]}" + (f", x{counts[t]})" if counts[t] > 1 else ")") for _, t in part)
        out += [f"- numbers: median {median:g}, mean {total / count:g}, sum {total:.10g}",
                f"- lowest: {show(numbers[:4])}", f"- highest: {show(numbers[-4:])}"]
        if count < filled:
            odd = [f"{t!r} ({first[t]})" for t in counts if number(t) is None][:5]
            out.append(f"- {filled - count} values are not numbers: {', '.join(odd)}")
    else:
        shapes, example = collections.Counter(), {}
        for t, c in counts.items():
            shape = shape_of(t)
            shapes[shape] += c
            example.setdefault(shape, t)
        out.append(f"- first and last in text order: {min(counts)!r}, {max(counts)!r}")
        if 1 < len(shapes) <= 200:
            ranked = shapes.most_common()
            ranked = ranked if len(ranked) <= 8 else ranked[:4] + ranked[-4:]  # the rare ones are the interesting ones
            out.append("- patterns (9 = digits, a = letters), most and least common: " + "; ".join(
                f"{s!r} x{c}, e.g. {example[s]!r} ({first[example[s]]})" for s, c in ranked))
    top = [(v, c) for v, c in counts.most_common(6) if c > 1]
    if not top:
        out.append("- every value is different")
    elif len(counts) >= 0.95 * filled:
        out.append("- nearly unique, but repeated: " + ", ".join(f"{v!r} x{c} (first at {first[v]})" for v, c in top))
    elif len(counts) <= 200:
        out.append("- most common: " + ", ".join(f"{v!r} x{c}" for v, c in top))
    return out


def profile_rows(rows):
    """rows yields (where, dict)."""
    cols, seen, n, repeats, more = {}, {}, 0, [], False
    for where, row in rows:
        if n >= MAX_ROWS:
            more = True
            break
        n += 1
        for k, v in row.items():
            if k not in cols:
                cols[k] = (collections.Counter(), {})
            counts, first = cols[k]
            text = v[:200] if isinstance(v, str) else "" if v is None else json.dumps(v, ensure_ascii=False)[:200]
            counts[text] += 1
            if text not in first:
                first[text] = where
        key = hash(repr(row))
        if key in seen:
            repeats.append((where, seen[key]))
        else:
            seen[key] = where
    out = [f"- {n} rows, {len(cols)} columns" + (f". The file has more; only the first {MAX_ROWS} were read" if more else ""),
           f"- fully repeated rows: {len(repeats)}" + (": " + "; ".join(f"{a} repeats {b}" for a, b in repeats[:5]) if repeats else "")]
    for name, (counts, first) in cols.items():
        have = sum(counts.values())
        out += ["", *profile_column(name, counts, first, have)]
        if have < n:
            out.append(f"- missing altogether in {n - have} rows")
    return out


def csv_rows(path):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(20_000)
        f.seek(0)
        try:
            sep = "\t" if path.suffix.lower() == ".tsv" else csv.Sniffer().sniff(sample, ",;\t|").delimiter
        except csv.Error:
            sep = ","
        r = csv.reader(f, delimiter=sep)
        head = next(r, [])
        for row in r:
            if row:
                d = dict(zip(head, row))
                if len(row) != len(head):
                    d["(wrong number of fields)"] = f"{len(row)} instead of {len(head)}"
                yield f"line {r.line_num}", d


def json_rows(path):
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        if not (isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj)):
            return None
        return ((f"item {i}", x) for i, x in enumerate(obj, 1))

    def lines():
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if line.strip():
                    try:
                        x = json.loads(line)
                    except ValueError:
                        x = {"(not valid JSON)": line.strip()[:80]}
                    yield f"line {i}", x if isinstance(x, dict) else {"value": x}
    return lines()


def profile(path):
    path, ext = Path(path), Path(path).suffix.lower()
    if ext in (".csv", ".tsv"):
        return "\n".join(profile_rows(csv_rows(path)))
    if ext in (".json", ".jsonl", ".ndjson"):
        rows = json_rows(path)
        return "\n".join(profile_rows(rows)) if rows is not None else None
    with open(path, "rb") as f:
        if f.read(15) != b"SQLite format 3":
            return None
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        db.text_factory = lambda b: b.decode("utf-8", "replace")
        out = []
        for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
            cur = db.execute('SELECT * FROM "%s"' % name.replace('"', '""'))
            heads = [d[0] for d in cur.description]
            rows = ((f"row {i}", {h: f"<{len(v)} bytes>" if isinstance(v, bytes) else v for h, v in zip(heads, r)}) for i, r in enumerate(cur, 1))
            out += [f"## Table {name}", f"```sql\n{sql}\n```", *profile_rows(rows), ""]
        return "\n".join(out)
    finally:
        db.close()


# --- media -------------------------------------------------------------------

SCAN_SECONDS = 60


def run(*argv, timeout=30):
    return subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)


def scan(path, what, length, seconds, *args):
    """Run ffmpeg's detectors over the file. Returns (log, note about what was left unscanned)."""
    argv = ["ffmpeg", "-hide_banner", "-nostats", "-hwaccel", "auto", "-i", str(path), *args, "-f", "null", "-"]
    try:
        return run(*argv, timeout=seconds).stderr, []
    except subprocess.TimeoutExpired as e:
        log = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, (bytes, type(None))) else e.stderr
        return log, [f"- the {what} was only partly scanned, because {length / 60:.0f} minutes took too long. Problems later on may be missing here"]


def media(path, out_dir, tag, seconds=None):
    """Facts from ffprobe and ffmpeg, plus still frames of a video. None when ffmpeg is missing."""
    if not (shutil.which("ffprobe") and shutil.which("ffmpeg")):
        return None
    info = json.loads(run("ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)).stdout or "{}")
    if not info.get("streams"):
        return "Could not be read as video or audio."
    streams = [s for s in info["streams"] if not (s.get("disposition") or {}).get("attached_pic")]
    length = float(info.get("format", {}).get("duration") or 0)
    out = [f"- length: {length:.2f} s, format: {info.get('format', {}).get('format_long_name')}"]
    has = {s.get("codec_type") for s in streams}
    for s in streams:
        if s.get("codec_type") == "video":
            out.append(f"- video: {s.get('width')}x{s.get('height')}, {s.get('avg_frame_rate')} frames/s, {s.get('codec_name')}")
        elif s.get("codec_type") == "audio":
            out.append(f"- audio: {s.get('codec_name')}, {s.get('sample_rate')} Hz, {s.get('channels')} channel(s)")
    if "video" in has and "audio" not in has:
        out.append("- there is no audio track")
    if "video" in has and length:
        frames = out_dir / f"{tag}-frames"
        frames.mkdir()
        n = min(24, max(6, math.ceil(length)))

        def still(i):
            t = (i + 0.5) * length / n
            run("ffmpeg", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf", "scale='min(960,iw)':-2",
                str(frames / f"at-{t:07.2f}s.jpg"))
        with cf.ThreadPoolExecutor(4) as ex:
            list(ex.map(still, range(n)))
        out.append(f"- {len(list(frames.iterdir()))} still frames, one every {length / n:.1f} s, named by time: {frames}. Anything between them is not shown")
    # Shrinking first makes the picture scan several times faster and does not hide black or frozen pictures.
    jobs = {"picture": ["-an", "-vf", "fps=10,scale=160:-2,blackdetect=d=0.1,freezedetect=n=-60dB:d=5"]} if "video" in has else {}
    if "audio" in has:
        jobs["sound"] = ["-vn", "-af", "silencedetect=n=-45dB:d=1,volumedetect"]
    spans = [("black picture", r"black_start:([\d.]+) black_end:([\d.]+)"), ("silence", r"silence_start: (-?[\d.]+)[\s\S]*?silence_end: ([\d.]+)"),
             ("picture does not change", r"freeze_start: ([\d.]+)[\s\S]*?freeze_end: ([\d.]+)")]
    with cf.ThreadPoolExecutor(2) as ex:
        for log, note in ex.map(lambda j: scan(path, j[0], length, seconds or SCAN_SECONDS, *j[1]), jobs.items()):
            for label, rx in spans:
                hits = re.findall(rx, log)
                out += [f"- {label}: {float(a):.2f} s to {float(b):.2f} s" for a, b in hits[:20]]
                out += [f"- {label}: {len(hits) - 20} more times"] if len(hits) > 20 else []
            for k in ("mean_volume", "max_volume"):
                if v := re.findall(k + r": (-?[\d.]+ dB)", log):
                    out.append(f"- {k.replace('_', ' ')}: {v[-1]}")
            out += note
    return "\n".join(out)


def image_size(path):
    if path.suffix.lower() == ".svg" or not shutil.which("ffprobe"):
        return None
    out = run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(path)).stdout.split()
    return f"{out[0].strip('x')} pixels" if out and not out[0].startswith("0x") else "could not be read as an image"


def prepare(paths, out_dir, limit=20):
    """Write facts about each data or media file. Returns lines to add to the reviewers' instructions."""
    notes = [f"Measured size of {p}: {size}" for p in [p for p in paths if kind_of(p) == "image"][:50] if (size := image_size(p))]
    todo = [p for p in paths if kind_of(p) in ("data", "video", "audio")]
    clips = sum(kind_of(p) != "data" for p in todo[:limit])
    seconds = max(10, SCAN_SECONDS / max(1, clips))  # many clips share the time
    for i, p in enumerate(todo[:limit]):
        kind, tag = kind_of(p), f"{i}-{re.sub(r'[^A-Za-z0-9.-]+', '_', p.name)}"
        try:
            facts = profile(p) if kind == "data" else media(p, out_dir, tag, seconds)
            if facts is None:
                if kind != "data":
                    notes.append(f"No facts for {p}: ffmpeg is not installed")
                continue
        except Exception as e:  # a damaged file is worth reporting, not a reason to stop
            facts = f"Could not be read: {type(e).__name__}: {str(e)[:300]}"
        f = out_dir / f"{tag}.facts.md"
        f.write_text(f"# {p}\n\nMeasured by a script, over the whole file unless it says otherwise.\n\n{facts}\n")
        notes.append(f"Measured facts about {p}: {f}")
    if len(todo) > limit:
        notes.append(f"{len(todo) - limit} more data or media files were not measured")
    return notes
