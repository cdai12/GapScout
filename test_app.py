import csv
from datetime import date
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import gapscout as app


class Tests(unittest.TestCase):
    def setUp(self):
        self.rows = app.load("example.csv")
        self.result = app.analyze(self.rows)

    def test_json(self):
        raw = subprocess.check_output([sys.executable, "gapscout.py", "example.csv", "--json"])
        self.assertEqual(json.loads(raw), self.result)

    def test_wrong_header(self):
        with self.assertRaises(ValueError):
            app.load("README.md")

    def test_merge(self):
        self.assertEqual(self.result[0], dict(day="Mon", start="11:00", end="12:30", minutes=90))

    def test_boundary(self):
        self.assertEqual(self.result[1]["minutes"], 60)

    def test_blocked(self):
        self.assertFalse(any(s["day"] == "Wed" for s in self.result))

    def test_clip(self):
        self.assertEqual(app.analyze(self.rows, "11:30", "12:30")[0]["minutes"], 60)

    def test_bad_clock(self):
        with self.assertRaises(ValueError):
            app.minutes("24:01")


class DaysTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "schedule.csv"
        path.write_text("person,day,start,end\nAlex,Mon,09:00,10:00\n", encoding="utf-8")
        self.command = [sys.executable, "gapscout.py", str(path), "--days"]

    def test_days_in_week_order(self):
        output = subprocess.check_output(self.command + ["Wed,Mon"], text=True)
        self.assertEqual([line.split()[0] for line in output.splitlines()], ["Mon", "Wed"])

    def test_repeated_free_day_json(self):
        output = subprocess.check_output(self.command + ["Wed,Wed", "--json"])
        self.assertEqual(json.loads(output), [
            dict(day="Wed", start="09:00", end="18:00", minutes=540)
        ])

    def test_invalid_days(self):
        for value in ("Mon,Foo", "Mon,,Wed", ",Mon", "Wed,", ""):
            with self.subTest(value=value):
                result = subprocess.run(self.command + [value], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("argument --days:", result.stderr)


class OvernightTests(unittest.TestCase):
    def slots(self, day, start, end, **kwargs):
        rows = [dict(person="Alex", day=day, start=start, end=end)]
        result = app.analyze(rows, minimum=1, overnight=True, **kwargs)
        return {name: [(s["start"], s["end"]) for s in result if s["day"] == name]
                for name in app.DAYS}

    def run_cli(self, start, end, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            path.write_text(f"person,day,start,end\nAlex,Sun,{start},{end}\n", encoding="utf-8")
            return subprocess.run([sys.executable, "gapscout.py", str(path), *args],
                                  capture_output=True, text=True)

    def test_sunday_wraps_to_monday_cli(self):
        result = self.run_cli("23:00", "01:00", "--overnight", "--start", "00:00",
                              "--end", "24:00", "--days", "Mon,Sun", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            dict(day="Mon", start="01:00", end="24:00", minutes=1380),
            dict(day="Sun", start="00:00", end="23:00", minutes=1380),
        ])

    def test_daytime_bounds(self):
        slots = self.slots("Mon", "17:00", "10:00")
        self.assertEqual(slots["Mon"], [("09:00", "17:00")])
        self.assertEqual(slots["Tue"], [("10:00", "18:00")])
        self.assertEqual(slots["Wed"], [("09:00", "18:00")])

    def test_night_outside_daytime_bounds(self):
        slots = self.slots("Sun", "23:00", "01:00")
        self.assertTrue(all(value == [("09:00", "18:00")] for value in slots.values()))

    def test_midnight_edges_leave_no_fragment(self):
        whole_day = dict(start="00:00", end="24:00")
        rows = [dict(person="Alex", day="Sun", start="23:00", end="00:00"),
                dict(person="Sam", day="Tue", start="24:00", end="01:00")]
        result = app.analyze(rows, minimum=1, overnight=True, **whole_day)
        slots = [(s["day"], s["start"], s["end"]) for s in result]
        self.assertEqual(slots, [
            ("Mon", "00:00", "24:00"), ("Tue", "00:00", "24:00"), ("Wed", "01:00", "24:00"),
            ("Thu", "00:00", "24:00"), ("Fri", "00:00", "24:00"), ("Sat", "00:00", "24:00"),
            ("Sun", "00:00", "23:00"),
        ])

    def test_same_day_meetings_are_unchanged(self):
        rows = app.load("example.csv")
        self.assertEqual(app.analyze(rows, overnight=True), app.analyze(rows))

    def test_rejected_times_cli(self):
        for start, end, args in (("23:00", "01:00", []), ("10:00", "10:00", []),
                                 ("10:00", "10:00", ["--overnight"])):
            with self.subTest(start=start, args=args):
                result = self.run_cli(start, end, *args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("invalid meeting", result.stderr)


class RosterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "schedule.csv"
        self.path.write_text(
            "person,day,start,end\n"
            "Sam,Tue,10:00,14:00\n"
            "Alex,Mon,08:30,10:30\n"
            "Alex,Wed,09:00,18:00\n"
            "Alex,Fri,07:00,08:00\n"
            "Sam,Mon,10:00,11:00\n"
            "Alex,Mon,08:30,10:30\n",
            encoding="utf-8",
        )
        self.command = [sys.executable, "gapscout.py", str(self.path), "--roster"]

    def test_distinct_days_and_sorted_names(self):
        output = subprocess.check_output(self.command, text=True)
        self.assertEqual(output.splitlines(), ["Alex: 3 busy days", "Sam: 2 busy days"])

    def test_overnight_roster(self):
        self.path.write_text("person,day,start,end\n"
                             "Alex,Sun,23:00,01:00\n"
                             "Alex,Mon,12:00,13:00\n"
                             "Sam,Sun,23:00,00:00\n"
                             "Lee,Sun,23:00,01:00\n", encoding="utf-8")
        result = subprocess.check_output(self.command + ["--overnight"], text=True)
        self.assertEqual(result.splitlines(), ["Alex: 2 busy days", "Lee: 2 busy days",
                                               "Sam: 1 busy day"])

    def test_roster_ignores_time_clipping_and_day_filter(self):
        output = subprocess.check_output(
            self.command + ["--start", "15:00", "--end", "16:00", "--days", "Wed"],
            text=True,
        )
        self.assertEqual(output.splitlines(), ["Alex: 3 busy days", "Sam: 2 busy days"])

    def test_single_busy_day(self):
        self.path.write_text(
            "person,day,start,end\nLee,Sun,09:00,10:00\nLee,Sun,11:00,12:00\n",
            encoding="utf-8",
        )
        self.assertEqual(subprocess.check_output(self.command, text=True).strip(),
                         "Lee: 1 busy day")

    def test_invalid_meeting_rejected(self):
        self.path.write_text(
            "person,day,start,end\nAlex,Mon,08:00,07:00\n", encoding="utf-8"
        )
        result = subprocess.run(self.command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid meeting", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_roster_and_json_are_mutually_exclusive(self):
        result = subprocess.run(self.command + ["--json"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("not allowed with argument", result.stderr)


class LongestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "schedule.csv"
        path.write_text(
            "person,day,start,end\n"
            "Alex,Tue,09:00,12:00\n"
            "Alex,Wed,09:00,10:00\n"
            "Alex,Mon,11:00,12:00\n",
            encoding="utf-8",
        )
        self.command = [
            sys.executable, "gapscout.py", str(path),
            "--start", "09:00", "--end", "14:00", "--days", "Wed,Tue,Mon",
        ]
        self.ranked = [
            dict(day="Wed", start="10:00", end="14:00", minutes=240),
            dict(day="Mon", start="09:00", end="11:00", minutes=120),
            dict(day="Mon", start="12:00", end="14:00", minutes=120),
            dict(day="Tue", start="12:00", end="14:00", minutes=120),
        ]

    def test_tie_at_cutoff_json(self):
        output = subprocess.check_output(self.command + ["--longest", "3", "--json"])
        self.assertEqual(json.loads(output), self.ranked[:3])

    def test_larger_than_result_count(self):
        output = subprocess.check_output(self.command + ["--longest", "20", "--json"])
        self.assertEqual(json.loads(output), self.ranked)

    def test_ranked_text(self):
        output = subprocess.check_output(self.command + ["--longest", "2"], text=True)
        self.assertEqual(
            output.splitlines(),
            ["Wed  10:00 – 14:00  (240 min)", "Mon  09:00 – 11:00  (120 min)"],
        )

    def test_empty_result(self):
        output = subprocess.check_output(
            self.command + ["--minimum", "301", "--longest", "2", "--json"]
        )
        self.assertEqual(json.loads(output), [])

    def test_invalid_limits(self):
        for value in ("0", "-1"):
            with self.subTest(value=value):
                result = subprocess.run(
                    self.command + ["--longest", value], capture_output=True, text=True
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("--longest must be positive", result.stderr)

    def test_roster_conflict(self):
        result = subprocess.run(
            self.command + ["--longest", "2", "--roster"], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--longest cannot be combined with --roster", result.stderr)


class AmPmTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "schedule.csv"
        path.write_text(
            "person,day,start,end\n"
            "Alex,Mon,12:00,13:00\n"
            "Alex,Tue,00:00,09:05\n",
            encoding="utf-8",
        )
        self.command = [
            sys.executable, "gapscout.py", str(path),
            "--start", "00:00", "--end", "24:00", "--days", "Mon,Tue",
        ]

    def test_midnight_noon_and_next_midnight_cli(self):
        output = subprocess.check_output(self.command + ["--am-pm"], text=True)
        self.assertEqual(output.splitlines(), [
            "Mon  12 AM – 12 PM  (720 min)",
            "Mon  1 PM – 12 AM (next day)  (660 min)",
            "Tue  9:05 AM – 12 AM (next day)  (895 min)",
        ])

    def test_json_unchanged(self):
        original = subprocess.check_output(self.command + ["--json"])
        formatted = subprocess.check_output(self.command + ["--json", "--am-pm"])
        self.assertEqual(formatted, original)

    def test_render_does_not_modify_slots(self):
        slots = [dict(day="Mon", start="12:05", end="13:10", minutes=65)]
        self.assertEqual(app.render(slots, am_pm=True), "Mon  12:05 PM – 1:10 PM  (65 min)")
        self.assertEqual(app.render(slots), "Mon  12:05 – 13:10  (65 min)")

    def test_ranked_output(self):
        output = subprocess.check_output(
            self.command + ["--longest", "1", "--am-pm"], text=True
        )
        self.assertEqual(output.strip(), "Tue  9:05 AM – 12 AM (next day)  (895 min)")

    def test_empty_output(self):
        output = subprocess.check_output(
            self.command + ["--minimum", "1441", "--am-pm"], text=True
        )
        self.assertEqual(output.strip(),
                         "No shared windows. Largest available gap: 895 min. Try --minimum 895.")

    def test_roster_unchanged(self):
        original = subprocess.check_output(self.command + ["--roster"])
        formatted = subprocess.check_output(self.command + ["--roster", "--am-pm"])
        self.assertEqual(formatted, original)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "schedule.csv"
        path.write_text(
            "person,day,start,end\n"
            "Alex,Mon,09:00,11:00\n"
            "Alex,Mon,12:30,18:00\n"
            "Alex,Tue,10:00,14:00\n"
            "Alex,Wed,09:00,18:00\n",
            encoding="utf-8",
        )
        self.command = [sys.executable, "gapscout.py", str(path), "--summary"]
        self.expected = dict(Mon=90, Tue=300, Wed=0, Thu=540, Fri=540, Sat=540, Sun=540)

    def test_daily_totals_text(self):
        output = subprocess.check_output(self.command, text=True)
        self.assertEqual(output.splitlines(), [
            f"{day}: {total} min" for day, total in self.expected.items()
        ])

    def test_daily_totals_json(self):
        output = subprocess.check_output(self.command + ["--json"])
        report = json.loads(output)
        self.assertEqual(report, self.expected)
        self.assertEqual(list(report), app.DAYS)

    def test_minimum_excludes_short_windows(self):
        output = subprocess.check_output(self.command + ["--minimum", "91", "--json"])
        self.assertEqual(json.loads(output), dict(self.expected, Mon=0, Tue=240))

    def test_no_qualifying_windows(self):
        output = subprocess.check_output(self.command + ["--minimum", "541", "--json"])
        self.assertEqual(json.loads(output), dict.fromkeys(app.DAYS, 0))

    def test_selected_days_include_zero(self):
        output = subprocess.check_output(self.command + ["--days", "Wed,Mon", "--json"])
        self.assertEqual(list(json.loads(output).items()), [("Mon", 90), ("Wed", 0)])

    def test_summary_conflicts(self):
        for flags in (["--roster"], ["--longest", "1"]):
            with self.subTest(flags=flags):
                result = subprocess.run(self.command + flags, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--summary cannot be combined", result.stderr)


class EmptyResultTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "schedule.csv"
        self.command = [sys.executable, "gapscout.py", str(self.path)]

    def write_schedule(self, meetings):
        self.path.write_text(
            "person,day,start,end\n" + "".join(
                f"Alex,{day},{start},{end}\n" for day, start, end in meetings
            ),
            encoding="utf-8",
        )

    def test_fully_blocked_week(self):
        self.write_schedule((day, "09:00", "18:00") for day in app.DAYS)
        output = subprocess.check_output(self.command, text=True)
        self.assertEqual(output.strip(), "No shared windows. Largest available gap: 0 min.")

    def test_59_minute_opening_cli(self):
        self.write_schedule([("Mon", "09:00", "17:01")])
        output = subprocess.check_output(self.command + ["--days", "Mon"], text=True)
        self.assertEqual(output.strip(),
                         "No shared windows. Largest available gap: 59 min. Try --minimum 59.")

    def test_meetings_outside_chosen_bounds(self):
        self.write_schedule([("Mon", "07:00", "09:00"), ("Mon", "10:00", "11:00")])
        output = subprocess.check_output(
            self.command + ["--days", "Mon", "--end", "10:00", "--minimum", "61"],
            text=True,
        )
        self.assertEqual(output.strip(),
                         "No shared windows. Largest available gap: 60 min. Try --minimum 60.")

    def test_clipped_and_overlapping_meetings(self):
        self.write_schedule([
            ("Mon", "08:00", "09:10"),
            ("Mon", "09:05", "09:20"),
            ("Mon", "09:45", "11:00"),
        ])
        output = subprocess.check_output(
            self.command + ["--days", "Mon", "--end", "10:00"], text=True
        )
        self.assertEqual(output.strip(),
                         "No shared windows. Largest available gap: 25 min. Try --minimum 25.")

    def test_empty_json_and_summary_unchanged(self):
        self.write_schedule([("Mon", "09:00", "17:01")])
        raw = subprocess.check_output(self.command + ["--days", "Mon", "--json"])
        self.assertEqual(raw, b"[]" + os.linesep.encode())
        raw = subprocess.check_output(
            self.command + ["--days", "Mon", "--summary", "--json"]
        )
        self.assertEqual(json.loads(raw), {"Mon": 0})


class StdinTests(unittest.TestCase):
    def setUp(self):
        self.command = [sys.executable, "-X", "utf8", "gapscout.py", "-", "--json"]

    def test_example_pipe_matches_file_json(self):
        expected = subprocess.check_output(
            [sys.executable, "gapscout.py", "example.csv", "--json"]
        )
        output = subprocess.check_output(self.command, input=Path("example.csv").read_bytes())
        self.assertEqual(output, expected)

    def test_wrong_header(self):
        result = subprocess.run(self.command, input="wrong,day,start,end\n",
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("expected header", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_short_row(self):
        result = subprocess.run(self.command, input="person,day,start,end\nAlex,Mon,09:00\n",
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing or extra field", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_malformed_csv_and_no_rows(self):
        for data, error in (
            ('person,day,start,end\n"Alex,Mon,09:00,10:00\n', "unexpected end of data"),
            ("person,day,start,end\n", "no data rows"),
        ):
            with self.subTest(data=data):
                result = subprocess.run(self.command, input=data, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(error, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_bom_and_quoted_header_match_file(self):
        data = '\ufeff"person",day,start,end\r\n"Alex, Jr.",Mon,09:00,10:00\r\n'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            path.write_bytes(data.encode("utf-8"))
            expected = subprocess.check_output(
                [sys.executable, "gapscout.py", str(path), "--json"]
            )
        output = subprocess.check_output(self.command, input=data.encode("utf-8"))
        self.assertEqual(output, expected)

    def test_stdin_stays_open(self):
        for data in ("person,day,start,end\nAlex,Mon,09:00,10:00\n", "wrong\n"):
            with self.subTest(data=data):
                with io.StringIO(data) as stream, patch("sys.stdin", stream):
                    if data.startswith("person"):
                        self.assertEqual(app.load("-"), [
                            dict(person="Alex", day="Mon", start="09:00", end="10:00")
                        ])
                    else:
                        with self.assertRaises(ValueError):
                            app.load("-")
                    self.assertFalse(stream.closed)


class PairsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "schedule.csv"
        # Free Mon 10:00 to 12:00 and Thu 11:00 to 13:00, and booked on all other days.
        meetings = ["Mon,09:00,10:00", "Mon,12:00,18:00", "Thu,09:00,11:00", "Thu,13:00,18:00"]
        meetings += [f"{day},09:00,18:00" for day in ("Tue", "Wed", "Fri", "Sat", "Sun")]
        self.path.write_text(
            "person,day,start,end\n" + "".join(f"Alex,{m}\n" for m in meetings),
            encoding="utf-8")

    def run_app(self, *flags):
        return subprocess.run([sys.executable, "gapscout.py", str(self.path), "--pairs", *flags],
                              capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    def test_sixty_minutes_fit(self):
        result = self.run_app("--minimum", "60", "--json")
        self.assertEqual(json.loads(result.stdout), [
            dict(days=["Mon", "Thu"], start="11:00", end="12:00", minutes=60)
        ])
        self.assertEqual(self.run_app().stdout, "Mon + Thu  11:00 – 12:00  (60 min)\n")

    def test_sixty_one_minutes_do_not_fit(self):
        self.assertEqual(json.loads(self.run_app("--minimum", "61", "--json").stdout), [])
        self.assertEqual(
            self.run_app("--minimum", "61").stdout.strip(),
            "No shared windows. Largest available gap: 60 min. Try --minimum 60.")

    def slot(self, day, start, end):
        return dict(day=day, start=start, end=end)

    def test_each_pair_once(self):
        slots = [self.slot(day, "09:00", "18:00") for day in reversed(app.DAYS)]
        pairs = [tuple(pair["days"]) for pair in app.find_pairs(slots)]
        self.assertEqual(pairs, list(itertools.combinations(app.DAYS, 2)))

    def test_longest_shared_interval_then_earliest(self):
        slots = [self.slot("Mon", "09:00", "18:00"), self.slot("Tue", "09:00", "10:00"),
                 self.slot("Tue", "11:00", "13:00"), self.slot("Tue", "14:00", "16:00")]
        self.assertEqual(app.find_pairs(slots), [
            dict(days=["Mon", "Tue"], start="11:00", end="13:00", minutes=120)
        ])

    def test_touching_windows_and_same_day_do_not_pair(self):
        slots = [self.slot("Mon", "09:00", "10:00"), self.slot("Mon", "09:00", "11:00"),
                 self.slot("Tue", "11:00", "12:00")]
        self.assertEqual(app.find_pairs(slots), [])

    def test_day_filter_and_longest(self):
        self.assertEqual(json.loads(self.run_app("--days", "Mon", "--json").stdout), [])
        command = [sys.executable, "gapscout.py", "example.csv", "--pairs", "--json"]
        raw = subprocess.check_output(command + ["--days", "Mon,Tue,Thu", "--longest", "1"])
        self.assertEqual(json.loads(raw), [
            dict(days=["Tue", "Thu"], start="14:00", end="18:00", minutes=240)
        ])

    def test_conflicts(self):
        for flag in ("--roster", "--summary"):
            with self.subTest(flag=flag):
                result = self.run_app(flag)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--pairs cannot be combined", result.stderr)
class BufferTests(unittest.TestCase):
    def rows(self, *times):
        return [dict(person="Alex", day="Mon", start=a, end=b) for a, b in times]

    def monday(self, rows, **settings):
        return [s for s in app.analyze(rows, **settings) if s["day"] == "Mon"]

    def run_cli(self, rows, *flags):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            lines = [",".join(row.values()) for row in rows]
            path.write_text("\n".join(["person,day,start,end", *lines]), encoding="utf-8")
            return subprocess.run([sys.executable, "gapscout.py", str(path), *flags],
                                  capture_output=True, text=True)

    def test_sample_gap_shrinks(self):
        self.assertEqual(self.monday(app.load("example.csv"), buffer=10), [
            dict(day="Mon", start="11:10", end="12:20", minutes=70)
        ])

    def test_zero_is_unchanged(self):
        rows = app.load("example.csv")
        self.assertEqual(app.analyze(rows, buffer=0), app.analyze(rows))

    def test_meetings_outside_bounds(self):
        rows = self.rows(("08:00", "08:55"), ("18:05", "19:00"))
        self.assertEqual(self.monday(rows, buffer=10), [
            dict(day="Mon", start="09:05", end="17:55", minutes=530)
        ])
        self.assertEqual(self.monday(rows, buffer=5), [
            dict(day="Mon", start="09:00", end="18:00", minutes=540)
        ])

    def test_clips_to_full_day(self):
        rows = self.rows(("00:05", "01:00"), ("23:00", "23:55"))
        self.assertEqual(self.monday(rows, start="00:00", end="24:00", buffer=10), [
            dict(day="Mon", start="01:10", end="22:50", minutes=1300)
        ])

    def test_buffers_merge(self):
        rows = self.rows(("09:00", "10:00"), ("10:15", "18:00"))
        self.assertEqual(self.monday(rows, minimum=1)[0]["minutes"], 15)
        self.assertEqual(self.monday(rows, minimum=1, buffer=10), [])

    def test_cli_json(self):
        result = self.run_cli(self.rows(("08:00", "08:55")), "--buffer", "10", "--days", "Mon", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            dict(day="Mon", start="09:05", end="18:00", minutes=535)
        ])

    def test_cli_rejects_bad_values(self):
        for value in ("-1", "1.5", "ten"):
            with self.subTest(value=value):
                result = self.run_cli(self.rows(("09:00", "10:00")), "--buffer", value)
                self.assertEqual(result.returncode, 2)
                self.assertIn("buffer", result.stderr.splitlines()[-1])


class SuggestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "schedule.csv"
        # Monday is free from 09:00 to 11:00 and from 12:00 to 14:00.
        self.path.write_text(
            "person,day,start,end\nAlex,Mon,11:00,12:00\nSam,Mon,14:00,18:00\n"
            "Alex,Tue,09:00,18:00\n", encoding="utf-8")

    def run_app(self, *args):
        return subprocess.run([sys.executable, "gapscout.py", str(self.path), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def starts(self, *args):
        report = json.loads(self.run_app("--json", "--suggest", *args).stdout)
        return [(s["start"], s["distance"]) for s in report]

    def test_clamps_and_breaks_ties_early(self):
        self.assertEqual(self.starts("Mon", "11:00", "60"), [("10:00", 60), ("12:00", 60)])

    def test_nearest_first(self):
        self.assertEqual(self.starts("Mon", "12:30", "60"), [("12:30", 0), ("10:00", 150)])

    def test_length_replaces_minimum(self):
        self.assertEqual(self.starts("Mon", "11:00", "120"), [("12:00", 60), ("09:00", 120)])
        self.assertEqual(self.starts("Mon", "11:00", "121"), [])
        self.assertEqual(self.starts("Mon", "10:45", "15"), [("10:45", 0), ("12:00", 75)])

    def test_no_fit(self):
        self.assertEqual(self.starts("Tue", "11:00", "30"), [])
        self.assertIn("No start fits that day.",
                      self.run_app("--suggest", "Tue", "11:00", "30").stdout)

    def test_invalid_requests(self):
        for request in (("Foo", "11:00", "60"), ("Mon", "25:00", "60"),
                        ("Mon", "11:00", "0"), ("Mon", "11:00", "soon")):
            with self.subTest(request=request):
                result = self.run_app("--suggest", *request)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.run_app("--days", "Mon", "--suggest", "Mon", "11:00", "60").returncode, 2)


class HoursTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hours = Path(directory.name) / "hours.json"
        self.schedule = Path(directory.name) / "schedule.csv"
        self.schedule.write_text(
            "person,day,start,end\nAlex,Sat,09:00,11:00\nAlex,Sun,10:00,11:00\n",
            encoding="utf-8")

    def run_app(self, hours, *args):
        self.hours.write_text(hours, encoding="utf-8")
        return subprocess.run(
            [sys.executable, "gapscout.py", str(self.schedule), "--hours", str(self.hours), *args],
            capture_output=True, text=True, encoding="utf-8")

    def test_short_saturday_and_closed_sunday(self):
        slots = json.loads(self.run_app('{"Sat": ["10:00", "13:00"], "Sun": null}', "--json").stdout)
        by_day = {s["day"]: (s["start"], s["end"]) for s in slots}
        self.assertEqual(by_day["Sat"], ("11:00", "13:00"))
        self.assertNotIn("Sun", by_day)
        self.assertEqual(by_day["Mon"], ("09:00", "18:00"))

    def test_other_days_use_global_bounds(self):
        result = self.run_app('{"Sun": null}', "--json", "--start", "08:00", "--end", "12:00")
        self.assertEqual(json.loads(result.stdout)[0],
                         dict(day="Mon", start="08:00", end="12:00", minutes=240))

    def test_hours_can_be_longer_than_global_bounds(self):
        slots = json.loads(self.run_app('{"Mon": ["00:00", "24:00"]}', "--json").stdout)
        self.assertEqual((slots[0]["start"], slots[0]["end"]), ("00:00", "24:00"))

    def test_invalid_hours(self):
        for text in ('{"Foo": null}', '{"Sat": ["13:00", "10:00"]}', '{"Sat": ["10:00"]}',
                     '{"Sat": [10, 13]}', '{"Sat": "10:00"}', '{"Sat": ["9:00", "10:00"]}',
                     "[]", "{"):
            with self.subTest(text=text):
                result = self.run_app(text)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)


class CsvTests(unittest.TestCase):
    HEADER = ["day", "start", "end", "minutes"]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "schedule.csv"
        self.path.write_text("person,day,start,end\nAlex,Mon,10:00,17:00\n", encoding="utf-8")

    def run_cli(self, *flags):
        return subprocess.run([sys.executable, "gapscout.py", str(self.path), *flags],
                              capture_output=True, text=True)

    def read(self, *flags):
        result = self.run_cli("--csv", *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        return list(csv.reader(io.StringIO(result.stdout), strict=True))

    def test_round_trip(self):
        rows = self.read()
        slots = app.analyze(app.load(self.path))
        self.assertEqual(rows[0], self.HEADER)
        self.assertEqual([dict(day=d, start=a, end=b, minutes=int(m)) for d, a, b, m in rows[1:]], slots)

    def test_days_filter(self):
        self.assertEqual(self.read("--days", "Mon"), [
            self.HEADER, ["Mon", "09:00", "10:00", "60"], ["Mon", "17:00", "18:00", "60"]
        ])

    def test_empty_result_keeps_header(self):
        result = self.run_cli("--csv", "--minimum", "600")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "day,start,end,minutes\n")

    def test_rejects_json(self):
        for flags in (("--csv", "--json"), ("--json", "--csv")):
            with self.subTest(flags=flags):
                result = self.run_cli(*flags)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("not allowed with argument", result.stderr)


class PipedInputTests(unittest.TestCase):
    command = [sys.executable, "gapscout.py"]

    def test_stdin_matches_file_input(self):
        data = b"\xef\xbb\xbf" + Path("example.csv").read_bytes()
        expected = subprocess.check_output(self.command + ["example.csv", "--json"])
        actual = subprocess.check_output(self.command + ["-", "--json"], input=data)
        self.assertEqual(actual, expected)

    def test_invalid_stdin_exits_two(self):
        for data in (b"wrong,header\n", b"\xff"):
            with self.subTest(data=data):
                result = subprocess.run(self.command + ["-"], input=data, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"expected header" if data.startswith(b"wrong") else b"decode", result.stderr)


class WalkingBufferTests(unittest.TestCase):
    def rows(self, *times):
        return [dict(person="Alex", day="Mon", start=a, end=b) for a, b in times]

    def monday(self, *times, **kwargs):
        return [(s["start"], s["end"], s["minutes"])
                for s in app.analyze(self.rows(*times), **kwargs) if s["day"] == "Mon"]

    def run_cli(self, *args, times=(("10:00", "11:00"),)):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            lines = ["person,day,start,end"] + [f"Alex,Mon,{a},{b}" for a, b in times]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return subprocess.run([sys.executable, "gapscout.py", str(path), *args],
                                  capture_output=True, text=True)

    def test_sample_gap(self):
        result = app.analyze(app.load("example.csv"), buffer=10)
        self.assertEqual(result[0], dict(day="Mon", start="11:10", end="12:20", minutes=70))

    def test_zero_is_unchanged(self):
        rows = app.load("example.csv")
        self.assertEqual(app.analyze(rows, buffer=0), app.analyze(rows))

    def test_meetings_outside_hours(self):
        times = ("08:00", "08:55"), ("18:05", "19:00")
        self.assertEqual(self.monday(*times), [("09:00", "18:00", 540)])
        self.assertEqual(self.monday(*times, buffer=10), [("09:05", "17:55", 530)])
        self.assertEqual(self.monday(*times, buffer=5), [("09:00", "18:00", 540)])

    def test_expanded_intervals_merge(self):
        times = ("09:00", "10:00"), ("10:15", "11:00")
        self.assertEqual(self.monday(*times, minimum=1, buffer=10), [("11:10", "18:00", 410)])

    def test_clip_to_whole_day(self):
        times = ("00:05", "01:00"), ("23:00", "23:55")
        self.assertEqual(self.monday(*times, start="00:00", end="24:00", minimum=1, buffer=10),
                         [("01:10", "22:50", 1300)])

    def test_cli(self):
        result = self.run_cli("--buffer", "10", "--days", "Mon", "--json",
                              times=(("08:00", "08:55"), ("12:00", "18:00")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            dict(day="Mon", start="09:05", end="11:50", minutes=165)
        ])

    def test_cli_rejects_bad_values(self):
        for value in ("-1", "1.5", "ten"):
            with self.subTest(value=value):
                result = self.run_cli("--buffer", value)
                self.assertEqual(result.returncode, 2)
                self.assertIn("buffer", result.stderr)


class GridTests(unittest.TestCase):
    def monday(self, *times, **kwargs):
        rows = [dict(person="Alex", day="Mon", start=a, end=b) for a, b in times]
        return [(s["start"], s["end"], s["minutes"])
                for s in app.analyze(rows, **kwargs) if s["day"] == "Mon"]

    def run_cli(self, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            path.write_text("person,day,start,end\nAlex,Mon,09:00,10:07\nAlex,Mon,11:15,18:00\n",
                            encoding="utf-8")
            return subprocess.run([sys.executable, "gapscout.py", str(path), "--days", "Mon", *args],
                                  capture_output=True, text=True)

    def test_start_rounds_up_cli(self):
        result = self.run_cli("--grid", "15", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            dict(day="Mon", start="10:15", end="11:15", minutes=60)
        ])

    def test_one_minute_too_little_after_rounding(self):
        times = ("09:00", "10:07"), ("11:14", "18:00")
        self.assertEqual(self.monday(*times), [("10:07", "11:14", 67)])
        self.assertEqual(self.monday(*times, grid=15), [])
        self.assertEqual(self.monday(*times, grid=15, minimum=59), [("10:15", "11:14", 59)])

    def test_exact_multiple_and_end_stay_fixed(self):
        times = ("09:00", "10:15"), ("12:08", "18:00")
        self.assertEqual(self.monday(*times, grid=15), [("10:15", "12:08", 113)])

    def test_anchored_to_midnight(self):
        self.assertEqual(self.monday(("17:00", "18:00"), start="09:10", grid=60),
                         [("10:00", "17:00", 420)])

    def test_no_grid_point_inside_gap(self):
        times = ("09:00", "10:01"), ("10:14", "18:00")
        self.assertEqual(self.monday(*times, grid=15, minimum=1), [])

    def test_default_is_unchanged(self):
        rows = app.load("example.csv")
        self.assertEqual(app.analyze(rows, grid=1), app.analyze(rows))

    def test_empty_result_suggests_aligned_gap_cli(self):
        result = self.run_cli("--grid", "15", "--minimum", "61")
        self.assertEqual(result.stdout.strip(),
                         "No shared windows. Largest available gap: 60 min. Try --minimum 60.")

    def test_invalid_grid_cli(self):
        for value in ("0", "-15", "1.5"):
            with self.subTest(value=value):
                result = self.run_cli("--grid", value)
                self.assertEqual(result.returncode, 2)
                self.assertIn("grid", result.stderr.splitlines()[-1])


class MultipleFilesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def write(self, name, *meetings):
        path = self.directory / name
        path.write_text("\n".join(("person,day,start,end",) + meetings) + "\n",
                        encoding="utf-8")
        return str(path)

    def split_example(self):
        lines = Path("example.csv").read_text(encoding="utf-8").splitlines()[1:]
        return [self.write(f"{name}.csv", *(x for x in lines if x.startswith(name)))
                for name in ("Alex", "Sam")]

    def run_app(self, *args, **options):
        return subprocess.run([sys.executable, "gapscout.py", *args],
                              capture_output=True, text=True, **options)

    def test_split_by_person_matches_example(self):
        paths = self.split_example()
        for flags in ([], ["--json"], ["--roster"], ["--summary"]):
            with self.subTest(flags=flags):
                expected = self.run_app("example.csv", *flags)
                for order in (paths, paths[::-1]):
                    result = self.run_app(*order, *flags)
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, expected.stdout)

    def test_errors_name_the_bad_file(self):
        good = self.write("good.csv", "Alex,Mon,09:00,10:00")
        cases = {
            "header.csv": ("name,day\nSam,Mon\n", "expected header"),
            "short.csv": ("person,day,start,end\nSam,Mon,09:00\n", "missing or extra field"),
            "empty.csv": ("person,day,start,end\n", "no data rows"),
            "order.csv": ("person,day,start,end\nSam,Mon,10:00,09:00\n", "invalid meeting"),
            "clock.csv": ("person,day,start,end\nSam,Mon,9:00,10:00\n", "invalid time"),
            "quote.csv": ('person,day,start,end\n"Sam,Mon,09:00,10:00\n', "unexpected end"),
        }
        for name, (text, message) in cases.items():
            with self.subTest(name=name):
                (self.directory / name).write_text(text, encoding="utf-8")
                result = self.run_app(good, str(self.directory / name))
                self.assertEqual(result.returncode, 2)
                self.assertIn(name, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertNotIn("good.csv", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_missing_file_is_named(self):
        result = self.run_app("example.csv", str(self.directory / "missing.csv"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing.csv", result.stderr)

    def test_standard_input_with_a_file(self):
        alex, sam = self.split_example()
        result = self.run_app(alex, "-", "--json", input=Path(sam).read_text(encoding="utf-8"))
        self.assertEqual(json.loads(result.stdout), app.analyze(app.load("example.csv")))

    def test_standard_input_twice(self):
        result = self.run_app("-", "-", input="")
        self.assertEqual(result.returncode, 2)
        self.assertIn("only be read once", result.stderr)


class SessionTests(unittest.TestCase):
    def monday(self, start, end, **kwargs):
        rows = [dict(person="Alex", day="Mon", start="09:00", end=start),
                dict(person="Alex", day="Mon", start=end, end="18:00")]
        return [(s["start"], s["end"], s["minutes"])
                for s in app.analyze(rows, **kwargs) if s["day"] == "Mon"]

    def run_cli(self, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.csv"
            path.write_text("person,day,start,end\nAlex,Mon,09:00,10:00\nAlex,Mon,12:10,18:00\n",
                            encoding="utf-8")
            return subprocess.run([sys.executable, "gapscout.py", str(path), "--days", "Mon", *args],
                                  capture_output=True, text=True)

    def test_130_minutes_gives_two_sessions_cli(self):
        result = self.run_cli("--session", "60", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            dict(day="Mon", start="10:00", end="11:00", minutes=60),
            dict(day="Mon", start="11:00", end="12:00", minutes=60),
        ])

    def test_30_minute_exact_fit(self):
        self.assertEqual(self.monday("10:00", "10:30", session=30), [("10:00", "10:30", 30)])
        self.assertEqual(self.monday("10:00", "10:29", session=30), [])

    def test_session_replaces_minimum(self):
        self.assertEqual(self.monday("10:00", "10:50", session=20, minimum=120),
                         [("10:00", "10:20", 20), ("10:20", "10:40", 20)])

    def test_no_overlaps_or_lost_sessions(self):
        rows = app.load("example.csv")
        for length in (1, 25, 45, 60, 541):
            with self.subTest(length=length):
                sessions = app.analyze(rows, session=length)
                self.assertTrue(all(s["minutes"] == length for s in sessions))
                for one, two in zip(sessions, sessions[1:]):
                    if one["day"] == two["day"]:
                        self.assertLessEqual(app.minutes(one["end"]), app.minutes(two["start"]))
                windows = app.analyze(rows, minimum=1)
                self.assertEqual(len(sessions), sum(w["minutes"] // length for w in windows))

    def test_empty_result_suggests_session_cli(self):
        result = self.run_cli("--session", "131")
        self.assertEqual(result.stdout.strip(),
                         "No shared windows. Largest available gap: 130 min. Try --session 130.")

    def test_invalid_session_cli(self):
        for value in ("0", "-30", "1.5"):
            with self.subTest(value=value):
                result = self.run_cli("--session", value)
                self.assertEqual(result.returncode, 2)
                self.assertIn("session", result.stderr.splitlines()[-1])


class QuorumTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(person="Alex", day="Mon", start="09:00", end="11:00"),
            dict(person="Sam", day="Mon", start="11:00", end="13:00"),
            dict(person="Lee", day="Mon", start="13:00", end="15:00"),
        ]

    def monday(self, quorum, rows=None, **options):
        slots = app.find_quorum(rows or self.rows, quorum, **options)
        return [(s["start"], s["end"], s["people"]) for s in slots if s["day"] == "Mon"]

    def test_splits_when_group_changes_but_count_does_not(self):
        self.assertEqual(self.monday(2), [
            ("09:00", "11:00", ["Lee", "Sam"]),
            ("11:00", "13:00", ["Alex", "Lee"]),
            ("13:00", "15:00", ["Alex", "Sam"]),
            ("15:00", "18:00", ["Alex", "Lee", "Sam"]),
        ])

    def test_full_quorum_matches_shared_windows(self):
        for rows in (self.rows, app.load("example.csv")):
            people = sorted({row["person"] for row in rows})
            slots = app.find_quorum(rows, len(people))
            self.assertTrue(all(slot.pop("people") == people for slot in slots))
            self.assertEqual(slots, app.analyze(rows))

    def test_back_to_back_and_overlapping_meetings_do_not_split(self):
        rows = self.rows + [
            dict(person="Alex", day="Mon", start="10:00", end="10:30"),
            dict(person="Alex", day="Tue", start="09:00", end="10:00"),
            dict(person="Alex", day="Tue", start="10:00", end="11:00"),
        ]
        self.assertEqual(self.monday(2, rows)[0], ("09:00", "11:00", ["Lee", "Sam"]))
        tuesday = [s for s in app.find_quorum(rows, 2) if s["day"] == "Tue"]
        self.assertEqual([(s["start"], s["end"]) for s in tuesday],
                         [("09:00", "11:00"), ("11:00", "18:00")])

    def test_minimum_applies_to_each_window(self):
        self.assertEqual(self.monday(2, minimum=121),
                         [("15:00", "18:00", ["Alex", "Lee", "Sam"])])

    def test_person_busy_outside_hours_still_counts(self):
        rows = self.rows + [dict(person="Kim", day="Mon", start="07:00", end="08:00")]
        self.assertEqual(self.monday(4, rows),
                         [("15:00", "18:00", ["Alex", "Kim", "Lee", "Sam"])])

    def test_invalid_quorum(self):
        for quorum in (0, -1, 4):
            with self.subTest(quorum=quorum), self.assertRaises(ValueError):
                app.find_quorum(self.rows, quorum)

    def run_app(self, *flags):
        return subprocess.run([sys.executable, "gapscout.py", "example.csv", *flags],
                              capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    def test_cli(self):
        result = self.run_app("--quorum", "1", "--days", "Wed")
        self.assertEqual(result.stdout, "Wed  09:00 – 18:00  (540 min)  Sam\n")
        result = self.run_app("--quorum", "1", "--json")
        self.assertEqual(json.loads(result.stdout),
                         app.find_quorum(app.load("example.csv"), 1))

    def test_empty_result_reports_largest_quorum_gap(self):
        result = self.run_app("--quorum", "1", "--days", "Wed", "--minimum", "541")
        self.assertIn("Largest available gap: 540 min", result.stdout)

    def test_conflicts(self):
        for flag in ("--roster", "--summary"):
            with self.subTest(flag=flag):
                result = self.run_app("--quorum", "1", flag)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--quorum cannot be combined", result.stderr)


class IcsTests(unittest.TestCase):
    def events(self, text):
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(text.endswith("END:VEVENT\r\nEND:VCALENDAR\r\n"))
        self.assertEqual(text.count("\n"), text.count("\r\n"))
        lines = text.split("\r\n")
        starts = [x.removeprefix("DTSTART:") for x in lines if x.startswith("DTSTART:")]
        ends = [x.removeprefix("DTEND:") for x in lines if x.startswith("DTEND:")]
        return list(zip(starts, ends))

    def render(self, monday, *slots):
        slots = [dict(day=day, start=start, end=end) for day, start, end in slots]
        return app.render_ics(slots, date.fromisoformat(monday), "20260101T000000Z")

    def run_app(self, *flags):
        return subprocess.run([sys.executable, "gapscout.py", "example.csv", *flags],
                              capture_output=True)

    def test_sunday_and_midnight(self):
        text = self.render("2026-01-05", ("Mon", "09:00", "10:30"), ("Sun", "20:00", "24:00"))
        self.assertEqual(self.events(text), [
            ("20260105T090000", "20260105T103000"),
            ("20260111T200000", "20260112T000000"),
        ])

    def test_month_and_year_rollover(self):
        text = self.render("2026-12-28", ("Thu", "22:00", "24:00"), ("Fri", "00:00", "01:00"))
        self.assertEqual(self.events(text), [
            ("20261231T220000", "20270101T000000"),
            ("20270101T000000", "20270101T010000"),
        ])

    def test_leap_day(self):
        text = self.render("2028-02-28", ("Tue", "09:00", "24:00"))
        self.assertEqual(self.events(text), [("20280229T090000", "20280301T000000")])

    def test_events_are_unique(self):
        text = self.render("2026-01-05", ("Mon", "09:00", "10:00"), ("Mon", "11:00", "12:00"))
        uids = [x for x in text.split("\r\n") if x.startswith("UID:")]
        self.assertEqual(len(set(uids)), 2)

    def test_cli_exports_selected_windows(self):
        result = self.run_app("--ics", "2026-12-28", "--days", "Mon,Fri", "--longest", "1")
        self.assertEqual(self.events(result.stdout.decode("utf-8")),
                         [("20270101T090000", "20270101T180000")])

    def test_bad_input(self):
        for flags, message in (
            (["--ics", "2026-12-29"], b"is not a Monday"),
            (["--ics", "28 Dec"], b"invalid date"),
            (["--ics", "2026-12-28", "--days", "Wed"], b"no shared windows"),
            (["--ics", "2026-12-28", "--summary"], b"cannot be combined"),
            (["--ics", "2026-12-28", "--json"], b"not allowed with"),
            (["--ics", "2026-12-28", "--roster"], b"not allowed with"),
        ):
            with self.subTest(flags=flags):
                result = self.run_app(*flags)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, b"")


class SelectionAndAuditTests(unittest.TestCase):
    def cli(self, *args, data=None):
        return subprocess.run(
            [sys.executable, "gapscout.py", "-" if data else "example.csv", *args],
            text=True, input=data, capture_output=True)

    def test_sam_only(self):
        result = self.cli("--person", "Sam", "--days", "Mon", "--json")
        self.assertEqual(json.loads(result.stdout)[0], dict(
            day="Mon", start="09:00", end="10:00", minutes=60))

    def test_repeated_selection(self):
        result = self.cli("--person", "Alex", "--person", "Sam", "--person", "Sam")
        self.assertEqual(result.stdout, self.cli().stdout)

    def test_unknown_person(self):
        result = self.cli("--person", "Sam", "--person", "Pat")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Pat", result.stderr)

    def test_different_people(self):
        self.assertEqual(self.cli("--audit").stdout.strip(), "No double bookings.")

    def test_nested_and_touching(self):
        data = ("person,day,start,end\nAlex,Mon,08:00,12:00\n"
                "Alex,Mon,09:00,10:00\nAlex,Mon,10:00,11:00\n")
        result = self.cli("--audit", "--json", data=data)
        self.assertEqual(json.loads(result.stdout), [
            dict(person="Alex", day="Mon", start="09:00", end="10:00"),
            dict(person="Alex", day="Mon", start="10:00", end="11:00")])

    def test_audit_week_rollover(self):
        data = ("person,day,start,end\nSam,Sun,23:00,01:00\n"
                "Sam,Mon,00:30,02:00\nAlex,Mon,00:30,02:00\n")
        result = self.cli("--audit", "--overnight", "--days", "Mon", data=data)
        self.assertEqual(result.stdout.strip(), "Sam Mon 00:30 – 01:00")
        result = self.cli("--audit", "--overnight", "--person", "Alex", data=data)
        self.assertEqual(result.stdout.strip(), "No double bookings.")
