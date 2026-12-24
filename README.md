# GapScout

Find times when everyone in a study group is free.

## Try it locally

Use Python 3.10 or newer from this folder. No dependencies, accounts or network access are required. Use python3 or py if your system needs it.

```sh
python gapscout.py example.csv --minimum 60
python gapscout.py example.csv --days Wed,Mon
python gapscout.py example.csv --buffer 10
python gapscout.py example.csv --json
python gapscout.py --help
```

Monday has one qualifying window from 11:00 to 12:30. Alex and Sam overlap in the morning, so their blocks merge.

Use `--days` with a comma-separated list of day names (Mon through Sun).
Text and JSON results follow calendar order, with repeated days counted once.
Unknown names and empty entries are errors. In the example above, Wednesday
is fully booked, so `--days Wed,Mon` shows only Monday's window.

Use `--buffer N` to block N minutes before and after every meeting, for example
to leave time to walk between rooms. With `--buffer 10`, Monday's window becomes
11:10 to 12:20 (70 minutes). Buffers apply before `--minimum` is checked, so
short windows can drop out. A meeting just outside the day bounds can still
block time inside them. Buffers stay within the meeting's own day. The default
is 0 and negative values are errors.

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

Each row blocks a weekly interval for one person in a shared local time zone. Use Mon through Sun and 24-hour HH:MM times. The end is exclusive. Split overnight meetings at 24:00. Missing days count as free, so check that everyone supplied their full schedule. Default hours are 09:00 to 18:00 all week. Use --start and --end to narrow them.

## Contribute

Browse [20 improvement ideas](ISSUES.md) and the [contribution guide](CONTRIBUTING.md). Run `python -m unittest -v` before submitting changes.

[MIT license](LICENSE)
