"""End-of-day prices.

A price source is anything with `name` and `daily(ticker, start, end)`, which
returns one dict per trading day, oldest first:

    {"date": "2026-12-07", "open": .., "close": .., "adj_open": .., "adj_close": ..}

`open` and `close` are the prices as printed that day. The `adj_` ones are
adjusted for splits and dividends and are what scoring uses (rule 8).

Raw prices never go in the public files. The vendor's free plan is for
personal use and bans redistributing its data, so the repo publishes returns
worked out from the prices and keeps the prices themselves under private/.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta

from . import net
from .tradingdays import previous_trading_day, trading_days_between

HOLD_DAYS = 4  # exit is the close this many trading days after the entry day (rule 9)
BENCHMARK = "SPY"


def _iso(d) -> str:
    return d.isoformat() if isinstance(d, date) else str(d)


class TiingoPrices:
    """Tiingo's end-of-day endpoint. Free plan: 50 requests an hour, 1,000 a day,
    500 different symbols a month. A hand needs 6 requests to deal and 6 to score."""

    name = "Tiingo end-of-day"
    BASE = "https://api.tiingo.com/tiingo/daily"

    def __init__(self, token: str, get_json=net.get_json):
        if not token:
            raise ValueError("TIINGO_API_KEY is not set")
        self._headers = {"Authorization": f"Token {token}"}
        self._get_json = get_json

    @staticmethod
    def symbol(ticker: str) -> str:
        return ticker.replace(".", "-")  # BRK.B is BRK-B at Tiingo

    def daily(self, ticker: str, start, end) -> list[dict]:
        url = (f"{self.BASE}/{self.symbol(ticker)}/prices"
               f"?startDate={_iso(start)}&endDate={_iso(end)}&format=json")
        rows = self._get_json(url, headers=self._headers)
        if not isinstance(rows, list):
            raise ValueError(f"unexpected price reply for {ticker}: {str(rows)[:120]}")
        bars = [{
            "date": r["date"][:10],
            "open": float(r["open"]), "close": float(r["close"]),
            "adj_open": float(r["adjOpen"]), "adj_close": float(r["adjClose"]),
        } for r in rows]
        return sorted(bars, key=lambda b: b["date"])


class SamplePrices:
    """Made-up prices for tests and the offline dry run. Same ticker and date
    always give the same price. Nothing here is market data."""

    name = "synthetic sample prices (not market data)"
    EPOCH = date(2024, 1, 2)

    def __init__(self, today: date | None = None):
        self._today = today  # bars after this date don't exist yet
        self._cache: dict[str, list[dict]] = {}

    def _series(self, ticker: str, through: date) -> list[dict]:
        cached = self._cache.get(ticker)
        if cached and cached[-1]["date"] >= through.isoformat():
            return cached
        seed = int(hashlib.sha256(f"sample:{ticker}".encode()).hexdigest(), 16)
        rng = random.Random(seed)
        close = 20 + rng.random() * 280
        bars = []
        for d in trading_days_between(self.EPOCH, through):
            open_ = close * (1 + rng.gauss(0, 0.004))
            close = open_ * (1 + rng.gauss(0.0003, 0.015))
            o, c = round(open_, 2), round(close, 2)
            bars.append({"date": d.isoformat(), "open": o, "close": c,
                         "adj_open": o, "adj_close": c})
        self._cache[ticker] = bars
        return bars

    def daily(self, ticker: str, start, end) -> list[dict]:
        start, end = _iso(start), _iso(end)
        last = date.fromisoformat(end)
        if self._today and last > self._today:
            last = self._today
        return [b for b in self._series(ticker, last) if start <= b["date"] <= last.isoformat()]


def seed_close(source, hand_date: date) -> dict:
    """The number that seeds the draw: SPY's closing price, as printed, on the
    trading day before the hand. Refuses stale data instead of using an older close."""
    want = previous_trading_day(hand_date)
    bars = source.daily(BENCHMARK, want - timedelta(days=7), want)
    if not bars or bars[-1]["date"] != want.isoformat():
        latest = bars[-1]["date"] if bars else "nothing"
        raise ValueError(f"no {BENCHMARK} close for {want} yet (latest is {latest})")
    return {"source": f"{BENCHMARK} unadjusted close, {source.name}",
            "close_date": want.isoformat(), "value": round(bars[-1]["close"], 2)}


# There is no S&P 500 index fetcher here on purpose. FRED is the one free
# source of the index close, and it posts each close the next day around
# 11:30 am Eastern, two hours after the open, so it can't seed a morning deal.
# FRED also hangs up on scripted downloads and carries S&P's notice that the
# index may not be reproduced without written permission. See SETUP.md.


def holding_window(benchmark_bars: list[dict], hand_date: date, hold: int = HOLD_DAYS):
    """(entry_date, exit_date) as strings, or None while the exit day hasn't traded.

    Entry is the first day the market traded on or after the hand date. Dates
    come from the benchmark's own bars, so an unscheduled closure shifts the
    window the same way for every player.
    """
    days = [b["date"] for b in benchmark_bars if b["date"] >= hand_date.isoformat()]
    if len(days) <= hold:
        return None
    return days[0], days[hold]
