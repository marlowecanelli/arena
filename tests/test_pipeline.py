import json
import tempfile
import unittest
from datetime import date, datetime, time
from pathlib import Path

from arena import CASH, STAKE, dryrun, edgar, prices, store, universe
from arena.deal import ET, AlreadyDealt, Sources, deal, log_missed_days
from arena.draw import draw_hand
from arena.settle import settle

DAY = date(2026, 12, 7)
PROMPT = "PROMPT"
MODEL = {"id": "robot", "kind": "model", "provider": "gemini", "model": "gemini-x"}


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), ET)


def sources(hand_date=DAY):
    return Sources(universe=universe.sample, prices=prices.SamplePrices(today=date(2026, 12, 4)),
                   filings=edgar.SampleEdgar(today=hand_date), data="synthetic")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def hand_file(self, day=DAY):
        return self.root / "hands" / day.isoformat() / "hand.json"

    def deal(self, players=dryrun.BASELINES, clock=lambda: at(DAY, 8), make=sources, **kw):
        return deal(self.root, make, players, {"GEMINI_API_KEY": "k"}, clock, PROMPT, "RULES", **kw)


class DealTests(Base):
    def test_locked_hand_record(self):
        record = self.deal()
        self.assertEqual(record, store.read_json(self.hand_file()))
        self.assertEqual(record["status"], "locked")
        self.assertEqual(record["seed"]["close_date"], "2026-12-04")
        # Anyone can redo the draw from what the record publishes.
        self.assertEqual(record["hand"], draw_hand("2026-12-07", record["seed"]["value"],
                                                   record["universe"]["tickers"]))
        packet_text = (self.root / "private" / "packets" / "2026-12-07.txt").read_text()
        self.assertEqual(record["packet_sha256"], store_hash(packet_text))
        self.assertEqual(record["message_sha256"], store_hash("PROMPT\n\n=== PACKET ===\n" + packet_text))
        self.assertEqual([a["player"] for a in record["answers"]], ["equal-weight", "random-split"])
        for a in record["answers"]:
            self.assertAlmostEqual(sum(a["allocation"].values()), STAKE, places=2)

    def test_public_record_holds_no_prices(self):
        self.deal()
        public = self.hand_file().read_text()
        packet_text = (self.root / "private" / "packets" / "2026-12-07.txt").read_text()
        last_row = packet_text.strip().splitlines()[-1].split(",")[1:]
        for price in last_row:
            self.assertNotIn(price, public)

    def test_closed_market_writes_nothing(self):
        self.assertIsNone(self.deal(clock=lambda: at(date(2026, 12, 5), 8)))
        self.assertFalse((self.root / "hands").exists())

    def test_never_dealt_twice(self):
        self.deal()
        before = self.hand_file().read_text()
        with self.assertRaises(AlreadyDealt):
            self.deal()
        self.assertEqual(self.hand_file().read_text(), before)

    def test_late_start_is_skipped(self):
        record = self.deal(clock=lambda: at(DAY, 9, 30))
        self.assertEqual((record["status"], record["reason"]),
                         ("skipped", "the job started after the 9:30 am lock"))
        with self.assertRaises(AlreadyDealt):       # and it can't be dealt later that day
            self.deal()

    def test_data_failure_is_skipped_with_the_reason(self):
        def broken():
            raise ValueError("TIINGO_API_KEY is not set")
        record = self.deal(make=broken)
        self.assertEqual(record["status"], "skipped")
        self.assertIn("TIINGO_API_KEY is not set", record["reason"])
        self.assertFalse((self.root / "private").exists())

    def test_stale_seed_price_is_skipped(self):
        stale = Sources(universe=universe.sample, prices=prices.SamplePrices(today=date(2026, 12, 3)),
                        filings=edgar.SampleEdgar(today=DAY), data="synthetic")
        self.assertIn("no SPY close for 2026-12-04", self.deal(make=lambda: stale)["reason"])

    def test_answers_that_finish_after_the_lock_are_thrown_away(self):
        ticks = iter([at(DAY, 9, 0), at(DAY, 9, 31)])
        record = self.deal(clock=lambda: next(ticks))
        self.assertEqual(record["status"], "skipped")
        self.assertNotIn("answers", record)
        self.assertFalse((self.root / "private").exists())

    def test_model_answer_is_parsed_and_its_version_logged(self):
        def call(player, message, env):
            hand = message.split("Stocks: ")[1].splitlines()[0].split(", ")
            text = json.dumps({"allocation": {hand[0]: 6000, CASH: 4000}, "reasoning": "why"})
            return {"status": "answered", "error": None, "text": text, "provider": "gemini",
                    "requested": "gemini-x", "version": "gemini-x-001", "served_by": "Google",
                    "response_id": "r1", "usage": {"totalTokenCount": 1}, "attempts": 1}
        record = self.deal(players=dryrun.BASELINES + [MODEL], call=call)
        robot = record["answers"][2]
        self.assertTrue(robot["valid"])
        self.assertEqual(robot["allocation"][record["hand"][0]], 6000.0)
        self.assertEqual(robot["model"]["version"], "gemini-x-001")
        raw = (self.root / "private" / "raw" / "2026-12-07" / "robot.txt").read_text()
        self.assertEqual(robot["raw_sha256"], store_hash(raw))

    def test_bad_model_answer_is_all_cash_and_unreachable_model_sits_out(self):
        replies = iter([
            {"status": "answered", "error": None, "text": "all in!", "provider": "gemini",
             "requested": "a", "version": "a-1", "served_by": None, "response_id": None,
             "usage": None, "attempts": 1},
            {"status": "no_answer", "error": "HTTP 503", "text": "", "provider": "gemini",
             "requested": "b", "version": None, "served_by": None, "response_id": None,
             "usage": None, "attempts": 3},
        ])
        players = [dict(MODEL, id="a"), dict(MODEL, id="b")]
        record = self.deal(players=players, call=lambda p, m, e: next(replies))
        a, b = record["answers"]
        self.assertEqual((a["valid"], a["allocation"][CASH]), (False, STAKE))
        self.assertEqual((b["status"], b["error"]), ("no_answer", "HTTP 503"))
        self.assertNotIn("allocation", b)

    def test_no_model_is_asked_after_last_call(self):
        def call(*a):
            raise AssertionError("must not call")
        ticks = iter([at(DAY, 9, 0), at(DAY, 9, 26), at(DAY, 9, 27)])
        record = self.deal(players=[MODEL], clock=lambda: next(ticks), call=call)
        self.assertEqual(record["answers"][0]["error"], "ran out of time before the lock")

    def test_missed_mornings_are_logged_as_skipped_not_played(self):
        self.deal(clock=lambda: at(date(2026, 12, 1), 8),
                  make=lambda: Sources(universe.sample, prices.SamplePrices(today=date(2026, 11, 30)),
                                       edgar.SampleEdgar(today=date(2026, 12, 1)), "synthetic"))
        self.deal()     # next run is the 7th: the 2nd, 3rd and 4th never ran
        for d in (2, 3, 4):
            record = store.read_json(self.hand_file(date(2026, 12, d)))
            self.assertEqual((record["status"], record["reason"]),
                             ("skipped", "the pipeline did not run that morning"))
        self.assertFalse(self.hand_file(date(2026, 12, 5)).exists())    # Saturday
        self.assertEqual(log_missed_days(self.root, DAY, at(DAY, 8)), [])


