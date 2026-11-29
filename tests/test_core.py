import statistics
import unittest

from arena import CASH, STAKE
from arena.draw import draw_hand, equal_weight, random_split
from arena.score import score, validate

UNIVERSE = [f"T{i:03d}" for i in range(500)]
HAND = ["AAA", "BBB", "CCC", "DDD", "EEE"]


class DrawTests(unittest.TestCase):
    def test_same_seed_same_hand(self):
        a = draw_hand("2026-12-07", 6800.12, UNIVERSE)
        b = draw_hand("2026-12-07", 6800.12, list(reversed(UNIVERSE)))
        self.assertEqual(a, b)
        self.assertEqual(len(set(a)), 5)

    def test_seed_changes_hand(self):
        a = draw_hand("2026-12-07", 6800.12, UNIVERSE)
        self.assertNotEqual(a, draw_hand("2026-12-08", 6800.12, UNIVERSE))
        self.assertNotEqual(a, draw_hand("2026-12-07", 6800.13, UNIVERSE))

    def test_small_universe_rejected(self):
        with self.assertRaises(ValueError):
            draw_hand("2026-12-07", 6800.12, ["A", "B"])

    def test_draw_is_roughly_uniform(self):
        counts = dict.fromkeys(UNIVERSE, 0)
        for day in range(20_000):
            for t in draw_hand(f"day-{day}", 6800.0 + day, UNIVERSE):
                counts[t] += 1
        # Expected 200 each with a spread near sqrt(200 * 0.99) = 14.1.
        # A skewed draw would show a much wider spread.
        spread = statistics.pstdev(counts.values())
        self.assertTrue(12 < spread < 16.5, spread)
        self.assertGreater(min(counts.values()), 140)


class BaselineTests(unittest.TestCase):
    def test_baselines_are_valid_answers(self):
        for alloc in (equal_weight(HAND), random_split(HAND, "2026-12-07", 6800.12)):
            _, ok = validate(alloc, HAND)
            self.assertTrue(ok)
            self.assertAlmostEqual(sum(alloc.values()), STAKE, places=2)

    def test_random_split_repeats(self):
        self.assertEqual(
            random_split(HAND, "2026-12-07", 6800.12),
            random_split(list(reversed(HAND)), "2026-12-07", 6800.12),
        )


class ValidateTests(unittest.TestCase):
    def assert_invalid(self, answer):
        alloc, ok = validate(answer, HAND)
        self.assertFalse(ok)
        self.assertEqual(alloc[CASH], STAKE)

    def test_bad_answers_become_cash(self):
        self.assert_invalid("buy everything")
        self.assert_invalid({"AAA": 10_000, "ZZZ": 0})          # stock not in the hand
        self.assert_invalid({"AAA": 9_000})                      # doesn't add up
        self.assert_invalid({"AAA": 12_000, "BBB": -2_000})      # short position
        self.assert_invalid({"AAA": "10000"})                    # text, not a number
        self.assert_invalid({"AAA": float("nan"), CASH: 10_000})
        self.assert_invalid({"AAA": True, CASH: 9_999})

    def test_missing_slots_count_as_zero(self):
        alloc, ok = validate({"AAA": 4_000, CASH: 6_000}, HAND)
        self.assertTrue(ok)
        self.assertEqual(alloc["BBB"], 0.0)


class ScoreTests(unittest.TestCase):
    ENTRY = dict.fromkeys(HAND, 100.0)

    def test_hand_worked_by_hand(self):
        alloc, _ = validate({"AAA": 5_000, "BBB": 3_000, CASH: 2_000}, HAND)
        exit_ = {"AAA": 110.0, "BBB": 90.0, "CCC": 100.0, "DDD": 100.0, "EEE": 105.0}
        s = score(alloc, self.ENTRY, exit_, spy_entry=500.0, spy_exit=505.0)
        # 5000*10% - 3000*10% = +$200 on $10,000
        self.assertAlmostEqual(s["raw"], 0.02)
        self.assertAlmostEqual(s["vs_spy"], 0.02 - 0.01)
        # equal weight: (10 - 10 + 0 + 0 + 5) / 5 = 1%
        self.assertAlmostEqual(s["vs_equal"], 0.02 - 0.01)

    def test_all_cash_earns_nothing(self):
        alloc, _ = validate(None, HAND)
        exit_ = dict.fromkeys(HAND, 150.0)
        s = score(alloc, self.ENTRY, exit_, 500.0, 500.0)
        self.assertEqual(s["raw"], 0.0)
        self.assertAlmostEqual(s["vs_equal"], -0.5)

    def test_equal_weight_player_scores_zero_vs_equal(self):
        exit_ = {"AAA": 120.0, "BBB": 80.0, "CCC": 103.0, "DDD": 99.0, "EEE": 101.0}
        s = score(equal_weight(HAND), self.ENTRY, exit_, 500.0, 500.0)
        self.assertAlmostEqual(s["vs_equal"], 0.0)


if __name__ == "__main__":
    unittest.main()
