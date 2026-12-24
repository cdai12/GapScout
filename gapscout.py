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


def read_meetings(rows, start, end, minimum):
    """Validate the input and clip meetings to the chosen hours."""
    left, right = minutes(start), minutes(end)
    if left >= right or minimum < 1:
        raise ValueError("use a positive duration and increasing day bounds")
    meetings = {day: [] for day in DAYS}
    for row in rows:
        day = row["day"]
        a, b = minutes(row["start"]), minutes(row["end"])
        if day not in meetings or a >= b:
            raise ValueError(f"invalid meeting {row}")
        if a < right and b > left:
            meetings[day].append((max(left, a), min(right, b), row["person"]))
    return left, right, meetings


def analyze(rows, start="09:00", end="18:00", minimum=60):
    left, right, busy = read_meetings(rows, start, end, minimum)
    slots = []
    for day, intervals in busy.items():
        cursor = left
        for a, b in sorted((a, b) for a, b, _ in intervals) + [(right, right)]:
            if a - cursor >= minimum:
                slots.append(dict(day=day, start=clock(cursor), end=clock(a),
                                  minutes=a - cursor))
            cursor = max(cursor, b)
    return slots


def find_quorum(rows, quorum, start="09:00", end="18:00", minimum=60):
    """Find windows where enough people are free, split when the group changes."""
    left, right, meetings = read_meetings(rows, start, end, minimum)
    everyone = sorted({row["person"] for row in rows})
    if not 1 <= quorum <= len(everyone):
        raise ValueError(f"quorum must be between 1 and {len(everyone)}")
    slots = []
    for day, busy in meetings.items():
        edges = sorted({left, right}.union(*((a, b) for a, b, _ in busy)))
        windows = []
        for a, b in zip(edges, edges[1:]):
            away = {person for x, y, person in busy if x < b and y > a}
            group = [person for person in everyone if person not in away]
            if windows and windows[-1][2] == group:
                windows[-1][1] = b
            else:
                windows.append([a, b, group])
        slots.extend(dict(day=day, start=clock(a), end=clock(b), minutes=b - a, people=group)
                     for a, b, group in windows
                     if len(group) >= quorum and b - a >= minimum)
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
        f"{s['day']}  {endpoint(s['start'])} – {endpoint(s['end'])}  ({s['minutes']} min)"
        + (f"  {', '.join(s['people'])}" if "people" in s else "")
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
    parser.add_argument("--quorum", type=int, metavar="K",
                        help="show windows where at least K people are free, and who they are")
    options(parser)
    args = vars(parser.parse_args())
    path = args.pop("file")
    as_json = args.pop("json")
    am_pm = args.pop("am_pm")
    summary = args.pop("summary")
    roster = args.pop("roster")
    days = args.pop("days")
    longest = args.pop("longest")
    quorum = args.pop("quorum")
    if longest is not None and longest < 1:
        parser.error("--longest must be positive")
    if roster and longest is not None:
        parser.error("--longest cannot be combined with --roster")
    if summary and (roster or longest is not None):
        parser.error("--summary cannot be combined with --roster or --longest")
    if quorum is not None and (roster or summary):
        parser.error("--quorum cannot be combined with --roster or --summary")

    def search(**bounds):
        if quorum is None:
            return analyze(rows, **bounds)
        return find_quorum(rows, quorum, **bounds)

    try:
        rows = load(path)
        report = search(**args)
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
    if longest is not None:
        report = sorted(report, key=lambda slot: slot["minutes"], reverse=True)[:longest]
    largest_gap = None
    if not as_json and not report:
        # Reuse the clipped interval calculation without the requested minimum.
        gaps = search(**{**args, "minimum": 1})
        largest_gap = max(
            (slot["minutes"] for slot in gaps if days is None or slot["day"] in days),
            default=0,
        )
    print(json.dumps(report, indent=2) if as_json else
          render(report, am_pm=am_pm, largest_gap=largest_gap))


if __name__ == "__main__":
    main()