class RoleTests(Base):
    HOLDER = dict(MODEL, id="old", slot="lab", role="holder")
    CANDIDATE = dict(MODEL, id="new", slot="lab", role="candidate")

    def past(self, day, new_valid=True):
        answers = [{"player": "old", "status": "answered", "valid": True},
                   {"player": "new", "status": "answered", "valid": new_valid}]
        store.write_new(self.root / "hands" / day / "hand.json", store.dumps(
            {"hand_date": day, "status": "locked", "answers": answers,
             "roles": {"old": "holder", "new": "candidate"}}))

    def test_candidate_takes_the_slot_after_five_valid_answers_in_a_row(self):
        from arena.deal import assign_roles
        for day in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"):
            self.past(day)
        roles, moves = assign_roles(self.root, [self.HOLDER, self.CANDIDATE], DAY)
        self.assertEqual((roles, moves), ({"old": "holder", "new": "candidate"}, []))   # only 4
        self.past("2026-12-04")
        roles, moves = assign_roles(self.root, [self.HOLDER, self.CANDIDATE], DAY)
        self.assertEqual(roles, {"old": "former", "new": "holder"})
        self.assertEqual(moves[0]["old_holder"], ["old"])

    def test_one_invalid_answer_resets_the_streak(self):
        from arena.deal import assign_roles
        for day in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"):
            self.past(day)
        self.past("2026-12-04", new_valid=False)
        roles, _ = assign_roles(self.root, [self.HOLDER, self.CANDIDATE], DAY)
        self.assertEqual(roles["new"], "candidate")

    def test_an_extra_is_never_promoted(self):
        from arena.deal import assign_roles
        extra = dict(self.CANDIDATE, role="extra")
        for day in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            store.write_new(self.root / "hands" / day / "hand.json", store.dumps(
                {"hand_date": day, "status": "locked", "roles": {"old": "holder", "new": "extra"},
                 "answers": [{"player": "old", "status": "answered", "valid": True},
                             {"player": "new", "status": "answered", "valid": True}]}))
        roles, moves = assign_roles(self.root, [self.HOLDER, extra], DAY)
        self.assertEqual((roles, moves), ({"old": "holder", "new": "extra"}, []))

    def test_hand_record_carries_slot_role_and_drops_former_players(self):
        for day in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            self.past(day)
        reply = {"status": "answered", "error": None, "text": "{}", "provider": "gemini",
                 "requested": "x", "version": "x", "served_by": None, "response_id": None,
                 "usage": None, "attempts": 1}
        record = self.deal(players=[self.HOLDER, self.CANDIDATE], call=lambda p, m, e: reply)
        self.assertEqual([(a["player"], a["slot"], a["role"]) for a in record["answers"]],
                         [("new", "lab", "holder")])
        self.assertEqual(record["roles"], {"old": "former", "new": "holder"})
        self.assertEqual(record["promotions"][0]["new_holder"], "new")


