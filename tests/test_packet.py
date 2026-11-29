import unittest
from datetime import date

from arena import edgar, net, packet, prices, universe

HAND_DATE = "2026-12-07"


def fact(val, end, filed, start=None, form="10-K"):
    e = {"val": val, "end": end, "filed": filed, "form": form}
    if start:
        e["start"] = start
    return e


# The shapes and quirks here are from 3M's real EDGAR records: a 10-Q carries
# both the quarter and the year to date, the revenue tag changed over time,
# and the plain cash tag went stale years ago.
FACTS = {"cik": 66740, "entityName": "Test Co", "facts": {
    "us-gaap": {
        "Revenues": {"units": {"USD": [
            fact(30e9, "2024-12-31", "2025-02-05", "2024-01-01"),
        ]}},
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
            fact(24e9, "2025-12-31", "2026-02-04", "2025-01-01"),
            fact(18.9e9, "2026-09-30", "2026-10-21", "2026-01-01", "10-Q"),   # year to date
            fact(6.5e9, "2026-09-30", "2026-10-21", "2026-07-01", "10-Q"),    # the quarter
        ]}},
        "NetIncomeLoss": {"units": {"USD": [
            fact(4.0e9, "2024-12-31", "2025-02-05", "2024-01-01"),
            fact(4.1e9, "2024-12-31", "2026-02-04", "2024-01-01"),            # restated a year later
            fact(3.2e9, "2025-12-31", "2026-02-04", "2025-01-01"),
            fact(2.4e9, "2026-09-30", "2026-10-21", "2026-01-01", "10-Q"),
            fact(0.8e9, "2026-09-30", "2026-10-21", "2026-07-01", "10-Q"),
            fact(9.9e9, "2026-12-31", "2027-02-03", "2026-01-01"),            # filed after the hand
        ]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [
            fact(5.9, "2025-12-31", "2026-02-04", "2025-01-01"),
            fact(-1.53, "2026-09-30", "2026-10-21", "2026-07-01", "10-Q"),
        ]}},
        "Assets": {"units": {"USD": [
            fact(38e9, "2025-12-31", "2026-02-04"),
            fact(37e9, "2026-09-30", "2026-10-21", form="10-Q"),
        ]}},
        "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [
            fact(3.0e9, "2017-12-31", "2018-02-08"),
        ]}},
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": {"units": {"USD": [
            fact(5.2e9, "2026-09-30", "2026-10-21", form="10-Q"),
        ]}},
    },
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        fact(531_000_000, "2026-09-30", "2026-10-21", form="10-Q"),
    ]}}},
}}

SUBMISSIONS = {"cik": "0000066740", "name": "Test Co", "sicDescription": "Surgical Appliances",
               "fiscalYearEnd": "1231", "filings": {"recent": {
                   "accessionNumber": ["0-26-9", "0-26-8", "0-26-7", "0-26-6", "0-26-5"],
                   "filingDate": ["2026-12-07", "2026-12-01", "2026-11-20", "2026-11-18", "2026-11-06"],
                   "form": ["8-K", "4", "8-K", "10-Q", "8-K"],
                   "items": ["8.01", "", "2.02,9.01", "", "5.02"],
                   "primaryDocument": ["a.htm", "x.xml", "b.htm", "q.htm", "c.htm"],
                   "primaryDocDescription": ["8-K", "FORM 4", "8-K", "10-Q", "8-K"]}}}


class FundamentalsTests(unittest.TestCase):
    def setUp(self):
        self.f = edgar.fundamentals(FACTS, HAND_DATE)

    def test_fiscal_years_use_only_what_was_filed_before_the_hand(self):
        self.assertEqual(self.f["fiscal_year"]["end"], "2025-12-31")
        self.assertEqual(self.f["fiscal_year"]["net_income"], 3.2e9)
        self.assertEqual(self.f["fiscal_year"]["revenue"], 24e9)
        self.assertIsNone(self.f["fiscal_year"]["operating_income"])     # never tagged
        self.assertEqual(self.f["prior_year"]["revenue"], 30e9)          # older tag still read
        self.assertEqual(self.f["prior_year"]["net_income"], 4.1e9)      # the restated number

    def test_restatement_filed_after_an_earlier_hand_is_not_used(self):
        early = edgar.fundamentals(FACTS, "2025-06-02")
        self.assertEqual(early["fiscal_year"]["end"], "2024-12-31")
        self.assertEqual(early["fiscal_year"]["net_income"], 4.0e9)

    def test_quarter_skips_year_to_date_figures(self):
        self.assertEqual(self.f["quarter"], {"end": "2026-09-30", "revenue": 6.5e9,
                                             "net_income": 0.8e9, "eps_diluted": -1.53})

    def test_balance_sheet_drops_stale_tags(self):
        self.assertEqual(self.f["balance"]["end"], "2026-09-30")
        self.assertEqual(self.f["balance"]["cash"], 5.2e9)
        self.assertIsNone(self.f["balance"]["liabilities"])
        self.assertEqual(self.f["shares_outstanding"], {"end": "2026-09-30", "value": 531_000_000})

    def test_company_with_no_data(self):
        self.assertEqual(set(edgar.fundamentals({}, HAND_DATE).values()), {None})


