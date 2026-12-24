# PackTally

See which gear contributes most to your hiking pack weight.

## Try it locally

Use Python 3.10 or newer from this folder. No dependencies, accounts or network access are required. Use python3 or py if your system needs it.

```sh
python packtally.py example.csv --limit 4000
python packtally.py example.csv --top 1
python packtally.py example.csv --limit 4000 --imperial
python packtally.py example.csv --limit 3500
python packtally.py example.csv --counts
python packtally.py example.csv --shares
python packtally.py example.csv --checklist
python packtally.py example.csv --json
python packtally.py example.csv --warn-duplicates --json
python packtally.py --help
```

The sample pack weighs 3,802 g. The six stakes contribute 72 g to Shelter.

Use `--top N` to rank up to N packed items by combined weight in text or JSON. The default is three. In the sample, `--top 1` selects Water (2,000 g). Ties follow the order of first appearance among packed items. Use `--top 0` for an empty ranking. Negative values are rejected.

Use `--imperial` to display weights in pounds and ounces. PackTally rounds each weight to the nearest whole ounce before splitting it into pounds and ounces, so 453 g displays as `1 lb 0 oz`. CSV weights, `--limit` and JSON stay in grams.

Set `--limit` in grams. The sample shows `198 g under budget` at 4000, `302 g over budget` at 3500 and `on budget` at 3802. Without a limit, the text report omits the budget line. JSON keeps `remaining_g` as the limit minus pack weight (negative when over budget), or `null` without a limit.

Use `--counts` to sum quantities by kind. The six stakes count as six units. The sample has 10 packed units (8 base plus 2 consumables carried at departure) and 1 worn unit. This option affects text output only. JSON stays unchanged.

Use `--shares` to show each packed category's weight as a percentage of total pack weight, excluding worn gear. Each percentage rounds independently to one decimal place, so the sum may differ slightly from 100%. A zero-weight pack, including an all-worn load, shows no percentages. JSON stays unchanged.

Use `--warn-duplicates` to print one warning to stderr per repeated item name. PackTally ignores surrounding whitespace and case when comparing names. For example, `Tent`, ` tent ` and `TENT` produce one warning. Every row still contributes to the totals, and stdout stays unchanged even with `--json`. A quantity above one in a single row does not trigger a warning.

Use `--checklist` to print a Markdown packing checklist in first-seen category order. Each CSV row produces one checkbox with its unit count, such as `- [ ] Stakes × 6`. Worn gear is labeled `(worn)` and repeated rows remain separate. This replaces the weight report, so weight display options do not affect it. It cannot be combined with `--json`.

## Bring your own data

Copy the header exactly and replace the example rows. Use UTF-8 CSV.

```csv
item,category,grams,quantity,kind
Tent,Shelter,980,1,base
Pack,Storage,750,1,base
Water,Hydration,1000,2,consumable
Shoes,Footwear,620,1,worn
Stakes,Shelter,12,6,base
```

Enter whole grams per unit and positive integer quantities. Classify each row as base, consumable or worn. Pack weight includes base gear and consumables. Total weight also includes worn items. Identical packed names combine for ranking.

## Contribute

Browse [20 improvement ideas](ISSUES.md) and the [contribution guide](CONTRIBUTING.md). Run `python -m unittest -v` before submitting changes.

[MIT license](LICENSE)
