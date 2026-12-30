"""Find shared study windows across a weekly timetable."""
import argparse
import re
import sys
from datetime import date, datetime, timedelta, timezone

WINDOW_FIELDS = "day start end minutes"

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


def meeting(row, overnight):
    day = row["day"]
    a, b = minutes(row["start"]), minutes(row["end"])
    if day not in DAYS or a == b or (a > b and not overnight):
        raise ValueError(f"invalid meeting {row}")
    if a > b:
        following = DAYS[(DAYS.index(day) + 1) % 7]
        return [(day, a, 1440), (following, 0, b)]
    return [(day, a, b)]


def select_people(rows, names):
    if not names:
        return rows
    selected = set(names)
    missing = selected.difference(row["person"] for row in rows)
    if missing:
        raise ValueError("unknown attendee(s): " + ", ".join(sorted(missing)))
    return [row for row in rows if row["person"] in selected]


def audit(rows, overnight=False, days=None):
    """Report each conflicting pair using the actual times before buffers."""
    groups = {}
    for row in rows:
        for day, start, end in meeting(row, overnight):
            if start < end and (days is None or day in days):
                groups.setdefault((row["person"], day), []).append((start, end))
    conflicts = []
    for person, day in sorted(groups, key=lambda key: (key[0], DAYS.index(key[1]))):
        active = []
        for start, end in sorted(groups[person, day]):
            active = [stop for stop in active if stop > start]
            for stop in active:
                conflicts.append(dict(person=person, day=day, start=clock(start),
                                      end=clock(min(stop, end))))
            active.append(end)
    return conflicts


def windows(left, right, busy, everyone, quorum):
    if quorum is None:
        cursor = left
        for a, b, _ in sorted(busy) + [(right, right, "")]:
            if cursor < a:
                yield cursor, a, None
            cursor = max(cursor, b)
        return

    edges = sorted({left, right}.union(*((a, b) for a, b, _ in busy)))
    spans = []
    for a, b in zip(edges, edges[1:]):
        away = {person for x, y, person in busy if x < b and y > a}
        group = [person for person in everyone if person not in away]
        if spans and spans[-1][2] == group:
            spans[-1][1] = b
        else:
            spans.append([a, b, group])
    for a, b, group in spans:
        if len(group) >= quorum:
            yield a, b, group


def analyze(rows, start="09:00", end="18:00", minimum=60, overnight=False,
            buffer=0, hours=None, grid=1, session=None, quorum=None):
    bounds = minutes(start), minutes(end)
    if bounds[0] >= bounds[1] or minimum < 1:
        raise ValueError("use a positive duration and increasing day bounds")
    if buffer < 0 or grid < 1 or (session is not None and session < 1):
        raise ValueError("buffer must be nonnegative and grid and session must be positive")
    busy = {day: [] for day in DAYS}
    people = set()
    for row in rows:
        person = row.get("person", "")
        people.add(person)
        for day, a, b in meeting(row, overnight):
            if a < b:
                busy[day].append((a - buffer, b + buffer, person))
    everyone = sorted(people)
    if quorum is not None and not 1 <= quorum <= len(everyone):
        raise ValueError(f"quorum must be between 1 and {len(everyone)}")
    slots = []
    for day, intervals in busy.items():
        span = (hours or {}).get(day, (start, end))
        if span is None:
            continue
        left, right = map(minutes, span)
        clipped = [(max(left, a), min(right, b), person)
                   for a, b, person in intervals if a < right and b > left]
        for a, b, group in windows(left, right, clipped, everyone, quorum):
            begin = (a + grid - 1) // grid * grid
            while b - begin >= (session or minimum):
                finish = begin + session if session else b
                slot = dict(day=day, start=clock(begin), end=clock(finish),
                            minutes=finish - begin)
                if group is not None:
                    slot["people"] = group
                slots.append(slot)
                if not session:
                    break
                begin = (finish + grid - 1) // grid * grid
    return slots


def find_quorum(rows, quorum, start="09:00", end="18:00", minimum=60):
    return analyze(rows, start, end, minimum, quorum=quorum)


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


