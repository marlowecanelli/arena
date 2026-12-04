import math
import unittest
from datetime import date, timedelta

from arena import analysis


def brute_nw(xs, lags):
    """Same estimator written a second way: a double sum over all pairs."""
    n = len(xs)
    m = sum(xs) / n
    e = [x - m for x in xs]
    w = lambda j: 1.0 if j == 0 else (1 - j / (lags + 1) if j <= lags else 0.0)
    s = sum(w(abs(t - u)) * e[t] * e[u] for t in range(n) for u in range(n)) / n
    return math.sqrt(s / n)


class StatsTests(unittest.TestCase):
    def test_newey_west_matches_a_second_implementation(self):
        xs = [0.012, -0.004, 0.007, 0.001, -0.009, 0.015, 0.003, -0.002, 0.006, -0.011, 0.004] * 3
        for lags in (0, 1, 4):
            self.assertAlmostEqual(analysis.mean_test(xs, lags)["se"], brute_nw(xs, lags), places=12)

    def test_p_value_is_two_sided_normal(self):
        r = analysis.mean_test([0.01, 0.03, 0.02, 0.04, 0.0] * 6, lags=0)
        self.assertAlmostEqual(r["p"], 2 * (1 - 0.5 * (1 + math.erf(abs(r["z"]) / math.sqrt(2)))), places=12)

    def test_holm(self):
        got = analysis.holm({"a": 0.01, "b": 0.04, "c": 0.03})
        self.assertAlmostEqual(got["a"], 0.03)
        self.assertAlmostEqual(got["c"], 0.06)
        self.assertAlmostEqual(got["b"], 0.06)   # never below the step before it
        got = analysis.holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})   # d still counts
        self.assertAlmostEqual(got["a"], 0.04)
        self.assertEqual(got["d"], 1.0)

    def test_too_few_hands_get_no_p_value(self):
        self.assertIsNone(analysis.mean_test([0.01] * (analysis.MIN_HANDS - 1))["p"])

    def test_window_end_is_the_friday_before_the_anniversary(self):
        self.assertEqual(analysis.window_end(date(2026, 12, 7)), date(2027, 12, 3))


def row(day, scores, answers):
    return {"day": day, "hand": {"answers": answers},
            "result": {"scores": {p: {"vs_equal": d, "vs_spy": d + 0.001, "valid": v}
                                  for p, (d, v) in scores.items()}}}


class AnalyzeTests(unittest.TestCase):
    def test_extras_and_slotless_candidates_stay_out_of_the_tests(self):
        base = date(2026, 12, 7)
        rows = []
        for i in range(36):
            answers = [{"player": "equal-weight", "kind": "baseline"},
                       {"player": "new", "kind": "model", "slot": "glm", "role": "holder"},
                       {"player": "old", "kind": "model", "slot": "glm", "role": "extra"},
                       {"player": "q", "kind": "model", "slot": "qwen", "role": "candidate"}]
            scores = {"equal-weight": (0.0, True), "new": (0.004 * (i % 2), True), "q": (0.03, True)}
            if i != 5:   # the extra sits one hand out
                scores["old"] = (0.001, True)
            rows.append(row(base + timedelta(days=i), scores, answers))
        out = analysis.analyze(rows)
        self.assertEqual(sorted(out["main"]), ["glm"])
        self.assertNotIn("qwen", out["secondary"]["slots_added_later"])
        pair = out["secondary"]["holder_minus_extra"]["old"]
        self.assertEqual((pair["slot"], pair["n"]), ("glm", 35))
        diffs = [0.004 * (i % 2) - 0.001 for i in range(36) if i != 5]
        self.assertAlmostEqual(pair["mean"], sum(diffs) / 35)
        self.assertIn("newer model against older", analysis.describe(out))

    def test_slots_candidates_and_late_slots(self):
        base = date(2026, 12, 7)
        rows = []
        for i in range(36):
            day = base + timedelta(days=i)
            answers = [{"player": "equal-weight", "kind": "baseline"},
                       {"player": "g1", "kind": "model", "slot": "gemini", "role": "holder"},
                       {"player": "g2", "kind": "model", "slot": "gemini", "role": "candidate"},
                       {"player": "n1", "kind": "model", "slot": "nemotron", "role": "holder"}]
            scores = {"equal-weight": (0.0, True), "g1": (0.002 * (i % 3), True),
                      "g2": (0.05, True), "n1": (-0.001 * (i % 2), i != 3)}
            if i >= 30:   # a slot that joins after hand 1
                answers.append({"player": "k1", "kind": "model", "slot": "kimi", "role": "holder"})
                scores["k1"] = (0.01, True)
            rows.append(row(day, scores, answers))
        out = analysis.analyze(rows)
        self.assertEqual(sorted(out["main"]), ["gemini", "nemotron"])
        g1 = [0.002 * (i % 3) for i in range(36)]
        self.assertAlmostEqual(out["main"]["gemini"]["mean"], sum(g1) / 36)    # the candidate's 0.05 never counts
        self.assertEqual(out["secondary"]["slots_added_later"]["kimi"]["n"], 6)
        self.assertEqual(out["secondary"]["invalid_dropped"]["nemotron"]["n"], 35)
        self.assertEqual(out["main"]["nemotron"]["n"], 36)
        self.assertEqual(out["secondary"]["monday_only"]["gemini"]["n"], 6)    # Dec 7 through Jan 11
        self.assertAlmostEqual(out["secondary"]["by_model"]["g2"]["mean"], 0.05)
        pooled = [(g + n) / 2 for g, n in zip(g1, [-0.001 * (i % 2) for i in range(36)])]
        self.assertAlmostEqual(out["secondary"]["pooled"]["mean"], sum(pooled) / 36)
        self.assertIsNotNone(out["main"]["gemini"]["p"])
        self.assertIn(out["main"]["gemini"]["verdict"],
                      {"beats the even split", "loses to the even split", "no difference found"})
        self.assertTrue(analysis.describe(out))


class ExcludedTests(unittest.TestCase):
    def test_rule_8_exclusions_are_left_out_and_listed(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for day in ("2026-12-07", "2026-12-08"):
                folder = root / "hands" / day
                folder.mkdir(parents=True)
                (folder / "hand.json").write_text(json.dumps({"hand_date": day}))
                (folder / "result.json").write_text(json.dumps({"scores": {}}))
            (root / "hands" / "2026-12-08" / "excluded.json").write_text("{}")
            rows = analysis.load(root, None, None)
            self.assertEqual([r["day"] for r in rows], [date(2026, 12, 7)])
            self.assertEqual(analysis.excluded_days(root, None, None), ["2026-12-08"])


if __name__ == "__main__":
    unittest.main()
