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