class SettleTests(Base):
    def test_waits_for_the_exit_close_then_scores_once(self):
        hand = self.deal()
        through = prices.SamplePrices(today=date(2026, 12, 11))
        early = settle(self.root, prices.SamplePrices(today=date(2026, 12, 10)), lambda: at(date(2026, 12, 10), 19))
        self.assertEqual(early, [{"hand_date": "2026-12-07", "status": "waiting"}])
        same_day = settle(self.root, through, lambda: at(date(2026, 12, 11), 16, 30))
        self.assertEqual(same_day[0]["status"], "waiting")            # before 6 pm on exit day
        result = settle(self.root, through, lambda: at(date(2026, 12, 11), 18, 30))[0]
        self.assertEqual((result["entry_date"], result["exit_date"]), ("2026-12-07", "2026-12-11"))

        # Check the arithmetic against the raw sample prices.
        returns = {}
        for t in hand["hand"]:
            bars = {b["date"]: b for b in through.daily(t, "2026-12-07", "2026-12-11")}
            returns[t] = bars["2026-12-11"]["adj_close"] / bars["2026-12-07"]["adj_open"] - 1
            self.assertAlmostEqual(result["stock_returns"][t], returns[t], places=6)
        equal = sum(returns.values()) / 5
        self.assertAlmostEqual(result["equal_weight_return"], equal, places=6)
        scores = result["scores"]
        self.assertAlmostEqual(scores["equal-weight"]["raw"], equal, places=6)
        self.assertAlmostEqual(scores["equal-weight"]["vs_equal"], 0.0, places=6)
        alloc = hand["answers"][1]["allocation"]
        mine = sum(alloc[t] * returns[t] for t in hand["hand"]) / STAKE
        self.assertAlmostEqual(scores["random-split"]["raw"], mine, places=6)
        self.assertAlmostEqual(scores["random-split"]["vs_spy"], mine - result["spy_return"], places=5)

        self.assertEqual(settle(self.root, through, lambda: at(date(2026, 12, 14), 19)), [])
        public = (self.root / "hands" / "2026-12-07" / "result.json").read_text()
        private = store.read_json(self.root / "private" / "prices" / "2026-12-07.json")
        for price in private["entry_adj_open"].values():
            self.assertNotIn(str(price), public)

    def test_skipped_hands_and_sat_out_players_are_not_scored(self):
        self.deal(clock=lambda: at(DAY, 10))                           # skipped
        self.assertEqual(settle(self.root, prices.SamplePrices(), lambda: at(date(2026, 12, 20), 19)), [])

    def test_a_stock_that_stops_trading_exits_at_its_last_close(self):
        hand = self.deal()
        gone, never = hand["hand"][0], hand["hand"][1]

        class Delisted(prices.SamplePrices):
            def daily(self, ticker, start, end):
                bars = super().daily(ticker, start, end)
                if ticker == never:
                    return []
                return [b for b in bars if not (ticker == gone and b["date"] > "2026-12-09")]
        source = Delisted(today=date(2026, 12, 16))
        # Exit is Friday the 11th. The price might only be late, so wait three trading days.
        out = settle(self.root, source, lambda: at(date(2026, 12, 15), 19))
        self.assertEqual(out[0]["status"], "waiting")
        self.assertIn(gone, out[0]["reason"])
        self.assertFalse((self.root / "hands" / "2026-12-07" / "result.json").exists())
        result = settle(self.root, source, lambda: at(date(2026, 12, 16), 19))[0]
        self.assertEqual(result["status"], "scored")
        self.assertEqual(result["price_notes"], {"early_exit": {gone: "2026-12-09"}, "no_entry_price": [never]})
        bars = {b["date"]: b for b in prices.SamplePrices(today=date(2026, 12, 16)).daily(gone, "2026-12-07", "2026-12-09")}
        self.assertAlmostEqual(result["stock_returns"][gone],
                               bars["2026-12-09"]["adj_close"] / bars["2026-12-07"]["adj_open"] - 1, places=6)
        self.assertEqual(result["stock_returns"][never], 0.0)


