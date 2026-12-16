---
name: ledger-check
description: Check a CSV list of invoices or expenses for duplicate invoices, totals that do not add up, tax that does not match its rate, unreadable amounts and future dates. Use when the user has a spreadsheet or CSV of supplier invoices, bills or expenses and asks to check, audit, reconcile or clean it, or asks whether anything was entered twice.
license: MIT
---

# Ledger check

Find the rows a person should look at before they pay or file. The script does the arithmetic; you explain the result. Never change the user's file.

## Steps
1. If the list is an Excel file, export the sheet to CSV (UTF-8) in the working folder first. Keep the original.
2. Run `python3 <this skill's folder>/scripts/ledger_check.py <file.csv>`.
3. Read the "Columns used" line and every "Note". If a column was matched wrongly or not found, run again with `--map`, for example `--map total="Amount due" --map supplier=Vendor`. Fields: supplier, number, date, net, tax, rate, total, currency.
4. If `separator` appears, find out from the rest of the file or from the user whether the comma is a decimal mark, then use `--decimal comma` or `--decimal point`. If `date_order` appears, do the same with `--dates dmy` or `--dates mdy`.
5. Report: how many rows were read, how many need review, then one line per flagged row with the reason and what to check on the original document. Say which checks did not run because a column is missing.

## What the codes mean
| Code | Meaning |
|---|---|
| `duplicate` | Same supplier, invoice number and total as an earlier row. Left out of the totals. |
| `same_number` | Same supplier and invoice number, but another amount. Both are counted: find out which is right. |
| `possible_duplicate` | Same supplier, date and total, different or missing number. Still counted. |
| `sum` | Net + tax is not the total (tolerance 0.02). |
| `tax_rate` | The tax is not the stated rate of the net amount. |
| `unreadable`, `missing` | A number, date, supplier or total could not be read. |
| `separator`, `date_order` | Values can be read two ways and the file does not settle it. Reported once for the whole file. Run again with the right option before you report totals. |
| `currency` | Two currencies in one row. |
| `total_row` | Looks like a total or subtotal row, but is not the sum of the rows above. Not counted. Ask the user if it is a real bill. |
| `extra_cells` | More cells than the header, usually `1,234.50` without quote marks. The row's amounts were not used. |
| `broken_quote` | A missing quote mark may be hiding rows. Fix the file first. |
| `future_date` | The date is after today. |

## Limits
- One row per invoice. If the note says the file has one row per invoice line, ask for an invoice list instead.
- It checks the list, not the original documents. A wrong amount that still adds up is not found.
- A flag is a question, not proof of an error: two equal bills on one day can both be real.
- This is arithmetic, not accounting or tax advice. Do not correct a number without the original document.
