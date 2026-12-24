import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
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
