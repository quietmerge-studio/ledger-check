#!/usr/bin/env python3
"""ledger_check.py: arithmetic and duplicate checks for a list of invoices in CSV.

  python3 ledger_check.py invoices.csv
  python3 ledger_check.py invoices.csv --map total="Amount due" --map supplier=Vendor
  python3 ledger_check.py invoices.csv --decimal comma --dates mdy --json

Reads the file and never changes it. Standard library only, no network calls.
Row numbers match the spreadsheet. A value that cannot be read with certainty is reported, not guessed in silence.
Exit code: 0 nothing to review, 1 rows to review, 2 the file could not be checked.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal

# Earlier names win when a file has several candidates.
ALIASES = {
    "supplier": ["supplier", "supplier name", "vendor", "vendor name", "contact name", "contact", "payee", "name", "lieferant", "المورد", "اسم المورد"],
    "number": ["invoice number", "invoice no", "invoice num", "invoice #", "invoice id", "bill number", "bill no", "invoice", "num", "number",
               "reference", "rechnungsnummer", "رقم الفاتورة", "no"],
    "date": ["invoice date", "bill date", "issue date", "date", "rechnungsdatum", "datum", "تاريخ الفاتورة", "التاريخ"],
    "net": ["net", "net amount", "subtotal", "sub total", "amount before tax", "total excl vat", "total excluding vat", "total ex vat", "total excl tax", "netto", "الصافي", "المبلغ قبل الضريبة"],
    "tax": ["tax", "vat", "gst", "tax amount", "vat amount", "tax total", "total vat", "total tax", "mwst", "الضريبة", "مبلغ الضريبة"],
    "rate": ["tax rate", "vat rate", "rate", "vat %", "tax %", "نسبة الضريبة"],
    "total": ["total incl vat", "total including vat", "total inc vat", "total incl tax", "total", "grand total", "total amount", "invoice total", "gross", "gross amount", "brutto", "amount", "amount due",
              "الإجمالي", "المبلغ الإجمالي"],
    "currency": ["currency", "currency code", "ccy", "währung", "العملة"],
}
LINE_COLUMNS = {"lineamount", "quantity", "qty", "unitamount", "unitprice", "lineitem", "linetotal"}
EXTRA_COLUMNS = {"discount", "shipping", "freight", "delivery", "tip", "rounding", "withholding", "withholdingtax", "retention"}
TOLERANCE = Decimal("0.02")
THREE_DECIMALS = {"KWD", "BHD", "OMR", "JOD", "IQD", "LYD", "TND"}
SYMBOLS = {"€": "EUR", "£": "GBP", "₹": "INR", "$": "$", "¥": "¥", "US$": "USD", "KD": "KWD", "SR": "SAR", "DHS": "AED", "RS": "RS", "RS.": "RS",
           "د.ك": "KWD", "ر.س": "SAR", "د.إ": "AED", "ر.ق": "QAR", "ر.ع": "OMR", "د.ب": "BHD", "د.ك.": "KWD", "ر.س.": "SAR", "د.إ.": "AED", "DH": "AED", "QR": "QAR", "RO": "OMR", "BD": "BHD",
           "A$": "AUD", "C$": "CAD", "CA$": "CAD", "AU$": "AUD", "NZ$": "NZD", "S$": "SGD", "HK$": "HKD"}
SHARED = {"$": {"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "MXN", "ARS", "CLP", "COP", "TWD"}, "¥": {"JPY", "CNY"},
          "RS": {"INR", "PKR", "LKR", "NPR", "MUR"}}
CODES = set("""AED AFN ALL AMD AOA ARS AUD AZN BAM BDT BGN BHD BND BOB BRL BWP BYN CAD CHF CLP CNY COP CRC CZK DKK DOP DZD EGP ETB EUR GBP GEL GHS GTQ
HKD HNL HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KRW KWD KZT LAK LBP LKR LYD MAD MDL MGA MKD MMK MNT MUR MVR MXN MYR MZN NAD NGN NIO NOK
NPR NZD OMR PAB PEN PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SDG SEK SGD SOS SYP THB TND TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND XAF XOF YER ZAR
ZMW ZWL""".split())
EMPTY = {"", "-", "--", "–", "—", "n/a", "na", "none", "nil", "null", "#n/a", "tbd", "tba", "?", "لا يوجد"}
SUMMARY = re.compile(r"^((grand|sub|overall|report|net)[ \-]?)?(totals?|sum|summe\w*|gesamt\w*|الإجمالي|المجموع|إجمالي)(?!\w)", re.I)
SUMMARY_END = re.compile(r"(?<!\w)(totals?|summe|gesamt|الإجمالي|المجموع)[\s:]*$", re.I)
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
GROUPED = r"\d{1,3}(?:%s\d{2,3})*%s\d{3}"


class CannotCheck(Exception):
    """File or option problem: exit code 2."""


class Unreadable(ValueError):
    pass


def plain(text):
    """Any Unicode digits to 0-9, Arabic separators to '.' and ',', direction marks and odd spaces removed."""
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text or "")
    text = text.replace("٫", ".").replace("٬", ",").replace("−", "-")
    text = re.sub("[‎‏؜‪-‮⁦-⁩﻿]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def header_key(text):
    """Vat_Amount, VATAmount and VAT amount are equal. A currency or a percentage in brackets is ignored, other words are kept."""
    text = plain(text)
    m = re.search(r"\s*[(\[]([^)\]]*)[)\]]\s*$", text)
    if m and (m.group(1).strip().upper() in CODES or re.match(r"^\s*[\d.,]+\s*%\s*$", m.group(1))):
        text = text[:m.start()]
    return re.sub(r"[\s_.\-*:()\[\]]+", "", text.lower())


def split_amount(raw):
    """(sign, bare number text, currency or None). Raises Unreadable when anything else is in the cell."""
    s = plain(raw)
    sign, currency = 1, None
    s = re.sub(r"(?<=\d)/[-=]$", "", s)                       # 1,250/-
    m = re.match(r"^([^\d(]*)\((.*)\)$", s)
    if m:
        sign, s = -1, (m.group(1) + m.group(2)).strip()
    m = re.match(r"^(.*\d)\s*(CR|DR)\.?$", s, re.I)
    if m:
        if sign < 0 or "-" in m.group(1):
            raise Unreadable(raw)
        s = m.group(1)
        sign = -1 if m.group(2).upper() == "CR" else 1
    if s.startswith("-"):
        if sign < 0:
            raise Unreadable(raw)
        sign, s = -1, s[1:].strip()
    m = re.match(r"^([^\d\-+(]*)([-+]?)\s*(\d(?:.*\d)?)([.,]?)\s*(-?)\s*([^\d\-]*)$", s)
    if not m:
        raise Unreadable(raw)
    before, lead, core, _, trail, after = m.groups()
    if (lead == "-") + (trail == "-") + (sign < 0) > 1:
        raise Unreadable(raw)
    if "-" in (lead, trail):
        sign = -1
    for part in (before.strip(), after.strip()):
        if not part:
            continue
        code = SYMBOLS.get(part.upper()) or SYMBOLS.get(part.upper().rstrip(".")) or (part.upper() if part.upper() in CODES else None)
        if not code or (currency and currency != code):
            raise Unreadable(raw)
        currency = code
    if re.match(r"^\d+(\.\d+)?[eE][+-]?\d{1,2}$", core):
        core = format(Decimal(core), "f")
        return sign, core + (".0" if "." not in core else ""), currency
    core = re.sub(r"(?<=\d)['’ ](?=\d{3}(\D|$))", "", core)
    if not re.match(r"^\d+(?:[.,]\d+)*$", core) or sum(c.isdigit() for c in core) > 15:
        raise Unreadable(raw)
    return sign, core, currency


def is_empty(raw):
    s = plain(raw).lower()
    return s in EMPTY or (s.endswith("-") and SYMBOLS.get(s[:-1].strip().upper()) is not None)      # "$ -" is Excel for zero


def mark_of(core):
    """The decimal mark this text proves ('.' or ','), '?' when it can be read two ways, None when it says nothing."""
    dots, commas = core.count("."), core.count(",")
    if dots and commas:
        return core[max(core.rfind("."), core.rfind(","))]
    if dots + commas == 0:
        return None
    sep = "." if dots else ","
    if dots + commas > 1:
        return "," if sep == "." else "."
    head, tail = core.split(sep)
    return "?" if len(tail) == 3 and len(head) <= 3 and head.strip("0") else sep


def to_decimal(core, mark, raw):
    """Read core with the given decimal mark; the other mark may only group thousands."""
    other = "," if mark == "." else "."
    whole, _, frac = core.partition(mark)
    if other in frac or mark in frac:
        raise Unreadable(raw)
    if other in whole and not re.match("^" + GROUPED % (re.escape(other), re.escape(other)) + "$", whole):
        raise Unreadable(raw)
    return Decimal(whole.replace(other, "") + ("." + frac if frac else ""))


def split_date(raw):
    """(y, m, d, None) when certain, or (y, a, b, 'two-way' or 'dmy' or 'mdy') for numeric day and month."""
    s = re.sub(r"[ T]\d{1,2}:\d{2}.*$", "", plain(raw))
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", s)
    if m:
        return (*map(int, m.groups()), None)
    year = lambda y: int(y) + 2000 if len(y) == 2 else int(y)
    m = re.match(r"^(\d{1,2})[ \-/.]*([A-Za-z]{3,9})\.?[ \-/.,]*(\d{4}|\d{2})$", s)
    if m and m.group(2).lower()[:3] in MONTHS:
        return year(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1)), None
    m = re.match(r"^([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})$", s)
    if m and m.group(1).lower()[:3] in MONTHS:
        return int(m.group(3)), MONTHS[m.group(1).lower()[:3]], int(m.group(2)), None
    m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$", s)
    if not m:
        raise Unreadable(raw)
    a, b = int(m.group(1)), int(m.group(2))
    if len(m.group(3)) == 2 and "-" in s:
        return year(m.group(3)), a, b, "loose"                 # 26-01-15 may start with the year
    kind = "dmy" if a > 12 else "mdy" if b > 12 else "same" if a == b else "two-way"
    return year(m.group(3)), a, b, kind


def make_date(parts, order, raw):
    y, a, b, kind = parts
    if kind is None:
        mo, d = a, b
    else:
        mo, d = (a, b) if order == "mdy" else (b, a)
    try:
        return date(y, mo, d)
    except ValueError:
        raise Unreadable(raw)


def supplier_key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", plain(text)).casefold())


def number_key(text):
    """RE-55821, RE 55821 and re55821 are equal; 1-23 and 12-3 are not."""
    s = unicodedata.normalize("NFKC", plain(text)).casefold()
    if s in EMPTY or not s.strip("0"):
        return ""
    s = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", "-", s)
    return re.sub(r"[\W_]+", "-", s).strip("-")


def find_columns(header, overrides):
    keys = [header_key(h) for h in header]
    found = {}
    for field, wanted in overrides.items():
        if header_key(wanted) not in keys:
            return None
        found[field] = keys.index(header_key(wanted))
    for field, names in ALIASES.items():
        if field not in found:
            names = [header_key(n) for n in names]
            hit = next((keys.index(n) for n in names if n in keys and keys.index(n) not in found.values()), None)
            if hit is not None:
                found[field] = hit
    return found


def is_label(text):
    text = plain(text)
    return bool(SUMMARY.match(text) or SUMMARY_END.search(text))


def hidden_row(line, delimiter, width, total_at):
    """True when a line inside a quoted cell splits like a row of this file and has an amount in the total column."""
    try:
        cells = next(csv.reader([line.replace('"', "")], delimiter=delimiter), [])
        return len(cells) == width > 1 and bool(split_amount(cells[total_at]))
    except (Unreadable, csv.Error):
        return False


def agreement(text, delimiter):
    """How many of the first rows split into the same number of cells (more than one)."""
    sizes = defaultdict(int)
    try:
        for i, r in enumerate(csv.reader(io.StringIO(text[:20000], newline=""), delimiter=delimiter)):
            if i == 30:
                break
            if len(r) > 1:
                sizes[len(r)] += 1
    except csv.Error:
        pass
    return max(((n, size) for size, n in sizes.items()), default=(0, 0))


def read_csv(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise CannotCheck(f"cannot open {path}: {e.strerror}")
    codecs = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252")
    text = None
    for c in codecs:
        try:
            text = raw.decode(c)
            break
        except UnicodeDecodeError:
            pass
    if text is None or "\x00" in text:
        raise CannotCheck("this is not a CSV text file; in Excel use Save As, CSV UTF-8")
    delimiter = None
    m = re.match(r"^sep=(.)\r?\n", text)
    offset = 0
    if m:
        delimiter, text, offset = m.group(1), text[m.end():], 1
    if not delimiter:
        delimiter = max(",;\t|", key=lambda d: agreement(text, d))
    csv.field_size_limit(10 ** 9)
    try:
        return delimiter, [(i + offset, r) for i, r in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), 1)]
    except csv.Error as e:
        raise CannotCheck(f"the CSV is damaged: {e}")


def check(delimiter, records, overrides=None, decimal="auto", dates="auto", today=None):
    overrides, today = overrides or {}, today or date.today()
    filled = [(n, r) for n, r in records if any(x.strip() for x in r)]
    if not filled:
        raise CannotCheck("the file is empty")
    start, cols = 0, None
    for i, (_, r) in enumerate(filled[:15]):
        c = find_columns(r, overrides)
        if c and "supplier" in c and "total" in c:
            start, cols = i, c
            break
    if cols is None:
        widest = max(filled[:15], key=lambda x: sum(bool(v.strip()) for v in x[1]))[1]
        raise CannotCheck("no header row with a supplier and a total column was found. Columns seen: "
                          + ", ".join(h.strip() for h in widest if h.strip()) + ". Name them with --map supplier=... --map total=...")
    header = [h.strip() for h in filled[start][1]]
    keys = [header_key(h) for h in header]
    issues, notes = [], []

    def add(row, code, message):
        issues.append({"row": row, "code": code, "message": message})

    if start:
        notes.append(f"header found in row {filled[start][0]}; the rows above it were not read")
    for f, i in cols.items():
        if keys.count(keys[i]) > 1:
            notes.append(f"several columns could be {f}: {', '.join(header[j] for j, k in enumerate(keys) if k == keys[i])}; the first one was used")
    extra = [header[i] for i, k in enumerate(keys) if k in EXTRA_COLUMNS]
    by_line = [header[i] for i, k in enumerate(keys) if k in LINE_COLUMNS]
    m = re.search(r"[(\[]([A-Z]{3})[)\]]", header[cols["total"]])
    header_currency = m.group(1) if m and m.group(1) in CODES else None

    rows, body = [], filled[start + 1:]
    all_longer = bool(body) and all(len(r) > len(header) and not any(x.strip() for x in r[len(header):]) for _, r in body)
    if all_longer:
        add(body[0][0], "extra_cells", "every row has more cells than the header: if amounts like 1,234.50 have no quote marks, the columns are shifted")
    for n, r in body:
        cell = {f: (r[i].strip() if i < len(r) else "") for f, i in cols.items()}
        for f in ALIASES:
            cell.setdefault(f, "")
        if any(hidden_row(line, delimiter, len(header), cols["total"]) for x in r if "\n" in x for line in x.splitlines()[1:]):
            add(n, "broken_quote", "a cell holds several lines that look like rows: a quote mark is probably missing, and rows may be hidden in it")
        if any(x.strip() for x in r[len(header):]) or (len(r) > len(header) and not all_longer):
            add(n, "extra_cells", "more cells than the header has, probably an amount like 1,234.50 without quote marks; its amounts and date were not used")
            cell.update(net="", tax="", rate="", date="", total="")
            cell["shifted"] = True
        first = next(plain(x) for x in r if x.strip())
        unused = not number_key(cell["number"]) or ("date" in cols and not cell["date"])
        cell["label"] = is_label(cell["number"]) or is_label(cell["date"]) or (unused and (is_label(cell["supplier"]) or is_label(first)))
        if is_label(cell["date"]):
            cell["date"] = ""
        rows.append((n, cell))

    # First pass: take the cells apart and see which decimal mark and date order the file proves.
    parsed, marks, orders = [], set(), set()
    for n, cell in rows:
        p = {"row": n, "cell": cell, "currency": None}
        for f in ("net", "tax", "total"):
            p[f] = None
            if is_empty(cell[f]):
                continue
            try:
                p[f] = split_amount(cell[f])
            except Unreadable:
                add(n, "unreadable", f"{f} '{cell[f]}' is not an amount this tool can read")
        found = {p[f][2] for f in ("net", "tax", "total") if p[f] and p[f][2]}
        own = plain(cell["currency"]).upper()
        own = SYMBOLS.get(own, own)
        if len(found) > 1 or (own and any(x != own and own not in SHARED.get(x, ()) for x in found)):
            add(n, "currency", f"more than one currency in this row: {', '.join(sorted(found | ({own} if own else set())))}")
        p["currency"] = own or (sorted(found)[0] if found else header_currency) or "(no currency)"
        if p["currency"] not in THREE_DECIMALS:
            marks |= {mark_of(p[f][1]) for f in ("net", "tax", "total") if p[f]}
        p["date"] = None
        if plain(cell["date"]).lower() not in EMPTY:
            try:
                p["date"] = split_date(cell["date"])
                orders.add(p["date"][3])
            except Unreadable:
                add(n, "unreadable", f"date '{cell['date']}' is not a date this tool can read")
        parsed.append(p)
    proved = marks & {".", ","}
    mark = {"point": ".", "comma": ","}.get(decimal) or (proved.pop() if len(proved) == 1 else None)
    fallback = mark or ("," if delimiter == ";" else None)
    order = dates if dates != "auto" else "mdy" if "mdy" in orders and "dmy" not in orders else "dmy"
    order_known = dates != "auto" or ("mdy" in orders) != ("dmy" in orders)

    clean, two_way, two_way_dates, unread_rates, nameless = [], [], [], [], []
    running, section = defaultdict(Decimal), defaultdict(Decimal)
    for p in parsed:
        n, cell = p["row"], p["cell"]
        currency = p["currency"]
        v = {}
        for f in ("net", "tax", "total"):
            v[f] = None
            if not p[f]:
                continue
            sign, core, _ = p[f]
            seen = mark_of(core)
            if seen == "?":
                sep = "." if "." in core else ","
                use = mark
                three = currency in THREE_DECIMALS
                if decimal == "auto" and sep == "." and three and mark != ",":
                    use = "."
                elif decimal == "auto" and (not mark or (mark == sep and not three) or (mark != sep and three and sep == ".")):
                    use = fallback or "."        # no proof, or three decimals in a currency that has two
                    two_way.append((n, f, cell[f], to_decimal(core, use, cell[f])))
            else:
                use = (None if currency in THREE_DECIMALS and decimal == "auto" and seen else mark) or seen or "."
            try:
                v[f] = sign * to_decimal(core, use, cell[f]) + 0
            except Unreadable:
                add(n, "unreadable", f"{f} '{cell[f]}' does not fit a decimal {'comma' if use == ',' else 'point'}")
        rate, text = None, plain(cell["rate"])
        hits = re.findall(r"(\d{1,3}(?:[.,]\d{1,4})?)\s*%", text) or re.findall(r"^\d{1,3}(?:[.,]\d{1,4})?$", text)
        if len(hits) == 1:
            rate = Decimal(hits[0].replace(",", "."))
            rate = rate * 100 if 0 < rate < 1 and "%" not in text else rate
        elif text.lower() not in EMPTY:
            unread_rates.append(n)
        day = None
        if p["date"]:
            kind = p["date"][3]
            try:
                use = kind if kind in ("dmy", "mdy") and dates == "auto" else order
                if kind == "loose" and dates == "auto":
                    use = "dmy" if p["date"][1] > 12 else "mdy" if p["date"][2] > 12 else order
                day = make_date(p["date"], use, cell["date"])
                if (kind == "two-way" and not order_known) or (kind == "loose" and dates == "auto"):
                    two_way_dates.append((n, cell["date"], day))
            except Unreadable:
                add(n, "unreadable", f"date '{cell['date']}' is not a valid date")
        supplier, num = supplier_key(cell["supplier"]), number_key(cell["number"])
        net, tax, total = v["net"], v["tax"], v["total"]
        stray = not cell.get("shifted") and (cell["label"] or (not supplier and not num and not cell["date"]))
        if stray:
            sums = [x for part in (running, section) if part
                    for x in [v for k, v in part.items() if currency in (k, "(no currency)")] + [sum(part.values(), Decimal(0))]]
            section.clear()
            if total is not None and any(abs(x - total) <= TOLERANCE for x in sums):
                notes.append(f"row {n} is the total of the rows above it and was left out")
                continue
            what = f"'{plain(cell['supplier'])}' " if cell["label"] and supplier else "no supplier, number or date"
            add(n, "total_row", f"{what}: read as a total or subtotal row, so it is not in the totals; if it is a real bill, give it an invoice number")
            continue
        if not supplier:
            nameless.append(n)
        if is_empty(cell["total"]) and not cell.get("shifted"):
            add(n, "missing", "no total")
        if total is not None:
            running[currency] += total
            section[currency] += total
        if not by_line and None not in (net, tax, total) and abs(net + tax - total) > TOLERANCE:
            hint = f" (the file also has: {', '.join(extra)})" if extra else ""
            add(n, "sum", f"net {net} + tax {tax} = {net + tax}, but the total is {total}{hint}")
        if None not in (net, tax, rate) and not by_line:
            expected = net * rate / 100
            if abs(expected - tax) > TOLERANCE + abs(net) * Decimal("0.0005"):
                add(n, "tax_rate", f"tax {tax} is not {rate.normalize():f}% of {net} (about {expected.quantize(Decimal('0.01'))})")
        if day and day > today:
            add(n, "future_date", f"date {day} is in the future")
        clean.append({"row": n, "supplier": supplier, "number": num, "date": day, "total": total, "currency": currency})

    if two_way:
        n, f, raw, val = two_way[0]
        add(n, "separator", f"{len(two_way)} amount(s) can be read two ways, first: {f} '{raw}', read here as {val}. "
                            "Set --decimal comma or --decimal point; results are not reliable until then")
    if two_way_dates:
        n, raw, day = two_way_dates[0]
        add(n, "date_order", f"{len(two_way_dates)} date(s) can be read two ways, first: '{raw}', read here as {day}. Set --dates dmy or --dates mdy")

    if len(nameless) > 5 and len(nameless) * 3 > len(clean):
        add(nameless[0], "missing", f"{len(nameless)} rows have no supplier name; a report grouped by supplier is not supported, and duplicates were not checked in these rows")
    else:
        for n in nameless:
            add(n, "missing", "no supplier name")
    if unread_rates:
        notes.append(f"{len(unread_rates)} tax rate(s) could not be read and were not checked, first in row {unread_rates[0]}")

    repeated, totals = set(), {}
    if by_line:
        notes.append(f"one row per invoice line (column {by_line[0]}): duplicates, sums and totals were not checked; use a list with one row per invoice")
    else:
        groups = defaultdict(list)
        for c in clean:
            if c["supplier"] and c["number"]:
                groups[c["supplier"], c["number"]].append(c)
        for g in groups.values():
            for c in g[1:]:
                twin = next((e for e in g if e["row"] < c["row"] and c["total"] is not None
                             and (e["total"], e["currency"]) == (c["total"], c["currency"])), None)
                if twin:
                    repeated.add(c["row"])
                    add(c["row"], "duplicate", f"same supplier, invoice number and total as row {twin['row']}; left out of the totals")
                elif c["total"] is None or g[0]["total"] is None:
                    add(c["row"], "same_number", f"same supplier and invoice number as row {g[0]['row']}; an amount could not be read, so compare them by hand")
                else:
                    add(c["row"], "same_number", f"same supplier and invoice number as row {g[0]['row']}, but another amount "
                                                 f"({g[0]['total']} {g[0]['currency']} and {c['total']} {c['currency']}); both are in the totals")
        groups = defaultdict(list)
        for c in clean:
            if c["row"] not in repeated and c["supplier"] and c["date"] and c["total"] is not None:
                groups[c["supplier"], c["date"], c["total"], c["currency"]].append(c)
        for g in groups.values():
            for c in g[1:]:
                add(c["row"], "possible_duplicate", f"same supplier, date and total as row {g[0]['row']}, different or missing number; still in the totals")
        sums = defaultdict(Decimal)
        for c in clean:
            if c["total"] is not None and c["row"] not in repeated:
                sums[c["currency"]] += c["total"]
        totals = {k: str(x) for k, x in sorted(sums.items())}
        unread = sum(c["total"] is None for c in clean)
        if unread:
            notes.append(f"{unread} row(s) have no readable total and are not in the totals")
    issues.sort(key=lambda i: i["row"])
    return {"rows": len(clean), "columns": {f: header[i] for f, i in cols.items()}, "fields_not_found": [f for f in ALIASES if f not in cols],
            "notes": notes, "issues": issues, "totals_without_duplicates": totals}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Check a CSV list of invoices for duplicates and wrong sums.")
    p.add_argument("file")
    p.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN", help="fields: " + ", ".join(ALIASES))
    p.add_argument("--decimal", choices=["auto", "point", "comma"], default="auto")
    p.add_argument("--dates", choices=["auto", "dmy", "mdy"], default="auto")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        overrides = {}
        for m in a.map:
            field, _, col = m.partition("=")
            if field not in ALIASES or not col:
                raise CannotCheck(f"--map needs FIELD=COLUMN with FIELD one of {', '.join(ALIASES)}")
            overrides[field] = col
        out = check(*read_csv(a.file), overrides, a.decimal, a.dates)
    except CannotCheck as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("Columns used: " + ", ".join(f"{k} = {v}" for k, v in out["columns"].items()))
        if out["fields_not_found"]:
            print("Not found, so not checked: " + ", ".join(out["fields_not_found"]))
        for n in out["notes"]:
            print("Note: " + n)
        print(f"{out['rows']} rows, {len({i['row'] for i in out['issues']})} to review")
        for i in out["issues"]:
            print(f"  row {i['row']}  {i['code']}: {i['message']}")
        print("Totals without duplicates: " + (", ".join(f"{k} {v}" for k, v in out["totals_without_duplicates"].items()) or "none"))
    return 1 if out["issues"] else 0


if __name__ == "__main__":
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 1
    sys.exit(code)
