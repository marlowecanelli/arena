"""Company filings and reported numbers from SEC EDGAR.

EDGAR is free, needs no account, and its content is public record. The SEC
does ask every automated client to say who it is, with a contact email in
the User-Agent, and it blocks clients that don't. The email comes from the
SEC_CONTACT_EMAIL setting and is sent to sec.gov only.

Everything here is point in time: a number or filing counts only if it was
filed before the hand's date.
"""

from __future__ import annotations

import hashlib
import random
import re
import time
from datetime import date, timedelta
from html.parser import HTMLParser

from . import net

FILING_DAYS = 30
INSIDER_FORMS = {"3", "4", "5", "144", "3/A", "4/A", "5/A", "144/A"}
# Banks file a pricing supplement for every structured note they sell: Morgan
# Stanley filed about 1,200 in one 30-day window, which pushed its earnings
# 8-K and 10-Q off the list. These are counted, like insider forms, not listed.
OFFERING_FORMS = {"424B2", "424B3", "424B5", "424B7", "424B8", "FWP"}
MAX_LISTED = 15      # filings listed per company, newest first
MAX_EXCERPTS = 3     # 8-Ks per company that get a text excerpt
EXCERPT_CHARS = 900

ANNUAL_DAYS = (350, 380)
QUARTER_DAYS = (80, 120)
STALE_ANNUAL = 500   # days; older than this before the hand counts as not reported
STALE_RECENT = 200

ITEMS_8K = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation",
    "2.04": "Triggering Events That Accelerate a Financial Obligation",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Failure to Satisfy a Listing Rule",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Changes in Registrant's Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure or Appointment of Directors or Officers",
    "5.03": "Amendments to Articles of Incorporation or Bylaws",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}

# Each metric lists the XBRL tags that can carry it. For one period the first
# tag that has a value wins, which follows companies that switched tags.
FLOW_TAGS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
                "RevenuesNetOfInterestExpense"],   # how banks and brokers report it
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "eps_diluted": ["EarningsPerShareDiluted"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities",
                            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
}
BALANCE_TAGS = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
}
QUARTER_METRICS = ("revenue", "net_income", "eps_diluted")


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


# ---------------------------------------------------------------- sources

class Edgar:
    """Live EDGAR. About 12 requests per hand, spaced out to stay far under
    the SEC's limit of 10 a second."""

    name = "SEC EDGAR"

    def __init__(self, contact_email: str, get_json=net.get_json, get_text=net.get_text,
                 pause: float = 0.2):
        if not contact_email or "@" not in contact_email:
            raise ValueError("SEC_CONTACT_EMAIL is not set; the SEC blocks clients without one")
        self._headers = {"User-Agent": f"arena-paper-trading/0.1 {contact_email}"}
        self._get_json, self._get_text, self._pause = get_json, get_text, pause

    def _wait(self):
        if self._pause:
            time.sleep(self._pause)

    def submissions(self, cik: str) -> dict:
        self._wait()
        return self._get_json(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=self._headers)

    def facts(self, cik: str) -> dict:
        self._wait()
        try:
            return self._get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                                  headers=self._headers)
        except net.NetError as e:
            if e.status == 404:   # the company has no tagged financial data
                return {}
            raise

    def document(self, cik: str, accession: str, name: str) -> str:
        self._wait()
        url = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
               f"{accession.replace('-', '')}/{name}")
        return self._get_text(url, headers=self._headers)