class FilingTests(unittest.TestCase):
    def test_window_is_the_30_days_before_the_hand(self):
        got = edgar.recent_filings(SUBMISSIONS, HAND_DATE)
        # Filed on the hand date itself: out. Filed 31 days before: out.
        self.assertEqual([f["date"] for f in got], ["2026-12-01", "2026-11-20", "2026-11-18"])
        self.assertEqual(got[1]["items"], ["2.02", "9.01"])

    def test_text_and_excerpt(self):
        html = ("<html><head><title>x</title></head><body><ix:header><p>Item 9.99 hidden</p>"
                "</ix:header><style>p{}</style><p>Cover&nbsp;page</p><p>Item&#160;2.02 Results. "
                + "word " * 400 + "</p></body></html>")
        text = edgar.html_to_text(html)
        self.assertTrue(text.startswith("Cover page Item 2.02 Results."))
        cut = edgar.excerpt(text)
        self.assertTrue(cut.startswith("Item 2.02 Results."))
        self.assertTrue(cut.endswith("word ..."))
        self.assertLessEqual(len(cut), edgar.EXCERPT_CHARS + 4)
        self.assertEqual(edgar.excerpt("no headings here"), "")

    def test_live_client_needs_a_contact_email_and_sends_it(self):
        with self.assertRaises(ValueError):
            edgar.Edgar("")
        seen = []

        def fake(url, headers=None):
            seen.append((url, headers["User-Agent"]))
            return {}
        client = edgar.Edgar("parent@example.com", get_json=fake, get_text=fake, pause=0)
        client.submissions("0000066740")
        client.document("0000066740", "0000066740-26-000123", "b.htm")
        self.assertEqual(seen[0], ("https://data.sec.gov/submissions/CIK0000066740.json",
                                   "arena-paper-trading/0.1 parent@example.com"))
        self.assertEqual(seen[1][0],
                         "https://www.sec.gov/Archives/edgar/data/66740/000006674026000123/b.htm")

    def test_missing_financial_data_is_not_an_error(self):
        def gone(url, headers=None):
            raise net.NetError("HTTP 404", 404)
        self.assertEqual(edgar.Edgar("p@example.com", get_json=gone, pause=0).facts("1"), {})


class Fake:
    """An EDGAR stand-in built from the fixtures above."""
    name = "fake"

    def __init__(self, fail_documents=False):
        self.fail = fail_documents

    def submissions(self, cik):
        return SUBMISSIONS

    def facts(self, cik):
        return FACTS

    def document(self, cik, accession, name):
        if self.fail:
            raise net.NetError("HTTP 503", 503)
        return "<p>Item 2.02 Results of Operations. Sales rose.</p>"


