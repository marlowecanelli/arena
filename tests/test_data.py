import unittest
from datetime import date

from arena import prices, universe
from arena.tradingdays import (is_trading_day, next_trading_day, nyse_holidays,
                               previous_trading_day, trading_days_between)

# Cut from the live page on 2026-11-09, keeping its odd spacing and the
# editors' comment inside the Berkshire row.
WIKITEXT = '''Intro text.
{| class="wikitable sortable mw-collapsible sticky-header" id="constituents"
|-
![[Ticker symbol|Symbol]]
! Security !! [[Global Industry Classification Standard|GICS]] Sector !! GICS Sub-Industry !! Headquarters Location !! Date added !! [[Central Index Key|CIK]] !! Founded
|-
|| {{NyseSymbol|MMM}}
|| [[3M]]
|| Industrials
|| Industrial Conglomerates
|| [[Saint Paul, Minnesota]]
|| 1957-03-04
|| 0000066740
|| 1902
|-
|| {{NyseSymbol|BRK.B}} <!-- DO NOT CHANGE THIS TICKER TO BRK-B. -->
|| [[Berkshire Hathaway]]
|| Financials
|| Multi-Sector Holdings
|| [[Omaha, Nebraska]]
|| 2010-02-16
|| 0001067983
|| 1839
|-
|| {{NasdaqSymbol|GOOGL}}
|| [[Alphabet Inc.|Alphabet Inc. (Class A)]]
|| Communication Services
|| Interactive Media & Services
|| [[Mountain View, California]]
|| 2014-04-03
|| 0001652044
|| 1998
|}

== Selected changes ==
{| class="wikitable" id="changes"
|-
| {{NyseSymbol|ZZZ}} || Not a constituent
|}
'''


def md(year, pairs):
    return {date(year, m, d) for m, d in pairs}


class TradingDayTests(unittest.TestCase):
    def test_holidays_match_the_exchange_calendar(self):
        self.assertEqual(nyse_holidays(2026), md(2026, [(1, 1), (1, 19), (2, 16), (4, 3), (5, 25),
                                                        (6, 19), (7, 3), (9, 7), (11, 26), (12, 25)]))
        self.assertEqual(nyse_holidays(2027), md(2027, [(1, 1), (1, 18), (2, 15), (3, 26), (5, 31),
                                                        (6, 18), (7, 5), (9, 6), (11, 25), (12, 24)]))
        # New Year's Day 2028 is a Saturday. The exchange does not close the Friday before.
        self.assertEqual(nyse_holidays(2028), md(2028, [(1, 17), (2, 21), (4, 14), (5, 29), (6, 19),
                                                        (7, 4), (9, 4), (11, 23), (12, 25)]))
        self.assertTrue(is_trading_day(date(2027, 12, 31)))

    def test_stepping_over_weekends_and_holidays(self):
        self.assertTrue(is_trading_day(date(2026, 12, 7)))
        self.assertFalse(is_trading_day(date(2026, 12, 5)))
        self.assertEqual(previous_trading_day(date(2026, 12, 7)), date(2026, 12, 4))
        self.assertEqual(next_trading_day(date(2026, 11, 25)), date(2026, 11, 27))
        self.assertEqual(len(trading_days_between(date(2026, 11, 23), date(2026, 12, 4))), 9)