class SampleEdgar:
    """Made-up filings in EDGAR's own JSON shapes, for tests and the offline
    dry run. The same parsing code reads these and the real thing."""

    name = "synthetic sample filings (not real filings)"

    def __init__(self, today: date):
        self._today = today

    def _rng(self, cik: str, salt: str) -> random.Random:
        return random.Random(int(hashlib.sha256(f"sample:{cik}:{salt}".encode()).hexdigest(), 16))

    def submissions(self, cik: str) -> dict:
        rng = self._rng(cik, "filings")
        rows = []
        earnings_day = self._today - timedelta(days=rng.randint(3, 25))
        rows.append((earnings_day, "8-K", "2.02,9.01", "8-K"))
        if rng.random() < 0.5:
            rows.append((self._today - timedelta(days=rng.randint(2, 28)), "8-K", "5.02", "8-K"))
        if rng.random() < 0.6:
            rows.append((earnings_day + timedelta(days=1), "10-Q", "", "10-Q"))
        for _ in range(rng.randint(0, 4)):
            rows.append((self._today - timedelta(days=rng.randint(1, 29)), "4", "", "FORM 4"))
        rows.append((self._today - timedelta(days=45), "8-K", "8.01", "8-K"))  # outside the window
        rows.sort(key=lambda r: r[0], reverse=True)
        recent = {k: [] for k in ("accessionNumber", "filingDate", "form", "items",
                                  "primaryDocument", "primaryDocDescription")}
        for n, (day, form, items, desc) in enumerate(rows):
            recent["accessionNumber"].append(f"{cik}-{day:%y}-{n:06d}")
            recent["filingDate"].append(day.isoformat())
            recent["form"].append(form)
            recent["items"].append(items)
            recent["primaryDocument"].append(f"doc{n}.htm")
            recent["primaryDocDescription"].append(desc)
        return {"cik": cik, "name": f"Sample Company {cik[-3:]}",
                "sicDescription": "Sample industry (made up)", "fiscalYearEnd": "1231",
                "filings": {"recent": recent}}

    def facts(self, cik: str) -> dict:
        rng = self._rng(cik, "facts")
        today = self._today
        last_fy = today.year - 1 if today >= date(today.year, 2, 20) else today.year - 2
        revenue = rng.uniform(2e9, 60e9)
        margin = rng.uniform(0.04, 0.25)
        shares = rng.uniform(1e8, 2e9)
        flows = {k: [] for k in ("Revenues", "OperatingIncomeLoss", "NetIncomeLoss",
                                 "NetCashProvidedByUsedInOperatingActivities")}
        eps, balance = [], {k: [] for k in ("CashAndCashEquivalentsAtCarryingValue", "Assets",
                                            "Liabilities", "StockholdersEquity", "LongTermDebt")}

        def add_period(start: date, end: date, scale: float, form: str, filed: date):
            if filed >= today:
                return
            rev = revenue * scale * (1 + rng.uniform(-0.05, 0.05))
            net_income = rev * margin
            common = {"start": start.isoformat(), "end": end.isoformat(),
                      "form": form, "filed": filed.isoformat()}
            flows["Revenues"].append({**common, "val": round(rev)})
            flows["OperatingIncomeLoss"].append({**common, "val": round(net_income * 1.3)})
            flows["NetIncomeLoss"].append({**common, "val": round(net_income)})
            flows["NetCashProvidedByUsedInOperatingActivities"].append(
                {**common, "val": round(net_income * 1.2)})
            eps.append({**common, "val": round(net_income / shares, 2)})

        def add_balance(end: date, form: str, filed: date):
            if filed >= today:
                return
            assets = revenue * 1.5
            common = {"end": end.isoformat(), "form": form, "filed": filed.isoformat()}
            for tag, share in (("CashAndCashEquivalentsAtCarryingValue", 0.08), ("Assets", 1.0),
                               ("Liabilities", 0.6), ("StockholdersEquity", 0.4),
                               ("LongTermDebt", 0.25)):
                balance[tag].append({**common, "val": round(assets * share)})

        for year in (last_fy - 1, last_fy):
            filed = date(year + 1, 2, 15)
            add_period(date(year, 1, 1), date(year, 12, 31), 1.0, "10-K", filed)
            add_balance(date(year, 12, 31), "10-K", filed)
        for year in (today.year - 1, today.year):
            for month, last_day in ((3, 31), (6, 30), (9, 30)):
                end = date(year, month, last_day)
                filed = end + timedelta(days=30)
                add_period(date(year, month - 2, 1), end, 0.25, "10-Q", filed)
                if month > 3:  # 10-Qs also carry year-to-date figures; the parser must skip them
                    add_period(date(year, 1, 1), end, month / 12, "10-Q", filed)
                add_balance(end, "10-Q", filed)

        def usd(entries):
            return {"units": {"USD": entries}}

        gaap = {tag: usd(entries) for tag, entries in {**flows, **balance}.items()}
        gaap["EarningsPerShareDiluted"] = {"units": {"USD/shares": eps}}
        cover = [{"end": e["end"], "val": round(shares), "form": e["form"], "filed": e["filed"]}
                 for e in balance["Assets"]]
        return {"cik": int(cik), "entityName": f"Sample Company {cik[-3:]}",
                "facts": {"us-gaap": gaap,
                          "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": cover}}}}}

    def document(self, cik: str, accession: str, name: str) -> str:
        return ("<html><head><title>8-K</title></head><body><p>FORM 8-K cover page</p>"
                f"<p><b>Item 2.02</b> Results of Operations and Financial Condition.</p>"
                f"<p>Sample Company {cik[-3:]} announced made-up results for its latest quarter. "
                "This text is synthetic and exists only to test the packet builder.</p>"
                "<p>Item 9.01 Financial Statements and Exhibits.</p></body></html>")


