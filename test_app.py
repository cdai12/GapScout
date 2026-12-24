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
        self.assertEqual(raw, b"[]\n")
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
