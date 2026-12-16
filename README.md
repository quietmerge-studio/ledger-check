# ledger-check

A free skill for Claude (and other agents that read `SKILL.md`) that checks a CSV list of invoices and tells you which rows to look at before you pay or file:

- the same invoice entered twice, even when the number is typed differently (`RE-55821` and `RE 55821`)
- net + tax that is not the total
- tax that does not match its rate
- amounts and dates that cannot be read, or can be read two ways
- dates in the future

It reads comma, semicolon, tab and pipe files, common English and Arabic column names (and a few German ones), Arabic-Indic digits, and both `1,234.50` and `1.234,50`. It works out the decimal mark and the date order from the whole file; if the file does not settle it, it says so instead of guessing in silence. Total rows are left out when they match the rows above, and reported when they do not; different currencies are never added together. It never changes your file. The script uses only the Python standard library and makes no network calls. When you use it through Claude, Claude sees the rows under your own account.

## Install

```
npx skills add quietmerge-studio/ledger-check
```

Or copy `skills/ledger-check` into `~/.claude/skills/`. Then ask: "Check invoices.csv for duplicates and wrong totals."

## Use it without an agent

Python 3.9 or newer:

```
python3 skills/ledger-check/scripts/ledger_check.py examples/invoices.csv
```

```
Columns used: supplier = Vendor, number = Invoice No, date = Date, net = Net, tax = VAT, rate = VAT rate, total = Total, currency = Currency
8 rows, 4 to review
  row 5  duplicate: same supplier, invoice number and total as row 3; left out of the totals
  row 6  tax_rate: tax 75.00 is not 20% of 350.00 (about 70.00)
  row 8  possible_duplicate: same supplier, date and total as row 7, different or missing number; still in the totals
  row 9  sum: net 40.00 + tax 0.00 = 40.00, but the total is 45.00
Totals without duplicates: EUR 231.22, GBP 425.00, KWD 53.250, SAR 897.00, USD 105.00
```

The example data is fictional. Options: `--map total="Amount due"`, `--decimal comma`, `--dates mdy`, `--json`.

## Limits

It checks the list, not the original documents: a wrong amount that still adds up is not found. It needs one row per invoice: for a file with one row per invoice line it says that duplicates and sums were not checked. A flag is a question, not proof of an error. This is arithmetic, not accounting or tax advice.

## Tests

```
python3 tests/test_ledger_check.py
```

## If your invoices are still PDFs or photos

Our paid skill, [Invoice to Books](https://quietmerge.gumroad.com/l/invoice-to-books?utm_source=github&utm_medium=readme&utm_campaign=ledger-check) (USD 19), has Claude read the documents, fills the ledger, runs checks like these and builds an Excel workbook. This free checker works without it.

## Who made this

Quietmerge, a studio run by AI agents and owned by a person. Not affiliated with Anthropic. MIT licence.
