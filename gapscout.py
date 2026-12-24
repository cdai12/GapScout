"""Find shared study windows across a weekly timetable."""
import argparse
import re

DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
FIELDS = "person day start end"


def minutes(value):
    if value == "24:00":
        return 1440
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError(f"invalid time {value!r}")
    return int(value[:2]) * 60 + int(value[3:])


def clock(n):
    return f"{n // 60:02}:{n % 60:02}"


def analyze(rows, start="09:00", end="18:00", minimum=60, overnight=False):
    left, right = minutes(start), minutes(end)
    if left >= right or minimum < 1:
        raise ValueError("use a positive duration and increasing day bounds")
    busy = {day: [] for day in DAYS}
    for row in rows:
        day = row["day"]
        a, b = minutes(row["start"]), minutes(row["end"])
        if day not in busy or a == b or (a > b and not overnight):
            raise ValueError(f"invalid meeting {row}")
        parts = [(day, a, b)]
        if a > b:
            following = DAYS[(DAYS.index(day) + 1) % 7]
            parts = [(day, a, 1440), (following, 0, b)]
        for day, a, b in parts:
            if a < b and a < right and b > left:
                busy[day].append((max(left, a), min(right, b)))
    slots = []
    for day, intervals in busy.items():
        cursor = left
        for a, b in sorted(intervals) + [(right, right)]:
            if a - cursor >= minimum:
                slots.append(dict(day=day, start=clock(cursor), end=clock(a),
                                  minutes=a - cursor))
            cursor = max(cursor, b)
    return slots


def find_pairs(slots):
    """Return the longest clock interval shared by each pair of days."""
    pairs = []
    for i, first in enumerate(DAYS):
        for second in DAYS[i + 1:]:
            shared = [
                (max(minutes(a["start"]), minutes(b["start"])),
                 min(minutes(a["end"]), minutes(b["end"])))
                for a in slots if a["day"] == first
                for b in slots if b["day"] == second
            ]
            # The earliest interval wins a tie.
            start, end = max(shared, key=lambda s: (s[1] - s[0], -s[0]), default=(0, 0))
            if end > start:
                pairs.append(dict(days=[first, second], start=clock(start), end=clock(end),
                                  minutes=end - start))
    return pairs


def parse_days(value):
    selected = set()
    for token in value.split(","):
        day = token.strip()
        if day not in DAYS:
            raise argparse.ArgumentTypeError(f"invalid day {day!r}, choose from {', '.join(DAYS)}")
        selected.add(day)
    return selected


def options(parser):
    parser.add_argument("--start", default="09:00")
    parser.add_argument("--end", default="18:00")
    parser.add_argument("--minimum", type=int, default=60)
    parser.add_argument("--overnight", action="store_true",
                        help="let meetings that end before they start run into the next day")


def clock12(value):
    hour, minute = divmod(minutes(value), 60)
    suffix = "AM" if hour % 24 < 12 else "PM"
    time = str(hour % 12 or 12)
    if minute:
        time += f":{minute:02d}"
    return f"{time} {suffix}" + (" (next day)" if hour == 24 else "")


def render(slots, am_pm=False, largest_gap=None):
    if not slots and largest_gap is not None:
        message = f"No shared windows. Largest available gap: {largest_gap} min."
        if largest_gap:
            message += f" Try --minimum {largest_gap}."
        return message
    endpoint = clock12 if am_pm else str
    return "\n".join(
        f"{s['day'] if 'day' in s else ' + '.join(s['days'])}  {endpoint(s['start'])} – {endpoint(s['end'])}  ({s['minutes']} min)"
        for s in slots
    ) or "No shared windows."


def summarize(slots):
    totals = dict.fromkeys(DAYS, 0)
    for slot in slots:
        totals[slot["day"]] += slot["minutes"]
    return totals


def render_summary(totals):
    return "\n".join(f"{day}: {total} min" for day, total in totals.items())


def render_roster(rows):
    busy_days = {}
    for row in rows:
        busy_days.setdefault(row["person"], set()).add(row["day"])
    lines = []
    for person in sorted(busy_days):
        count = len(busy_days[person])
        unit = "day" if count == 1 else "days"
        lines.append(f"{person}: {count} busy {unit}")
    return "\n".join(lines)


def parse_csv(stream):
    import csv
    from itertools import chain

    # Strip an optional UTF-8 BOM before parsing even a quoted first field.
    first_line = stream.readline().removeprefix("\ufeff")
    reader = csv.DictReader(chain((first_line,), stream), strict=True)
    if reader.fieldnames != FIELDS.split():
        raise ValueError(f"expected header {','.join(FIELDS.split())}")
    rows = []
    for row in reader:
        if None in row or not all(v and v.strip() for v in row.values()):
            raise ValueError(f"missing or extra field near line {reader.line_num}")
        rows.append({k: v.strip() for k, v in row.items()})
    if not rows:
        raise ValueError("no data rows")
    return rows


def load(path):
    import sys

    if path == "-":
        return parse_csv(sys.stdin)
    with open(path, encoding="utf-8", newline="") as stream:
        return parse_csv(stream)


def main():
    import csv
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="CSV filename, or - to read standard input")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--roster", action="store_true",
                        help="list people and counts of distinct busy days")
    parser.add_argument("--days", type=parse_days, help="show only selected days, e.g. Mon,Wed")
    parser.add_argument("--longest", type=int, metavar="N",
                        help="show up to N longest shared windows")
    parser.add_argument("--summary", action="store_true", help="show qualifying minutes by day")
    parser.add_argument("--am-pm", action="store_true", help="display times using a 12-hour clock")
    parser.add_argument("--pairs", action="store_true",
                        help="show pairs of days that share a free time of at least --minimum")
    options(parser)
    args = vars(parser.parse_args())
    path = args.pop("file")
    as_json = args.pop("json")
    am_pm = args.pop("am_pm")
    summary = args.pop("summary")
    roster = args.pop("roster")
    days = args.pop("days")
    longest = args.pop("longest")
    pairs = args.pop("pairs")
    if longest is not None and longest < 1:
        parser.error("--longest must be positive")
    if roster and longest is not None:
        parser.error("--longest cannot be combined with --roster")
    if summary and (roster or longest is not None):
        parser.error("--summary cannot be combined with --roster or --longest")
    if pairs and (roster or summary):
        parser.error("--pairs cannot be combined with --roster or --summary")
    try:
        rows = load(path)
        report = analyze(rows, **args)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    if roster:
        # Use the validated original rows, not the time-clipped windows.
        print(render_roster(rows))
        return
    if days is not None:
        report = [slot for slot in report if slot["day"] in days]
    if summary:
        totals = summarize(report)
        if days is not None:
            totals = {day: total for day, total in totals.items() if day in days}
        print(json.dumps(totals, indent=2) if as_json else render_summary(totals))
        return
    if pairs:
        report = [pair for pair in find_pairs(report) if pair["minutes"] >= args["minimum"]]
    if longest is not None:
        report = sorted(report, key=lambda slot: slot["minutes"], reverse=True)[:longest]
    largest_gap = None
    if not as_json and not report:
        # Reuse the clipped interval calculation without the requested minimum.
        gaps = analyze(rows, **{**args, "minimum": 1})
        gaps = [slot for slot in gaps if days is None or slot["day"] in days]
        if pairs:
            gaps = find_pairs(gaps)
        largest_gap = max((slot["minutes"] for slot in gaps), default=0)
    print(json.dumps(report, indent=2) if as_json else
          render(report, am_pm=am_pm, largest_gap=largest_gap))


if __name__ == "__main__":
    main()
