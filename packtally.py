"""Audit a hiking loadout in whole grams."""
from collections import Counter

FIELDS = "item category grams quantity kind"


def analyze(rows, limit=None, top=3):
    if top < 0:
        raise ValueError("--top must be nonnegative")
    if limit is not None and limit < 0:
        raise ValueError("negative pack limit")
    weights = dict(base=0, consumable=0, worn=0)
    categories = Counter()
    packed = Counter()
    for row in rows:
        mass, count = int(row["grams"]), int(row["quantity"])
        kind = row["kind"]
        if mass < 0 or count < 1 or kind not in weights:
            raise ValueError(f"invalid gear entry {row}")
        total = mass * count
        weights[kind] += total
        if kind != "worn":
            categories[row["category"]] += total
            packed[row["item"]] += total
    pack = weights["base"] + weights["consumable"]
    return dict(base_g=weights["base"], consumable_g=weights["consumable"],
                worn_g=weights["worn"], pack_g=pack, total_g=sum(weights.values()),
                remaining_g=None if limit is None else limit - pack,
                packed_categories_g=dict(categories.most_common()),
                top_packed_g=dict(packed.most_common(top)))


def options(parser):
    parser.add_argument("--top", type=int, default=3, metavar="N",
                        help="rank the N heaviest packed items (default: 3, zero for none)")
    parser.add_argument("--limit", type=int, help="pack budget in grams")


def count_units(rows):
    counts = Counter()
    for row in rows:
        counts[row["kind"]] += int(row["quantity"])
    return counts


def format_weight(grams, imperial=False):
    if not imperial:
        return f"{grams} g"
    total_oz = round(grams * 16 / 453.59237)
    pounds, ounces = divmod(abs(total_oz), 16)
    sign = "-" if total_oz < 0 else ""
    return f"{sign}{pounds} lb {ounces} oz"


def render(report, counts=None, *, shares=False, imperial=False):
    width = 11 if imperial else 9
    lines = []
    for key, value in report.items():
        label = key.removesuffix("_g") if imperial else key
        if isinstance(value, dict):
            lines.append(label)
            for name, grams in value.items():
                line = f"  {name:<24} {format_weight(grams, imperial):>{width}}"
                if shares and key == "packed_categories_g" and report["pack_g"]:
                    line += f" ({grams / report['pack_g']:.1%})"
                lines.append(line)
        elif key == "remaining_g":
            if value is None:
                continue
            if value == 0:
                lines.append("on budget")
            else:
                direction = "over" if value < 0 else "under"
                lines.append(f"{format_weight(abs(value), imperial)} {direction} budget")
        elif value is not None:
            lines.append(f"{label:<26} {format_weight(value, imperial):>{width}}")
    if counts is not None:
        base, consumable = counts["base"], counts["consumable"]
        lines.append(f"Units at departure: {base + consumable} packed "
                     f"({base} base + {consumable} consumable), {counts['worn']} worn")
    return "\n".join(lines)


def escape_markdown(text):
    # Keep each label on one line and escape characters with Markdown meaning.
    text = " ".join(text.splitlines())
    special = r"\`*_{}[]<>()#+-.!|~&"
    return "".join("\\" + char if char in special else char for char in text)


def render_checklist(rows):
    categories = {}
    for row in rows:
        categories.setdefault(row["category"], []).append(row)

    sections = []
    for category, items in categories.items():
        lines = [f"## {escape_markdown(category)}"]
        for item in items:
            worn = " (worn)" if item["kind"] == "worn" else ""
            lines.append(f"- [ ] {escape_markdown(item['item'])} × {int(item['quantity'])}{worn}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def load(path):
    import csv

    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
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


def main():
    import argparse
    import csv
    import json
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--json", action="store_true")
    outputs.add_argument("--checklist", action="store_true",
                         help="print a Markdown packing checklist")
    parser.add_argument("--counts", action="store_true",
                        help="show unit counts at departure in text output")
    parser.add_argument("--shares", action="store_true",
                        help="show each packed category's percentage of pack weight in text output")
    parser.add_argument("--warn-duplicates", action="store_true",
                        help="warn on stderr about repeated item names, ignoring case and edge spaces")
    parser.add_argument("--imperial", action="store_true",
                        help="display text weights in pounds and whole ounces")
    options(parser)
    args = vars(parser.parse_args())
    path = args.pop("file")
    as_json = args.pop("json")
    checklist = args.pop("checklist")
    show_counts = args.pop("counts")
    imperial = args.pop("imperial")
    shares = args.pop("shares")
    warn_duplicates = args.pop("warn_duplicates")
    try:
        rows = load(path)
        report = analyze(rows, **args)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    if warn_duplicates:
        names = Counter(row["item"].strip().casefold() for row in rows)
        for name, occurrences in names.items():
            if occurrences > 1:
                print(f"warning: duplicate item {name!r}", file=sys.stderr)
    if as_json:
        print(json.dumps(report, indent=2))
    elif checklist:
        print(render_checklist(rows))
    else:
        counts = count_units(rows) if show_counts else None
        print(render(report, counts, shares=shares, imperial=imperial))


if __name__ == "__main__":
    main()
