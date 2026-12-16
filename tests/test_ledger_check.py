import importlib.util, json, pathlib, subprocess, sys, tempfile, unittest
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/ledger-check/scripts/ledger_check.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("ledger_check", SCRIPT)
lc = importlib.util.module_from_spec(spec); spec.loader.exec_module(lc)


def run(text, *args, enc="utf-8"):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "x.csv"; p.write_bytes(text.encode(enc))
        r = subprocess.run([sys.executable, str(SCRIPT), str(p), "--json", *args], capture_output=True, text=True, encoding="utf-8")
        assert p.read_bytes() == text.encode(enc), "input file was changed"
        assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, (json.loads(r.stdout) if r.stdout else r.stderr)


def codes(out):
    return [(i["row"], i["code"]) for i in out["issues"]]


def totals(text, *args):
    return run(text, *args)[1]["totals_without_duplicates"]


class T(unittest.TestCase):
    def test_example(self):
        rc, out = run((ROOT / "examples/invoices.csv").read_text(encoding="utf-8"))
        self.assertEqual(rc, 1)
        self.assertEqual(codes(out), [(5, "duplicate"), (6, "tax_rate"), (8, "possible_duplicate"), (9, "sum")])
        self.assertEqual(out["totals_without_duplicates"], {"EUR": "231.22", "GBP": "425.00", "KWD": "53.250", "SAR": "897.00", "USD": "105.00"})

    def test_single_amounts(self):
        for raw, want in [("1,234.50", "1234.50"), ("1.234,50", "1234.50"), ("12,50", "12.50"), ("(45.00)", "-45.00"), ("45.00-", "-45.00"),
                          ("-45.00", "-45.00"), ("€ 1 234,50", "1234.50"), ("KWD 5.100", "5.100"), ("د.ك 5.100", "5.100"), ("١٢٣٫٥٠", "123.50"),
                          ("1,234,567", "1234567"), ("0,125", "0.125"), ("-0.00", "0.00"), ("100 CR", "-100"), ("1.2E+03", "1200.0"),
                          ("12,34,567.00", "1234567.00"), ("1'234.50", "1234.50"), ("$1,200.00", "1200.00")]:
            rc, out = run(f'supplier,total\nA,"{raw}"\n')
            self.assertEqual((rc, list(out["totals_without_duplicates"].values())), (0, [want]), raw)

    def test_garbage_is_reported(self):
        for raw in ("12O.50", "100/120", "120.00 (inc 20.00 VAT)", "12.34.56", "abc", "12-34", "1,23,4", "1" * 40, "5 foo", "-(5)", "--5"):
            rc, out = run(f'supplier,total\nA,"{raw}"\n')
            self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(2, "unreadable")], {}), raw)

    def test_decimal_mark_is_taken_from_the_file(self):
        self.assertEqual(run("Supplier;Total\nA;1.500\nB;1.000,00\n")[1]["totals_without_duplicates"], {"(no currency)": "2500.00"})
        rc, out = run('supplier,total\nA,"1,500"\nB,"2,500.00"\n')
        self.assertEqual((rc, out["totals_without_duplicates"]), (0, {"(no currency)": "4000.00"}))
        rc, out = run("Supplier;Total\nA;1.500\nB;2.500\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(2, "separator")], {"(no currency)": "4000"}))
        self.assertEqual(run("supplier,total\nA,1.500\n")[0], 1)
        self.assertEqual(totals("supplier,total\nA,1.500\n", "--decimal", "point"), {"(no currency)": "1.500"})
        self.assertEqual(codes(run("supplier,total\nA,12.50\n", "--decimal", "comma")[1]), [(2, "unreadable")])

    def test_dates(self):
        body = "supplier,date,total\n"
        for d in ("15-Jan-2026", '"Jan 15, 2026"', "15/01/26", "15/01/2026 00:00", "01/15/2026", "2026-01-15T10:00:00", "15.01.2026", "15 January 2026"):
            rc, out = run(body + f"A,{d},5\nA,2026-01-15,5\n")
            self.assertEqual(codes(out), [(3, "possible_duplicate")], d)
        self.assertEqual(codes(run(body + "A,02/03/2026,5\nB,03/04/2026,5\n")[1]), [(2, "date_order")])
        self.assertEqual(run(body + "A,02/03/2026,5\nB,01/13/2026,5\n")[0], 0)
        self.assertEqual(codes(run(body + "A,2026-02-30,5\n")[1]), [(2, "unreadable")])

    def test_total_rows(self):
        rc, out = run("supplier,date,number,net,tax,total,currency\nA,2026-01-01,1,100,20,120,GBP\nB,2026-01-01,2,100,20,120,GBP\nTotal,,,200,40,240,\n")
        self.assertEqual((rc, out["rows"], out["totals_without_duplicates"]), (0, 2, {"GBP": "240"}))
        rc, out = run("supplier,date,total\nA,2026-01-01,120\n,,120\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([], {"(no currency)": "120"}))
        g = "Supplier,Invoice number,Date,Total\nA,1,2026-01-15,100\n"
        for row in ("Total for A,,,100", "TOTAL GBP,,,100", "Total due,,,100", "Gesamtbetrag,,,100", "Total,,31/01/2026,100", "Subtotal,,,100", "المجموع,,,100"):
            rc, out = run(g + row + "\n")
            self.assertEqual((rc, out["totals_without_duplicates"], len(out["notes"])), (0, {"(no currency)": "100"}, 1), row)
            rc, out = run(g + row[:-3] + "70\n")
            self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(3, "total_row")], {"(no currency)": "100"}), row)
        self.assertEqual(totals(g + "Total Energies,77,2026-01-15,50\nSumUp,,2026-01-16,5\n"), {"(no currency)": "155"})
        self.assertEqual(codes(run("supplier,total\nTotal,120\n")[1]), [(2, "total_row")])
        self.assertEqual(run("supplier,total,memo\nA,120,Total\n")[1]["rows"], 1)

    def test_second_review(self):
        g = "Supplier,Invoice number,Date,Total\n"
        rc, out = run(g + "A,1,2026-01-15,1,234.50\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(2, "extra_cells")], {}))
        self.assertEqual(codes(run('supplier,total\nA,"1,500"\nB,"2,500"\nC,"99,5"\n')[1]), [(2, "separator")])
        self.assertEqual(codes(run("supplier,total\nA,1250.500 KWD\nB,1.234 EUR\n")[1]), [(3, "separator")])
        self.assertEqual(totals("supplier,total\nA,1250.500 KWD\nB,\"1.234,00 EUR\"\n"), {"EUR": "1234.00", "KWD": "1250.500"})
        for h in ("MwSt", "VATAmount", "VAT (15%)", "Tax_Amount"):
            self.assertEqual(codes(run(f"Vendor,Net,{h},Total\nA,100,15,150\n")[1]), [(2, "sum")], h)
        self.assertEqual(codes(run("No.,Supplier,Invoice,Total\n1,A,X1,5\n2,A,X1,5\n")[1]), [(3, "duplicate")])
        rc, out = run("Vendor,Total (excl. VAT),VAT,Total (incl. VAT)\nA,100,15,115\n")
        self.assertEqual((rc, out["notes"], out["totals_without_duplicates"]), (0, [], {"(no currency)": "115"}))
        h = "supplier,net,tax,tax rate,total\n"
        self.assertEqual(codes(run(h + "A,100,5,20% (VAT on Expenses),105\n")[1]), [(2, "tax_rate")])
        self.assertIn("tax rate", run(h + "A,100,5,Standard,105\n")[1]["notes"][0])
        self.assertEqual(codes(run("supplier,total\nA,-100.00 CR\n")[1]), [(2, "unreadable")])
        g = "supplier,invoice number,total\n"
        rc, out = run(g + "A,1,120\nA,1,60\nA,1,60\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(3, "same_number"), (4, "duplicate")], {"(no currency)": "180"}))
        self.assertEqual(codes(run(g + "A,1,abc\nA,1,xyz\n")[1]), [(2, "unreadable"), (3, "unreadable"), (3, "same_number")])
        for raw, want in (("$(1,234.50)", {"$": "-1234.50"}), ("Dhs. 1,250.00", {"AED": "1250.00"}), ("1,250.00/-", {"(no currency)": "1250.00"}),
                          ("QR 5.00", {"QAR": "5.00"}), ("A$5.00", {"AUD": "5.00"})):
            self.assertEqual(totals(f'supplier,total\nA,"{raw}"\n'), want, raw)
        self.assertEqual(codes(run("supplier,total\nA,$ -\n")[1]), [(2, "missing")])
        self.assertEqual(run('supplier,date,total\n"Acme Ltd\n12 High St, London, UK",2026-01-01,5\n')[0], 0)
        self.assertEqual(codes(run("supplier,date,total\nA,26-01-15,5\nB,02/03/2026,5\n")[1]), [(2, "date_order")])
        self.assertEqual(codes(run("supplier,total,currency\nA,$100,EUR\nB,$100,CAD\n")[1]), [(2, "currency")])

    def test_third_review(self):
        g = "Supplier,Invoice No,Date,Total\n"
        rc, out = run(g + "Acme,1,2026-01-01,100\nAcme,2,2026-01-02,50\nAcme Total,,,150\nBolt,3,2026-01-03,70\nBolt Total,,,70\nGrand Total,,,220\n")
        self.assertEqual((rc, out["rows"], out["totals_without_duplicates"]), (0, 3, {"(no currency)": "220"}))
        rc, out = run(g + "A,1,2026-01-01,100\nB,2,2026-01-02,50\nTotal January,,,150\nA,3,2026-02-01,30\nTotal February,,,30\nTotal,3,,180\n")
        self.assertEqual((rc, out["totals_without_duplicates"]), (0, {"(no currency)": "180"}))
        for row in (",,2026-01 Total,100", ",Total,,100"):
            rc, out = run(g + "A,1,2026-01-01,100\n" + row + "\n")
            self.assertEqual((rc, out["totals_without_duplicates"]), (0, {"(no currency)": "100"}), row)
        h = "Supplier,Invoice No,Date,Total,Notes\n"
        rc, out = run(h + "A,1,2026-01-15,1,234.50,\nB,2,2026-01-15,5,\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(2, "extra_cells")], {"(no currency)": "5"}))
        self.assertEqual(codes(run(h + "A,1,2026-01-15,1,234.50,\n")[1]), [(2, "extra_cells")])
        self.assertIn("Amount (USD), Amount (AED)", run("Contact,Amount (USD),Amount (AED)\nA,5,18\n")[1]["notes"][0])
        self.assertEqual(run("No.,Supplier,Total\n7,A,5\n")[1]["columns"]["number"], "No.")
        self.assertEqual(codes(run("supplier,total\n" + ",5\n" * 3 + "A,1\n" * 0 + "B,2\n")[1])[0][1], "total_row")
        rc, out = run("supplier,date,total\n" + "".join(f",2026-01-{d:02d},{d}\n" for d in range(1, 21)))
        self.assertEqual(codes(out), [(2, "missing")])

    def test_currency(self):
        self.assertEqual(totals("supplier,total\nA,5 USD\nB,5 EUR\nC,£5\n"), {"EUR": "5", "GBP": "5", "USD": "5"})
        self.assertEqual(totals("Vendor,Total (AED)\nA,5\n"), {"AED": "5"})
        self.assertEqual(codes(run("supplier,total,currency\nA,5 USD,EUR\n")[1]), [(2, "currency")])

    def test_headers(self):
        self.assertEqual(run("ContactName,InvoiceNumber,Total\nA,1,5\n")[0], 0)
        self.assertEqual(run("Num,Name,Amount\n1,A,5\n1,A,5\n")[1]["columns"], {"supplier": "Name", "number": "Num", "total": "Amount"})
        self.assertEqual(run("Lieferant;Netto;MwSt;Brutto\nA;100,00;19,00;119,00\n", enc="cp1252")[0], 0)
        self.assertEqual(run("Vendor,Amount due,Net,Tax,Gross Amount\nA,0,100,20,120\n")[0], 0)
        rc, out = run("My company,,\nExpenses,,\n\nVendor,Date,Total\nA,soon,5\n")
        self.assertEqual(codes(out), [(5, "unreadable")])
        self.assertEqual(run("sep=;\nVendor;Total\nA;x\n")[1]["issues"][0]["row"], 3)
        self.assertIn("several columns", run("Vendor,Total,Total\nA,5,6\n")[1]["notes"][0])
        self.assertEqual(run("Vendor|Total\nA|5\n")[0], 0)
        self.assertEqual(run("Vendor,Total\nA,5\n", enc="utf-16")[0], 0)

    def test_arabic(self):
        rc, out = run("المورد,رقم الفاتورة,التاريخ,الصافي,الضريبة,الإجمالي\nأ,١,2026-01-02,100,15,115\nأ,1,2026-01-02,100,15,115\n")
        self.assertEqual(codes(out), [(3, "duplicate")])

    def test_duplicates(self):
        h = "supplier,invoice number,total\n"
        self.assertEqual(codes(run(h + "A,RE-55821,5\na,re55821,5\nA,RE 55821,5\n")[1]), [(3, "duplicate"), (4, "duplicate")])
        self.assertEqual(run(h + "A,1-23,5\nA,12-3,5\nA,N/A,5\nA,N/A,5\n")[0], 0)
        rc, out = run(h + "A,1,10\na,1,12\n")
        self.assertEqual((codes(out), out["totals_without_duplicates"]), ([(3, "same_number")], {"(no currency)": "22"}))
        rc, out = run("ContactName,InvoiceNumber,Total,LineAmount\nA,1,10,4\nA,1,10,6\n")
        self.assertEqual((rc, out["totals_without_duplicates"]), (0, {}))
        self.assertIn("one row per invoice line", out["notes"][0])

    def test_rates(self):
        h = "supplier,net,tax,tax rate,total\n"
        self.assertEqual(codes(run(h + "A,100,20,0.2,120\nB,100,20,0.15,120\nC,100,0,Exempt,100\nD,N/A,,20%,120\n")[1]), [(3, "tax_rate")])

    def test_damaged_files(self):
        self.assertEqual(codes(run('supplier,number,total\n"A,1,5\nB,2,6\nC,3,7\n')[1])[0], (2, "broken_quote"))
        self.assertEqual(codes(run('supplier,number,total\n"A,1,5\n' + "B,2,6\n" * 40000)[1])[0], (2, "broken_quote"))
        for bad in ("", "\n\n", "who,pay\nA,5\n"):
            self.assertEqual(run(bad)[0], 2)
        self.assertEqual(run("who,pay\nA,5\n", "--map", "supplier=who", "--map", "total=pay")[0], 0)
        self.assertEqual(run("who,pay\nA,5\n", "--map", "supplier=nope", "--map", "total=pay")[0], 2)

    def test_future_and_missing(self):
        rc, out = run("supplier,date,total\nA,2999-01-01,5\n,2026-01-01,\nB,soon,x\n")
        self.assertEqual(sorted(codes(out)), [(2, "future_date"), (3, "missing"), (3, "missing"), (4, "unreadable"), (4, "unreadable")])


if __name__ == "__main__":
    unittest.main()
