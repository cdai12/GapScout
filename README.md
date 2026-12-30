# GapScout

Find times when everyone in a study group is free.

## Try it locally

Use Python 3.10 or newer from this folder. No dependencies, accounts or network access are required. Use python3 or py if your system needs it.

```sh
python gapscout.py example.csv --minimum 60
python gapscout.py example.csv --days Wed,Mon
python gapscout.py example.csv --roster
python gapscout.py example.csv --json
python gapscout.py --help
```

Use `-` in place of the filename to read UTF-8 CSV from standard input.
All normal options and CSV validation still apply:

```sh
cat example.csv | python gapscout.py - --json
```

This yields the same JSON as reading the file directly. On Windows
PowerShell, use `Get-Content example.csv | python gapscout.py - --json`.
If your standard-input encoding is not UTF-8, run Python with `-X utf8`
(e.g. `python -X utf8 gapscout.py - --json`). Malformed CSV exits with code 2.

Monday has one qualifying window from 11:00 to 12:30. Alex and Sam overlap in the morning, so their blocks merge.

If no windows meet the requested minimum, the text output displays the
largest available gap within the chosen hours and days. When this gap is
positive, it suggests a lower minimum; when fully blocked, it reports zero.
JSON still returns an empty list.

```sh
python gapscout.py example.csv --days Mon --minimum 91
```

This reports a largest available gap of 90 minutes and suggests
`--minimum 90`.

Use `--days` with a comma-separated list of day names (Mon through Sun).
By default, text and JSON results follow calendar order, with repeated days counted once.
Unknown names and empty entries are errors. In the example above, Wednesday
is fully booked, so `--days Wed,Mon` shows only Monday's window.

Use `--longest N` to show up to N qualifying windows, longest first.
N must be a positive integer. Ties retain calendar and start-time order,
and ranking applies after any `--days` filter. Both text and JSON support
this option.

```sh
python gapscout.py example.csv --minimum 60 --longest 2
```

This shows Thursday and Friday's 540-minute windows.

Use `--pairs` to find two different days with the same free time:

```sh
python gapscout.py example.csv --pairs --days Mon,Tue,Thu
```

This lists Monday with Thursday from 11:00 to 12:30, and Tuesday with Thursday
from 14:00 to 18:00. Monday and Tuesday have no free time in common. Each pair
of days is listed once with its longest shared time. The earliest one wins a
tie. `--minimum` sets the shortest shared time to show.

`--pairs` works with `--days`, `--longest` and `--json`. It cannot be combined
with `--roster` or `--summary`.

Use `--summary` to show total qualifying free minutes per day, including
zero-minute days. Only windows meeting `--minimum` count. With `--days`,
the summary lists only selected days, still in calendar order. Add `--json`
to return an object mapping day names to integer minutes.

```sh
python gapscout.py example.csv --summary
python gapscout.py example.csv --minimum 91 --summary --json
```

With default settings, Monday has 90 qualifying minutes and Wednesday
has zero. With a minimum of 91 minutes, Monday also has zero.
The summary cannot be combined with `--roster` or `--longest`; it totals
all qualifying windows rather than a ranked shortlist.

Use `--am-pm` to display window endpoints with a 12-hour clock:

```sh
python gapscout.py example.csv --minimum 60 --am-pm
```

Midnight is 12 AM, noon is 12 PM, and an end time of 24:00 is shown as
12 AM (next day). Nonzero minutes are retained (for example, 9:05 AM).
Input times, durations, JSON output and roster output stay unchanged.

Use `--roster` instead of the normal window display to list each person
alphabetically with their number of distinct busy days. Repeated meetings
on the same day count once. The roster covers the entire validated schedule,
including meetings outside the selected hours or `--days` filter.
With `--overnight`, a meeting counts toward both days if it extends past
midnight. Ending exactly at midnight only counts toward the first day.
The example lists Alex and Sam with two busy days each.
`--roster` is a text-only output mode and cannot be combined with `--json` or `--longest`.

## Select attendees and check for double bookings

```sh
python gapscout.py example.csv --person Sam --days Mon
python gapscout.py example.csv --person Sam --person Alex --audit
python gapscout.py example.csv --audit --json
```

Repeat `--person` to choose people by exact, case-sensitive name. Unknown
names are errors. Selecting Sam alone opens Monday from 09:00 to 10:00.

Use `--audit` before planning to see the overlap interval for each pair of
commitments belonging to the same person. Meetings that just touch are fine.
The audit checks full days without walking buffers or planning limits.
It supports `--days`, `--person`, `--overnight`, and JSON output.

## Bring your own data

Copy the header exactly and replace the example rows. Use UTF-8 CSV.

```csv
person,day,start,end
Alex,Mon,08:30,10:30
Sam,Mon,10:00,11:00
Alex,Mon,12:30,17:30
Sam,Tue,10:00,14:00
Alex,Wed,09:00,18:00
```

Each row blocks a weekly interval for one person in a shared local time zone. Use Mon through Sun and 24-hour HH:MM times. The end is exclusive. Split overnight meetings at 24:00, or use `--overnight`. Missing days count as free, so check that everyone supplied their full schedule. Default hours are 09:00 to 18:00 all week. Use --start and --end to narrow them.

## Overnight meetings

Add `--overnight` to accept meetings that end after midnight. Save this as
`night.csv`:

```csv
person,day,start,end
Alex,Sun,23:00,01:00
```

```sh
python gapscout.py night.csv --start 00:00 --end 24:00 --overnight --days Mon,Sun
```

The meeting blocks Sunday from 23:00 and Monday until 01:00. Sunday night always
runs into Monday of the same weekly timetable. Without the flag, an end time
before the start is an error. Equal start and end times are always an error.

## Combine schedules and plan meetings

Pass several CSV files together to pool their meetings. Each file needs its
own header. Use `-` once to include standard input.

```sh
python gapscout.py alex.csv sam.csv --buffer 10 --grid 15 --session 30
python gapscout.py example.csv --suggest Mon 11:30 45
python gapscout.py example.csv --quorum 1 --days Tue --json
```

- `--buffer N` adds N minutes before and after each meeting within the day.
- `--hours hours.json` replaces the default hours for listed days. For example,
  `{"Sat":["10:00","14:00"],"Sun":null}` keeps Sunday closed.
- `--grid N` rounds each start up to a multiple of N minutes from midnight.
- `--session N` replaces the minimum duration with fixed, nonoverlapping N-minute sessions.
- `--suggest DAY HH:MM MINUTES` ranks the nearest fitting start in each gap.
  Use it without day filters, sessions or grid alignment.
- `--quorum N` shows windows with at least N available people and lists them.
  A change in the available group starts a new window.

## Export windows

```sh
python gapscout.py example.csv --csv > windows.csv
python gapscout.py example.csv --ics 2026-12-28 > windows.ics
```

CSV includes a header even for an empty result. Calendar export requires a
Monday date and at least one window. Events use local time. Both exports
support day filtering and duration ranking. Use text or JSON for pairs,
summaries, suggestions and quorum reports.

## Contribute

Browse [20 improvement ideas](ISSUES.md) and the [contribution guide](CONTRIBUTING.md). Run `python -m unittest -v` before submitting changes.

[MIT license](LICENSE)
