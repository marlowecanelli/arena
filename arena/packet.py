"""The packet: one fixed block of text that every player gets for a hand.

`gather` does the fetching. `build_packet` is pure: the same inputs always
give the same bytes, so the packet's SHA-256 in the hand file pins down what
the models saw.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import edgar
from .tradingdays import previous_trading_day

PRICE_DAYS = 365

_FLOW_LABELS = [("revenue", "revenue"), ("operating_income", "operating income"),
                ("net_income", "net income"), ("eps_diluted", "diluted EPS"),
                ("operating_cash_flow", "operating cash flow")]
_BALANCE_LABELS = [("cash", "cash"), ("assets", "total assets"),
                   ("liabilities", "total liabilities"), ("equity", "shareholders' equity"),
                   ("long_term_debt", "long-term debt")]


def gather(hand_date: date, hand: list[str], companies: dict, price_source, filing_source):
    """Fetch the raw material: (reports, bars), both keyed by ticker."""
    start = hand_date - timedelta(days=PRICE_DAYS)
    end = previous_trading_day(hand_date)
    reports, bars = {}, {}
    for ticker in hand:
        bars[ticker] = price_source.daily(ticker, start, end)
        if not bars[ticker]:
            raise ValueError(f"no price history for {ticker}")
        reports[ticker] = edgar.company_report(filing_source, companies[ticker]["cik"],
                                               hand_date.isoformat())
    return reports, bars


def _money(v) -> str:
    if v is None:
        return "not reported"
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e9:
        return f"{sign}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:.1f}M"
    return f"{sign}${a:,.0f}"


def _eps(v) -> str:
    if v is None:
        return "not reported"
    return f"{'-' if v < 0 else ''}${abs(v):.2f}"


def _flow_line(label: str, row: dict | None, metrics) -> str:
    if not row:
        return f"  {label}: not reported"
    parts = [f"{name} {_eps(row.get(key)) if key == 'eps_diluted' else _money(row.get(key))}"
             for key, name in metrics]
    return f"  {label} {row['end']}: " + ", ".join(parts)


def _fundamentals_block(ticker: str, f: dict) -> list[str]:
    lines = [ticker]
    lines.append(_flow_line("Fiscal year ended", f.get("fiscal_year"), _FLOW_LABELS))
    lines.append(_flow_line("Fiscal year ended", f.get("prior_year"), _FLOW_LABELS))
    lines.append(_flow_line("Latest quarter ended", f.get("quarter"),
                            [m for m in _FLOW_LABELS if m[0] in edgar.QUARTER_METRICS]))
    lines.append(_flow_line("Balance sheet", f.get("balance"), _BALANCE_LABELS))
    shares = f.get("shares_outstanding")
    lines.append(f"  Shares outstanding {shares['end']}: {shares['value']:,.0f}" if shares
                 else "  Shares outstanding: not reported")
    return lines


def _filings_block(ticker: str, report: dict) -> list[str]:
    lines = [ticker]
    for f in report["filings"]:
        names = [f"{code} {edgar.ITEMS_8K.get(code, 'Other item')}" for code in f["items"]]
        detail = "; ".join(names) or f["description"] or ""
        if detail.strip().upper() == f["form"].upper():
            detail = ""
        lines.append(f"  {f['date']} {f['form']}" + (f": {detail}" if detail else ""))
        if f.get("excerpt"):
            lines.append(f"    Text: {f['excerpt']}")
        elif "excerpt" in f:
            lines.append("    Text: not retrieved")
    if report["filings_not_shown"]:
        lines.append(f"  {report['filings_not_shown']} older filings in the window not listed")
    if report.get("offering_filings"):
        lines.append(f"  Note and debt offering documents (424B, FWP): {report['offering_filings']} filed")
    if report["insider_filings"]:
        lines.append(f"  Insider ownership forms (3, 4, 5, 144): {report['insider_filings']} filed")
    if len(lines) == 1:
        lines.append("  No filings in the window")
    return lines


def _price_table(hand: list[str], bars: dict) -> list[str]:
    by_ticker = {t: {b["date"]: b["adj_close"] for b in bars[t]} for t in hand}
    days = sorted({d for prices in by_ticker.values() for d in prices})
    lines = ["date," + ",".join(hand)]
    for d in days:
        cells = [f"{by_ticker[t][d]:.2f}" if d in by_ticker[t] else "" for t in hand]
        lines.append(d + "," + ",".join(cells))
    return lines


def build_packet(hand_date: str, hand: list[str], companies: dict, reports: dict, bars: dict) -> str:
    """The packet text. `companies` maps ticker to its row from the universe."""
    days = sorted({b["date"] for t in hand for b in bars[t]})
    window = reports[hand[0]]["window"]
    lines = [
        "ARENA PACKET",
        f"Hand date: {hand_date}",
        f"Stocks: {', '.join(hand)}",
        "Everything below was public before the hand date. Money is in US dollars.",
        "",
        "== COMPANIES ==",
    ]
    for t in hand:
        p = reports[t]["profile"]
        bits = [t, companies[t]["name"], f"sector: {companies[t]['sector']}"]
        if p["industry"]:
            bits.append(f"industry: {p['industry']}")
        if p["fiscal_year_end"]:
            bits.append(f"fiscal year ends {p['fiscal_year_end']}")
        lines.append(" | ".join(bits))

    lines += ["", "== FUNDAMENTALS (as reported in SEC filings made before the hand date) =="]
    for t in hand:
        lines += _fundamentals_block(t, reports[t]["fundamentals"])

    lines += ["", f"== SEC FILINGS, {window[0]} to {window[1]} =="]
    for t in hand:
        lines += _filings_block(t, reports[t])

    lines += ["", f"== DAILY CLOSING PRICES, {days[0]} to {days[-1]} ==",
              "Adjusted for splits and dividends. A blank means the stock did not trade that day."]
    lines += _price_table(hand, bars)
    return "\n".join(lines) + "\n"


def size(packet: str) -> dict:
    """Characters and a rough token count. Measured on 2026-11-10: an 18,644
    character packet was 14,237 tokens to Gemini, about 1.3 characters a
    token, because the price table is mostly digits."""
    return {"chars": len(packet), "tokens_estimate": round(len(packet) / 1.3)}