def render(slots, am_pm=False, largest_gap=None, option="--minimum"):
    if not slots and largest_gap is not None:
        message = f"No shared windows. Largest available gap: {largest_gap} min."
        if largest_gap:
            message += f" Try {option} {largest_gap}."
        return message
    endpoint = clock12 if am_pm else str
    return "\n".join(
        f"{s['day'] if 'day' in s else ' + '.join(s['days'])}  {endpoint(s['start'])} – {endpoint(s['end'])}  ({s['minutes']} min)"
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


def render_roster(rows, overnight=False):
    busy_days = {}
    for row in rows:
        for day, start, end in meeting(row, overnight):
            if start < end:
                busy_days.setdefault(row["person"], set()).add(day)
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
    if path == "-":
        import io

        if not hasattr(sys.stdin, "buffer"):
            return parse_csv(sys.stdin)
        stream = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", newline="")
        try:
            return parse_csv(stream)
        finally:
            stream.detach()
    with open(path, encoding="utf-8", newline="") as stream:
        return parse_csv(stream)


def suggest(rows, day, wanted, length, start="09:00", end="18:00", **settings):
    """Closest start in each gap that fits the meeting, nearest first."""
    if day not in DAYS:
        raise ValueError(f"invalid day {day!r}, choose from {', '.join(DAYS)}")
    target, length = minutes(wanted), int(length)
    options = []
    for slot in analyze(rows, start, end, length, **settings):
        if slot["day"] == day:
            latest = minutes(slot["end"]) - length
            begin = min(max(target, minutes(slot["start"])), latest)
            options.append((abs(begin - target), begin))
    return [dict(day=day, start=clock(begin), end=clock(begin + length),
                 minutes=length, distance=distance)
            for distance, begin in sorted(options)]


def render_suggestions(options):
    return "\n".join(
        f"{s['day']}  {s['start']} – {s['end']}  ({s['distance']} min away)"
        for s in options
    ) or "No start fits that day."


def load_hours(path):
    """Read a JSON object of day names to [start, end], or null when closed."""
    import json

    with open(path, encoding="utf-8-sig") as stream:
        hours = json.load(stream)
    if not isinstance(hours, dict):
        raise ValueError("hours file must be an object of day names")
    for day, span in hours.items():
        if day not in DAYS:
            raise ValueError(f"invalid day {day!r} in hours file")
        if span is None:
            continue
        if not (isinstance(span, list) and len(span) == 2
                and all(isinstance(value, str) for value in span)):
            raise ValueError(f"hours for {day} must be [start, end] or null")
        if minutes(span[0]) >= minutes(span[1]):
            raise ValueError(f"hours for {day} must end after they start")
    return hours


def write_csv(slots, stream):
    import csv

    columns = WINDOW_FIELDS.split()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([slot[column] for column in columns] for slot in slots)


def load_all(paths, overnight=False):
    import csv

    if len(paths) == 1:
        return load(paths[0])
    if paths.count("-") > 1:
        raise ValueError("standard input can only be read once")
    rows = []
    for path in paths:
        try:
            loaded = load(path)
            for row in loaded:
                meeting(row, overnight)
        except (ValueError, csv.Error) as error:
            raise ValueError(f"{path}: {error}") from error
        rows.extend(loaded)
    return rows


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


def main():
    import csv
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="+", help="CSV filename, or - to read standard input")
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
    output.add_argument("--csv", action="store_true", help="write windows as CSV")
    output.add_argument("--ics", type=parse_monday, metavar="MONDAY")
    parser.add_argument("--suggest", nargs=3, metavar=("DAY", "HH:MM", "MINUTES"))
    parser.add_argument("--hours", metavar="FILE")
    parser.add_argument("--quorum", type=int)
    parser.add_argument("--session", type=int)
    parser.add_argument("--buffer", type=int, default=0)
    parser.add_argument("--grid", type=int, default=1)
    parser.add_argument("--person", action="append", metavar="NAME",
                        help="include this attendee (repeat to select several)")
    parser.add_argument("--audit", action="store_true",
                        help="list each person's double bookings instead of planning")
    options(parser)
    args = vars(parser.parse_args())
    paths = args.pop("file")
    people = args.pop("person")
    auditing = args.pop("audit")
    as_csv = args.pop("csv")
    monday = args.pop("ics")
    wanted = args.pop("suggest")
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
        if (as_csv or monday) and (summary or pairs or wanted or args["quorum"] is not None):
            parser.error("CSV and calendar exports cannot be combined with other reports")
        if args["quorum"] is not None and (summary or roster or pairs or wanted):
            parser.error("--quorum cannot be combined with another report")
        if auditing and (as_csv or monday or summary or pairs or wanted or roster
                         or args["quorum"] is not None or longest is not None):
            parser.error("--audit cannot be combined with another report")
        if args["hours"] is not None:
            args["hours"] = load_hours(args["hours"])
        rows = select_people(load_all(paths, args["overnight"]), people)
        if auditing:
            conflicts = audit(rows, args["overnight"], days)
            endpoint = clock12 if am_pm else str
            if as_json:
                print(json.dumps(conflicts, indent=2))
            else:
                for item in conflicts:
                    print(item["person"], item["day"], endpoint(item["start"]),
                          "–", endpoint(item["end"]))
                if not conflicts:
                    print("No double bookings.")
            return
        if wanted:
            if days or pairs or summary or roster or args["session"] is not None or args["grid"] != 1:
                parser.error("--suggest requires an unfiltered day and no grid or session")
            args.pop("minimum")
            report = suggest(rows, *wanted, **args)
        else:
            report = analyze(rows, **args)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    if roster:
        # Use the validated original rows, not the time-clipped windows.
        print(render_roster(rows, args["overnight"]))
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
        report = [pair for pair in find_pairs(report) if pair["minutes"] >= (args["session"] or args["minimum"])]
    if longest is not None:
        report = sorted(report, key=lambda slot: slot["minutes"], reverse=True)[:longest]
    if wanted:
        print(json.dumps(report, indent=2) if as_json else render_suggestions(report))
        return
    if as_csv:
        write_csv(report, sys.stdout)
        return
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
        gaps = analyze(rows, **{**args, "minimum": 1, "session": None})
        gaps = [slot for slot in gaps if days is None or slot["day"] in days]
        if pairs:
            gaps = find_pairs(gaps)
        largest_gap = max((slot["minutes"] for slot in gaps), default=0)
    print(json.dumps(report, indent=2) if as_json else
          render(report, am_pm=am_pm, largest_gap=largest_gap,
                 option="--session" if args["session"] else "--minimum"))


if __name__ == "__main__":
    main()
