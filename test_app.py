import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
import packtally as app


class Tests(unittest.TestCase):
    def setUp(self):
        self.rows = app.load("example.csv")
        self.result = app.analyze(self.rows)

    def test_json(self):
        raw = subprocess.check_output([sys.executable, "packtally.py", "example.csv", "--json"])
        self.assertEqual(json.loads(raw), self.result)

    def test_wrong_header(self):
        with self.assertRaises(ValueError):
            app.load("README.md")

    def test_pack(self):
        self.assertEqual(self.result["pack_g"], 3802)

    def test_quantity(self):
        self.assertEqual(self.result["packed_categories_g"]["Shelter"], 1052)

    def test_worn(self):
        self.assertEqual(self.result["total_g"], 4422)

    def test_over(self):
        self.assertEqual(app.analyze(self.rows, 3500)["remaining_g"], -302)

    def test_bad_count(self):
        with self.assertRaises(ValueError):
            app.analyze([dict(self.rows[0], quantity="0")])

    def test_counts_cli(self):
        output = subprocess.check_output(
            [sys.executable, "packtally.py", "example.csv", "--counts"], text=True)
        self.assertEqual(output.splitlines()[-1],
                         "Units at departure: 10 packed (8 base + 2 consumable), 1 worn")

    def test_worn_only_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n"
                            "Gloves,Clothing,40,2,worn\n", encoding="utf-8")
            output = subprocess.check_output(
                [sys.executable, "packtally.py", str(path), "--counts"], text=True)
        self.assertIn("0 packed (0 base + 0 consumable), 2 worn", output)

    def test_counts_preserve_json(self):
        command = [sys.executable, "packtally.py", "example.csv", "--json"]
        self.assertEqual(subprocess.check_output(command + ["--counts"]),
                         subprocess.check_output(command))

    def run_shares(self, rows):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n" + rows, encoding="utf-8")
            return subprocess.check_output(
                [sys.executable, "packtally.py", str(path), "--shares"], text=True)

    def test_category_shares_cli(self):
        output = self.run_shares("Tent,Shelter,100,1,base\n"
                                 "Water,Hydration,150,2,consumable\n"
                                 "Boots,Footwear,500,1,worn\n")
        shares = [line.split() for line in output.splitlines() if "%" in line]
        self.assertEqual(shares, [["Hydration", "300", "g", "(75.0%)"],
                                  ["Shelter", "100", "g", "(25.0%)"]])

    def test_zero_pack_has_no_shares(self):
        for row in ("Boots,Footwear,500,1,worn\n", "Map,Navigation,0,1,base\n"):
            with self.subTest(row=row):
                self.assertNotIn("%", self.run_shares(row))

    def test_shares_preserve_json(self):
        command = [sys.executable, "packtally.py", "example.csv", "--json"]
        self.assertEqual(subprocess.check_output(command + ["--shares"]),
                         subprocess.check_output(command))

    def run_items(self, names, *flags):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "items.csv"
            rows = "".join(f"{name},Gear,10,2,base\n" for name in names)
            path.write_text("item,category,grams,quantity,kind\n" + rows, encoding="utf-8")
            return subprocess.run([sys.executable, "packtally.py", str(path), *flags],
                                  check=True, capture_output=True, text=True)

    def test_duplicate_warning_preserves_json(self):
        names = ["Tent", " tent ", "TENT"]
        plain = self.run_items(names, "--json")
        warned = self.run_items(names, "--json", "--warn-duplicates")
        self.assertEqual(plain.stderr, "")
        self.assertEqual(warned.stderr.splitlines(), ["warning: duplicate item 'tent'"])
        self.assertEqual(warned.stdout, plain.stdout)
        self.assertEqual(json.loads(warned.stdout)["pack_g"], 60)

    def test_unique_item_with_multiple_units(self):
        result = self.run_items(["Stakes"], "--warn-duplicates")
        self.assertEqual(result.stderr, "")

    def test_duplicate_warning_per_casefolded_name(self):
        result = self.run_items(["Tent", "tent", "Straße", "STRASSE"], "--warn-duplicates")
        self.assertEqual(result.stderr.splitlines(), ["warning: duplicate item 'tent'",
                                                      "warning: duplicate item 'strasse'"])

    def test_budget_text(self):
        for limit, expected in [(3500, "302 g over budget"), (3802, "on budget"),
                                (4000, "198 g under budget"), (0, "3802 g over budget")]:
            with self.subTest(limit=limit):
                output = app.render(app.analyze(self.rows, limit))
                self.assertIn(expected, output.splitlines())
                self.assertNotIn("remaining_g", output)

    def test_no_limit_omits_budget(self):
        output = app.render(self.result)
        self.assertNotIn("budget", output)
        self.assertNotIn("remaining_g", output)

    def test_budget_cli_preserves_signed_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n"
                            "Bag,Storage,1901,2,base\n", encoding="utf-8")
            command = [sys.executable, "packtally.py", str(path), "--limit", "3500"]
            output = subprocess.check_output(command, text=True)
            self.assertIn("302 g over budget", output)
            self.assertNotIn("-302", output)
            raw = subprocess.check_output(command + ["--json"])
            self.assertEqual(json.loads(raw)["remaining_g"], -302)

    def test_imperial_rounding(self):
        for grams, expected in [(0, "0 lb 0 oz"), (439, "0 lb 15 oz"),
                                (453, "1 lb 0 oz"), (4536, "10 lb 0 oz"),
                                (-500, "-1 lb 2 oz"), (-1, "0 lb 0 oz")]:
            with self.subTest(grams=grams):
                self.assertEqual(app.format_weight(grams, imperial=True), expected)

    def test_imperial_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n"
                            "Bag,Storage,2268,2,base\n", encoding="utf-8")
            command = [sys.executable, "packtally.py", str(path), "--limit", "4036"]
            output = subprocess.check_output(command + ["--imperial", "--shares"], text=True)
            self.assertRegex(output, r"pack\s+10 lb 0 oz")
            self.assertRegex(output, r"Storage\s+10 lb 0 oz \(100.0%\)")
            self.assertIn("1 lb 2 oz over budget", output.splitlines())

    def test_imperial_preserves_json(self):
        command = [sys.executable, "packtally.py", "example.csv", "--limit", "3500", "--json"]
        self.assertEqual(subprocess.check_output(command + ["--imperial"]),
                         subprocess.check_output(command))

    def test_top_cli(self):
        command = [sys.executable, "packtally.py", "example.csv", "--json", "--top"]
        for n, expected in [(0, {}), (1, {"Water": 2000})]:
            with self.subTest(top=n):
                report = json.loads(subprocess.check_output(command + [str(n)]))
                self.assertEqual(report, dict(self.result, top_packed_g=expected))

    def test_negative_top(self):
        result = subprocess.run(
            [sys.executable, "packtally.py", "example.csv", "--top", "-1"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--top must be nonnegative", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_top_aggregates_before_breaking_ties(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n"
                            "Tent,Shelter,50,1,base\n"
                            "Bag,Storage,150,1,base\n"
                            "Tent,Shelter,50,2,base\n"
                            "Boots,Footwear,500,1,worn\n", encoding="utf-8")
            rows = app.load(path)
        self.assertEqual(app.analyze(rows, top=1)["top_packed_g"], {"Tent": 150})
        ranked = app.analyze(rows, top=20)["top_packed_g"]
        self.assertEqual(list(ranked.items()), [("Tent", 150), ("Bag", 150)])

    def test_checklist_cli(self):
        output = subprocess.check_output(
            [sys.executable, "packtally.py", "example.csv", "--checklist"], text=True)
        self.assertEqual(output.splitlines(), [
            "## Shelter", "- [ ] Tent × 1", "- [ ] Stakes × 6", "",
            "## Storage", "- [ ] Pack × 1", "",
            "## Hydration", "- [ ] Water × 2", "",
            "## Footwear", "- [ ] Shoes × 1 (worn)"])

    def test_checklist_escapes_names_and_preserves_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gear.csv"
            path.write_text("item,category,grams,quantity,kind\n"
                            "Hat [warm],Clothing & gear,50,1,worn\n"
                            "Bottle,Food,100,2,consumable\n"
                            "Hat [warm],Clothing & gear,50,2,base\n", encoding="utf-8")
            output = subprocess.check_output(
                [sys.executable, "packtally.py", str(path), "--checklist"], text=True)
        self.assertEqual(output.splitlines(), [
            r"## Clothing \& gear", r"- [ ] Hat \[warm\] × 1 (worn)",
            r"- [ ] Hat \[warm\] × 2", "", "## Food", "- [ ] Bottle × 2"])

    def test_checklist_conflicts_with_json(self):
        result = subprocess.run(
            [sys.executable, "packtally.py", "example.csv", "--checklist", "--json"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("not allowed with argument", result.stderr)
