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


def render(slots):
    return "\n".join(
        f"{s['day']}  {s['start']} – {s['end']}  ({s['minutes']} min)"
        for s in slots
    ) or "No shared windows."


def load(path):
    import csv

    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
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


def main():
    import csv
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--days", type=parse_days, help="show only selected days, e.g. Mon,Wed")
    options(parser)
    args = vars(parser.parse_args())
    path = args.pop("file")
    as_json = args.pop("json")
    days = args.pop("days")
    try:
        report = analyze(load(path), **args)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    if days is not None:
        report = [slot for slot in report if slot["day"] in days]
    print(json.dumps(report, indent=2) if as_json else render(report))


if __name__ == "__main__":
    main()