# ---------------------------------------------------------------- parsing

def profile(submissions: dict) -> dict:
    fye = str(submissions.get("fiscalYearEnd") or "")
    return {
        "name": submissions.get("name") or "",
        "industry": submissions.get("sicDescription") or "",
        "fiscal_year_end": f"{fye[:2]}-{fye[2:]}" if len(fye) == 4 else "",
    }


def recent_filings(submissions: dict, hand_date: str, days: int = FILING_DAYS) -> list[dict]:
    """Filings dated in the `days` before the hand date, newest first."""
    recent = submissions.get("filings", {}).get("recent", {})
    start = (date.fromisoformat(hand_date) - timedelta(days=days)).isoformat()
    out = []
    for i, filed in enumerate(recent.get("filingDate", [])):
        if not start <= filed < hand_date:
            continue

        def col(name, i=i):
            values = recent.get(name, [])
            return values[i] if i < len(values) else ""

        items = [c.strip() for c in str(col("items")).split(",") if c.strip()]
        out.append({"date": filed, "form": col("form"), "accession": col("accessionNumber"),
                    "document": col("primaryDocument"),
                    "description": col("primaryDocDescription"), "items": items})
    out.sort(key=lambda f: (f["date"], f["accession"]), reverse=True)
    return out


def _series(facts: dict, taxonomy: str, tags: list[str], unit: str, as_of: str,
            span: tuple[int, int] | None) -> dict[str, float]:
    """{period end: value} for one metric, using only what was filed before as_of.

    span is the allowed period length in days, or None for balance-sheet
    values that have no start date. When a period was reported more than once
    the latest filing wins, which is the restated number.
    """
    out: dict[str, float] = {}
    for tag in tags:
        entries = (facts.get("facts", {}).get(taxonomy, {}).get(tag, {})
                   .get("units", {}).get(unit, []))
        best: dict[str, dict] = {}
        for e in entries:
            if "end" not in e or "val" not in e or e.get("filed", "9999") >= as_of:
                continue
            if span is None:
                if "start" in e:
                    continue
            elif "start" not in e or not span[0] <= _days(e["start"], e["end"]) <= span[1]:
                continue
            if e["end"] not in best or e["filed"] > best[e["end"]]["filed"]:
                best[e["end"]] = e
        for end, e in best.items():
            out.setdefault(end, e["val"])
    return out