class DryRunTests(Base):
    def test_full_baseline_hand_with_no_keys_and_no_network(self):
        hand, result = dryrun.run(self.root, date(2026, 11, 23), PROMPT)
        self.assertEqual((hand["status"], hand["data"]), ("locked", "synthetic"))
        self.assertEqual(result["exit_date"], "2026-11-30")           # Thanksgiving in the window
        self.assertEqual(set(result["scores"]), {"equal-weight", "random-split"})
        self.assertIn("synthetic", result["price_source"])


class ReplayTests(Base):
    def run_replay(self, hand_date, now):
        from arena import replay
        return replay.run(self.root, hand_date, lambda: sources(hand_date),
                          prices.SamplePrices(today=now.date()), dryrun.BASELINES, {}, PROMPT, "RULES", now)

    def test_replay_is_labelled_and_scored(self):
        hand, result, _ = self.run_replay(date(2026, 11, 30), at(date(2026, 12, 9), 11))
        self.assertEqual(hand["status"], "locked")
        self.assertEqual(hand["data"], "live, replayed 2026-12-09")
        self.assertEqual(hand["replay"]["run_at"][:10], "2026-12-09")
        self.assertIn("not part of any record", hand["replay"]["note"])
        self.assertEqual((result["entry_date"], result["exit_date"]), ("2026-11-30", "2026-12-04"))

    def test_replay_waits_when_the_five_days_are_not_up(self):
        hand, result, results = self.run_replay(date(2026, 12, 7), at(date(2026, 12, 9), 11))
        self.assertEqual((hand["status"], result), ("locked", None))
        self.assertEqual(results[0]["status"], "waiting")

    def test_replay_refuses_today_and_closed_days(self):
        for bad in (DAY, date(2026, 12, 5)):
            with self.assertRaises(ValueError):
                self.run_replay(bad, at(DAY, 11))
        self.assertFalse((self.root / "hands").exists())


class BoardTests(Base):
    run_replay = ReplayTests.run_replay

    def test_page_shows_scored_open_and_skipped_hands(self):
        from arena import board
        now = at(date(2026, 12, 9), 11)
        self.run_replay(date(2026, 11, 30), now)                       # scored
        self.run_replay(date(2026, 12, 7), now)                        # five days not up
        self.deal(clock=lambda: at(date(2026, 12, 8), 10))             # too late, logged as skipped
        hands = board.load([self.root])
        days = [h["hand"]["hand_date"] for h in hands]                 # newest first; Dec 1 to 4 were missed
        self.assertEqual((days[:2], days[-1], len(days)), (["2026-12-08", "2026-12-07"], "2026-11-30", 7))
        page = board.render(hands, now)
        for text in ("Everything on this page is practice", "Standings over 1 scored hand",
                     "Practice replay run on Wed Dec 9, 2026", "not scored yet", "Skipped."):
            self.assertIn(text, page)
        rows = {r["player"]: r for r in board.standings(hands)}
        self.assertEqual((rows["equal-weight"]["hands"], rows["equal-weight"]["vs_equal"]), (1, 0.0))

    def test_sat_out_model_is_listed_without_a_score(self):
        from arena import board
        hand = {"hand_date": "2026-12-07", "status": "locked", "data": "live", "hand": ["AAA"],
                "companies": {"AAA": {"name": "A <Co>", "sector": "Tech"}},
                "seed": {"value": 1.0, "close_date": "2026-12-04"}, "packet_size": {"chars": 10},
                "universe": {"count": 500},
                "answers": [{"player": "robot", "kind": "model", "status": "no_answer",
                             "error": "HTTP 503", "model": {"requested": "gemini-x"}}]}
        page = board.render([{"hand": hand, "result": None}], at(DAY, 11))
        self.assertIn("Sat out. HTTP 503", page)
        self.assertIn("A &lt;Co&gt;", page)
        self.assertNotIn("Everything on this page is practice", page)   # a live hand is not a replay
        self.assertEqual(board.standings([{"hand": hand, "result": None}])[0]["sat_out"], 1)


class StoreTests(Base):
    def test_write_new_refuses_to_overwrite(self):
        path = self.root / "a" / "b.json"
        store.write_new(path, "one")
        with self.assertRaises(FileExistsError):
            store.write_new(path, "two")
        self.assertEqual(path.read_text(), "one")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["b.json"])   # no temp file left

    def test_env_file(self):
        env_file = self.root / ".env"
        env_file.write_text("# comment\nARENA_TEST_KEY = 'abc'\n\nBROKEN LINE\n")
        self.assertEqual(store.load_env(env_file)["ARENA_TEST_KEY"], "abc")


def store_hash(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


if __name__ == "__main__":
    unittest.main()
