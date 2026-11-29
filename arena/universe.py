"""The current S&P 500 list, read from Wikipedia's constituents table.

Wikipedia's text is licensed CC BY-SA 4.0, so the list can be republished with
credit. Every hand file stores the tickers it drew from and the page revision
they came from, so the draw can be re-run even after the page changes.
"""

from __future__ import annotations

import re
import urllib.parse

from . import net

PAGE = "List of S&P 500 companies"
API = "https://en.wikipedia.org/w/api.php"
SOURCE = "Wikipedia, List of S&P 500 companies (CC BY-SA 4.0)"

_CELL_BREAK = re.compile(r"\n\s*\|\|?|\|\|")
_TICKER = re.compile(r"\{\{[^{}|]+\|\s*([A-Z][A-Z.]*)\s*\}\}")
_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]")
_CIK = re.compile(r"^\d{10}$")


def parse_constituents(wikitext: str) -> list[dict]:
    """Rows of the constituents table as dicts with ticker, name, sector and cik."""
    start = wikitext.find('id="constituents"')
    if start < 0:
        raise ValueError("constituents table not found on the page")
    table = wikitext[start:]
    end = table.find("\n|}")
    table = table[: end if end >= 0 else len(table)]
    out = []
    for row in table.split("\n|-")[1:]:
        cells = [c.strip() for c in _CELL_BREAK.split(row) if c.strip()]
        if not cells or cells[0].startswith("!"):
            continue
        ticker = _TICKER.search(cells[0])
        cik = next((c for c in cells if _CIK.match(c)), None)
        if not ticker or not cik or len(cells) < 3:
            raise ValueError(f"unreadable row in constituents table: {row[:120]!r}")
        name = _LINK.sub(r"\1", cells[1]).strip()
        out.append({"ticker": ticker.group(1), "name": name, "sector": cells[2], "cik": cik})
    return out


def check(companies: list[dict]) -> None:
    """Refuse a list that doesn't look like the S&P 500, such as a vandalised page."""
    tickers = [c["ticker"] for c in companies]
    if not 495 <= len(tickers) <= 510:
        raise ValueError(f"S&P 500 list has {len(tickers)} tickers, expected about 503")
    if len(set(tickers)) != len(tickers):
        raise ValueError("S&P 500 list has duplicate tickers")


def sample(count: int = 40) -> dict:
    """A made-up universe for tests and the offline dry run. No real companies."""
    sectors = ["Sample sector A", "Sample sector B", "Sample sector C", "Sample sector D"]
    companies = [{
        "ticker": f"Q{chr(65 + i // 26)}{chr(65 + i % 26)}",
        "name": f"Sample Company {i + 1:03d}",
        "sector": sectors[i % len(sectors)],
        "cik": f"{9_000_001 + i:010d}",
    } for i in range(count)]
    return {"source": "synthetic sample universe (not the S&P 500)", "revision": None,
            "companies": companies}


def fetch(get_json=net.get_json) -> dict:
    """Return {"source", "revision", "companies"} for the live page."""
    query = urllib.parse.urlencode({
        "action": "parse", "page": PAGE, "prop": "wikitext|revid",
        "format": "json", "formatversion": 2,
    })
    parsed = get_json(f"{API}?{query}")["parse"]
    companies = parse_constituents(parsed["wikitext"])
    check(companies)
    return {"source": SOURCE, "revision": parsed.get("revid"), "companies": companies}