class ReportAndPacketTests(unittest.TestCase):
    def test_company_report(self):
        report = edgar.company_report(Fake(), "0000066740", HAND_DATE)
        self.assertEqual([f["form"] for f in report["filings"]], ["8-K", "10-Q"])
        self.assertEqual(report["insider_filings"], 1)
        self.assertEqual(report["filings"][0]["excerpt"], "Item 2.02 Results of Operations. Sales rose.")
        self.assertEqual(report["window"], ["2026-11-07", "2026-12-06"])

    def test_offering_documents_are_counted_not_listed(self):
        r = SUBMISSIONS["filings"]["recent"]
        flood = {"cik": "1", "name": "Bank", "filings": {"recent": {
            "accessionNumber": [f"0-26-{i}" for i in range(40)] + r["accessionNumber"],
            "filingDate": ["2026-12-04"] * 40 + r["filingDate"],
            "form": ["424B2", "FWP"] * 20 + r["form"],
            "items": [""] * 40 + r["items"],
            "primaryDocument": ["p.htm"] * 40 + r["primaryDocument"],
            "primaryDocDescription": ["PRICING SUPPLEMENT"] * 40 + r["primaryDocDescription"]}}}

        class Bank(Fake):
            def submissions(self, cik):
                return flood
        report = edgar.company_report(Bank(), "1", HAND_DATE)
        self.assertEqual([f["form"] for f in report["filings"]], ["8-K", "10-Q"])
        self.assertEqual((report["offering_filings"], report["filings_not_shown"]), (40, 0))

    def test_bank_revenue_tag_is_read(self):
        facts = {"facts": {"us-gaap": {
            "RevenuesNetOfInterestExpense": {"units": {"USD": [fact(70e9, "2025-12-31", "2026-02-20", "2025-01-01")]}},
            "NetIncomeLoss": {"units": {"USD": [fact(16e9, "2025-12-31", "2026-02-20", "2025-01-01")]}}}}}
        self.assertEqual(edgar.fundamentals(facts, HAND_DATE)["fiscal_year"]["revenue"], 70e9)

    def test_document_failure_is_noted_not_fatal(self):
        report = edgar.company_report(Fake(fail_documents=True), "0000066740", HAND_DATE)
        self.assertEqual(report["filings"][0]["excerpt"], "")
        self.assertIn("503", report["filings"][0]["excerpt_error"])

    def build(self):
        hand = ["AAA", "BBB", "CCC", "DDD", "EEE"]
        companies = {t: {"ticker": t, "name": f"{t} Corp", "sector": "Industrials",
                         "cik": "0000066740"} for t in hand}
        source = prices.SamplePrices(today=date(2026, 12, 4))
        reports, bars = packet.gather(date(2026, 12, 7), hand, companies, source, Fake())
        bars["EEE"] = bars["EEE"][-3:]     # a stock that only started trading last week
        return packet.build_packet(HAND_DATE, hand, companies, reports, bars), bars

    def test_packet_contents(self):
        text, bars = self.build()
        self.assertIn("Stocks: AAA, BBB, CCC, DDD, EEE", text)
        self.assertIn("AAA | AAA Corp | sector: Industrials | industry: Surgical Appliances "
                      "| fiscal year ends 12-31", text)
        self.assertIn("  Fiscal year ended 2025-12-31: revenue $24.00B, operating income not reported, "
                      "net income $3.20B, diluted EPS $5.90, operating cash flow not reported", text)
        self.assertIn("  Latest quarter ended 2026-09-30: revenue $6.50B, net income $800.0M, "
                      "diluted EPS -$1.53", text)
        self.assertIn("== SEC FILINGS, 2026-11-07 to 2026-12-06 ==", text)
        self.assertIn("  2026-11-20 8-K: 2.02 Results of Operations and Financial Condition; "
                      "9.01 Financial Statements and Exhibits", text)
        self.assertIn("  2026-11-18 10-Q\n", text)
        self.assertIn("  Insider ownership forms (3, 4, 5, 144): 1 filed", text)
        lines = text.splitlines()
        header = lines.index("date,AAA,BBB,CCC,DDD,EEE")
        rows = lines[header + 1:]
        self.assertEqual(len(rows), len(bars["AAA"]))
        self.assertGreater(len(rows), 245)                       # a year of trading days
        self.assertEqual(rows[0][:10], "2025-12-08")
        self.assertTrue(rows[0].endswith(","))                   # EEE blank a year ago
        self.assertEqual(rows[-1], "2026-12-04," + ",".join(
            f"{bars[t][-1]['adj_close']:.2f}" for t in ["AAA", "BBB", "CCC", "DDD", "EEE"]))

    def test_packet_is_the_same_bytes_every_time(self):
        self.assertEqual(self.build()[0], self.build()[0])

    def test_sample_edgar_speaks_the_real_shapes(self):
        source = edgar.SampleEdgar(today=date(2026, 12, 7))
        cik = universe.sample()["companies"][0]["cik"]
        report = edgar.company_report(source, cik, HAND_DATE)
        f = report["fundamentals"]
        self.assertEqual(f["fiscal_year"]["end"], "2025-12-31")
        self.assertEqual(f["quarter"]["end"], "2026-09-30")
        self.assertLess(f["quarter"]["revenue"], f["fiscal_year"]["revenue"] * 0.3)
        self.assertTrue(all(HAND_DATE > x["date"] >= "2026-11-07" for x in report["filings"]))

    def test_gather_fails_without_price_history(self):
        class Empty:
            name = "empty"

            def daily(self, *a):
                return []
        with self.assertRaises(ValueError):
            packet.gather(date(2026, 12, 7), ["AAA"], {"AAA": {"cik": "1"}}, Empty(), Fake())


if __name__ == "__main__":
    unittest.main()