def fundamentals(facts: dict, hand_date: str) -> dict:
    """Latest two fiscal years, latest quarter and latest balance sheet."""
    def flow(metric, span):
        unit = "USD/shares" if metric == "eps_diluted" else "USD"
        return _series(facts, "us-gaap", FLOW_TAGS[metric], unit, hand_date, span)

    def fresh(end, limit):
        return end is not None and _days(end, hand_date) <= limit

    annual = {m: flow(m, ANNUAL_DAYS) for m in FLOW_TAGS}
    quarterly = {m: flow(m, QUARTER_DAYS) for m in QUARTER_METRICS}
    balance = {m: _series(facts, "us-gaap", tags, "USD", hand_date, None)
               for m, tags in BALANCE_TAGS.items()}
    shares = _series(facts, "dei", ["EntityCommonStockSharesOutstanding"], "shares", hand_date, None)

    out = {"fiscal_year": None, "prior_year": None, "quarter": None,
           "balance": None, "shares_outstanding": None}

    year_ends = sorted(annual["net_income"])
    fy_end = year_ends[-1] if year_ends else None
    if fresh(fy_end, STALE_ANNUAL):
        out["fiscal_year"] = {"end": fy_end, **{m: annual[m].get(fy_end) for m in FLOW_TAGS}}
        earlier = [e for e in year_ends if 300 <= _days(e, fy_end) <= 430]
        if earlier:
            out["prior_year"] = {"end": earlier[-1],
                                 **{m: annual[m].get(earlier[-1]) for m in FLOW_TAGS}}

    q_end = max(quarterly["net_income"], default=None)
    if fresh(q_end, STALE_RECENT):
        out["quarter"] = {"end": q_end, **{m: quarterly[m].get(q_end) for m in QUARTER_METRICS}}

    b_end = max(balance["assets"], default=None)
    if fresh(b_end, STALE_RECENT):
        out["balance"] = {"end": b_end, **{m: balance[m].get(b_end) for m in BALANCE_TAGS}}

    s_end = max(shares, default=None)
    if fresh(s_end, STALE_RECENT):
        out["shares_outstanding"] = {"end": s_end, "value": shares[s_end]}
    return out


class _Text(HTMLParser):
    SKIP = {"script", "style", "head", "ix:header"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skipping += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    """The body of an 8-K from its first "Item N.NN" heading, cut to `limit` characters."""
    m = re.search(r"Item\s+\d\.\d\d", text)
    if not m:
        return ""
    body = text[m.start():]
    if len(body) <= limit:
        return body
    return body[:limit].rsplit(" ", 1)[0] + " ..."


def company_report(source, cik: str, hand_date: str) -> dict:
    """Everything the packet says about one company."""
    submissions = source.submissions(cik)
    filings = recent_filings(submissions, hand_date)
    insider = sum(1 for f in filings if f["form"] in INSIDER_FORMS)
    offering = sum(1 for f in filings if f["form"] in OFFERING_FORMS)
    listed = [f for f in filings if f["form"] not in INSIDER_FORMS | OFFERING_FORMS]
    shown = listed[:MAX_LISTED]
    excerpts = 0
    for f in shown:
        if not f["form"].startswith("8-K") or excerpts >= MAX_EXCERPTS or not f["document"]:
            continue
        excerpts += 1
        try:
            f["excerpt"] = excerpt(html_to_text(source.document(cik, f["accession"], f["document"])))
        except net.NetError as e:
            f["excerpt"] = ""
            f["excerpt_error"] = str(e)
    start = (date.fromisoformat(hand_date) - timedelta(days=FILING_DAYS)).isoformat()
    end = (date.fromisoformat(hand_date) - timedelta(days=1)).isoformat()
    return {
        "profile": profile(submissions),
        "fundamentals": fundamentals(source.facts(cik), hand_date),
        "filings": shown,
        "filings_not_shown": len(listed) - len(shown),
        "insider_filings": insider,
        "offering_filings": offering,
        "window": [start, end],
    }
