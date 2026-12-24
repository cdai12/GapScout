# GapScout v1.0.0

GapScout runs locally with Python 3.10 or newer and uses only the standard library.
Download and extract the source archive, then run these commands in its folder.

```sh
python gapscout.py example.csv --person Sam --days Mon
python gapscout.py example.csv --audit
python -m unittest -v
```

- Combine weekly schedules from CSV files or standard input.
- Select attendees and check for double bookings, including overnight overlaps.
- Find recurring windows, quorum meetings and fixed-length sessions.
- Customize daily hours, walking buffers, start times and duration rankings.
- Export windows as JSON, CSV or iCalendar.

See [README.md](README.md) for input formats and worked examples.