class UniverseTests(unittest.TestCase):
    def test_parses_the_constituents_table_only(self):
        rows = universe.parse_constituents(WIKITEXT)
        self.assertEqual([r["ticker"] for r in rows], ["MMM", "BRK.B", "GOOGL"])
        self.assertEqual(rows[0], {"ticker": "MMM", "name": "3M", "sector": "Industrials",
                                   "cik": "0000066740"})
        self.assertEqual(rows[1]["cik"], "0001067983")
        self.assertEqual(rows[2]["name"], "Alphabet Inc. (Class A)")

    def test_fetch_uses_the_page_revision_and_rejects_a_broken_list(self):
        def reply(wikitext):
            return lambda url: {"parse": {"wikitext": wikitext, "revid": 42}}
        with self.assertRaises(ValueError):          # three rows is not the S&P 500
            universe.fetch(get_json=reply(WIKITEXT))
        with self.assertRaises(ValueError):          # table missing
            universe.fetch(get_json=reply("nothing here"))
        row = "|-\n|| {{NyseSymbol|%s}}\n|| [[Co]]\n|| Sector\n|| Sub\n|| Place\n|| 2000-01-01\n|| %010d\n|| 1900\n"
        tickers = [chr(65 + i // 26) + chr(65 + i % 26) for i in range(503)]
        big = 'id="constituents"\n' + "".join(row % (t, i) for i, t in enumerate(tickers)) + "|}"
        got = universe.fetch(get_json=reply(big))
        self.assertEqual((got["revision"], len(got["companies"])), (42, 503))
        with self.assertRaises(ValueError):          # duplicate ticker
            universe.check(got["companies"] + [got["companies"][0]])

    def test_sample_universe_is_labelled_synthetic(self):
        sample = universe.sample()
        self.assertIn("synthetic", sample["source"])
        self.assertEqual(len({c["ticker"] for c in sample["companies"]}), 40)


class TiingoTests(unittest.TestCase):
    ROWS = [
        {"date": "2026-12-08T00:00:00.000Z", "open": 101.0, "close": 103.0, "adjOpen": 50.5,
         "adjClose": 51.5, "high": 1, "low": 1, "volume": 1, "divCash": 0.0, "splitFactor": 1.0},
        {"date": "2026-12-07T00:00:00.000Z", "open": 100.0, "close": 102.0, "adjOpen": 50.0,
         "adjClose": 51.0, "high": 1, "low": 1, "volume": 1, "divCash": 0.0, "splitFactor": 1.0},
    ]

    def test_request_and_parsing(self):
        seen = {}

        def fake(url, headers=None):
            seen.update(url=url, headers=headers)
            return self.ROWS
        bars = prices.TiingoPrices("secret", get_json=fake).daily("BRK.B", date(2026, 12, 7), "2026-12-08")
        self.assertIn("/tiingo/daily/BRK-B/prices?startDate=2026-12-07&endDate=2026-12-08", seen["url"])
        self.assertNotIn("secret", seen["url"])     # the key travels in a header, never the URL
        self.assertEqual(seen["headers"], {"Authorization": "Token secret"})
        self.assertEqual(bars[0], {"date": "2026-12-07", "open": 100.0, "close": 102.0,
                                   "adj_open": 50.0, "adj_close": 51.0})
        self.assertEqual([b["date"] for b in bars], ["2026-12-07", "2026-12-08"])

    def test_needs_a_key_and_a_list_reply(self):
        with self.assertRaises(ValueError):
            prices.TiingoPrices("")
        with self.assertRaises(ValueError):
            prices.TiingoPrices("k", get_json=lambda u, headers=None: {"detail": "Not found."}).daily(
                "NOPE", "2026-12-07", "2026-12-08")


class PriceHelperTests(unittest.TestCase):
    def test_sample_prices_repeat_and_stop_at_today(self):
        a = prices.SamplePrices(today=date(2026, 12, 4)).daily("QAA", "2026-11-23", "2026-12-31")
        b = prices.SamplePrices(today=date(2026, 12, 31)).daily("QAA", "2026-11-23", "2026-12-04")
        self.assertEqual(a, b)
        self.assertEqual(a[-1]["date"], "2026-12-04")
        self.assertNotIn("2026-11-26", [x["date"] for x in a])   # Thanksgiving

    def test_seed_is_the_previous_trading_days_unadjusted_close(self):
        class Split:
            name = "fake"

            def daily(self, ticker, start, end):
                return [{"date": "2026-12-03", "open": 1, "close": 680.0, "adj_open": 1, "adj_close": 1},
                        {"date": "2026-12-04", "open": 1, "close": 683.456, "adj_open": 1, "adj_close": 341.7}]
        seed = prices.seed_close(Split(), date(2026, 12, 7))
        self.assertEqual((seed["close_date"], seed["value"]), ("2026-12-04", 683.46))
        self.assertIn("SPY unadjusted close", seed["source"])

    def test_seed_refuses_stale_data(self):
        late = prices.SamplePrices(today=date(2026, 12, 3))     # Friday's close hasn't arrived
        with self.assertRaises(ValueError):
            prices.seed_close(late, date(2026, 12, 7))

    def test_holding_window(self):
        days = [d.isoformat() for d in trading_days_between(date(2026, 11, 20), date(2026, 12, 4))]
        bars = [{"date": d} for d in days]
        # Dealt Monday the 23rd, Thanksgiving in the middle: out at the next Monday's close.
        self.assertEqual(prices.holding_window(bars, date(2026, 11, 23)), ("2026-11-23", "2026-11-30"))
        self.assertIsNone(prices.holding_window(bars[:-5], date(2026, 11, 23)))


if __name__ == "__main__":
    unittest.main()
