"""Find shared study windows across a weekly timetable."""
import argparse
import re
from datetime import date, datetime, timedelta, timezone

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


def analyze(rows, start="09:00", end="18:00", minimum=60):
    left, right = minutes(start), minutes(end)
    if left >= right or minimum < 1:
        raise ValueError("use a positive duration and increasing day bounds")
    busy = {day: [] for day in DAYS}
    for row in rows:
        day = row["day"]
        a, b = minutes(row["start"]), minutes(row["end"])
        if day not in busy or a >= b:
            raise ValueError(f"invalid meeting {row}")
        if a < right and b > left:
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


def parse_monday(value):
    try:
        monday = date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date {value!r}, use YYYY-MM-DD") from None
    if monday.weekday():
        raise argparse.ArgumentTypeError(f"{value} is not a Monday")
    return monday


def render_ics(slots, monday, stamp):
    """Write windows as calendar events in floating local time."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//GapScout//EN"]
    midnight = datetime(monday.year, monday.month, monday.day)
    for slot in slots:
        day = midnight + timedelta(days=DAYS.index(slot["day"]))
        # Adding minutes moves 24:00 to the next date.
        start, end = (
            (day + timedelta(minutes=minutes(slot[key]))).isoformat()
            .replace("-", "").replace(":", "")
            for key in ("start", "end")
        )
        lines += ["BEGIN:VEVENT", f"UID:{start}-{end}@gapscout", f"DTSTAMP:{stamp}",
                  f"DTSTART:{start}", f"DTEND:{end}", "SUMMARY:Shared free time",
                  "END:VEVENT"]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])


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
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="CSV filename, or - to read standard input")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--roster", action="store_true",
                        help="list people and counts of distinct busy days")
    output.add_argument("--ics", type=parse_monday, metavar="MONDAY",
                        help="write calendar events for the week starting on this date")
    parser.add_argument("--days", type=parse_days, help="show only selected days, e.g. Mon,Wed")
    parser.add_argument("--longest", type=int, metavar="N",
                        help="show up to N longest shared windows")
    parser.add_argument("--summary", action="store_true", help="show qualifying minutes by day")
    parser.add_argument("--am-pm", action="store_true", help="display times using a 12-hour clock")
    options(parser)
    args = vars(parser.parse_args())
    path = args.pop("file")
    as_json = args.pop("json")
    am_pm = args.pop("am_pm")
    summary = args.pop("summary")
    roster = args.pop("roster")
    monday = args.pop("ics")
    days = args.pop("days")
    longest = args.pop("longest")
    if longest is not None and longest < 1:
        parser.error("--longest must be positive")
    if roster and longest is not None:
        parser.error("--longest cannot be combined with --roster")
    if summary and (roster or longest is not None):
        parser.error("--summary cannot be combined with --roster or --longest")
    if summary and monday is not None:
        parser.error("--summary cannot be combined with --ics")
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
    if longest is not None:
        report = sorted(report, key=lambda slot: slot["minutes"], reverse=True)[:longest]
    if monday is not None:
        if not report:
            parser.error("no shared windows to export")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        try:
            calendar = render_ics(report, monday, stamp)
        except OverflowError as error:
            parser.error(str(error))
        # Calendar files need CRLF line endings on every system.
        sys.stdout.buffer.write(calendar.encode("utf-8"))
        return
    largest_gap = None
    if not as_json and not report:
        # Reuse the clipped interval calculation without the requested minimum.
        gaps = analyze(rows, **{**args, "minimum": 1})
        largest_gap = max(
            (slot["minutes"] for slot in gaps if days is None or slot["day"] in days),
            default=0,
        )
    print(json.dumps(report, indent=2) if as_json else
          render(report, am_pm=am_pm, largest_gap=largest_gap))


if __name__ == "__main__":
    main()
