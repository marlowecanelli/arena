import json
import unittest
from datetime import date
from pathlib import Path

from arena import status

LIVE = Path(__file__).resolve().parent.parent / "dryrun" / "live" / "hands"


def repo(files: dict):
    """A fake public repo: path -> dict. Anything else is missing."""
    asked = []

    def fetch(path):
        asked.append(path)
        return files.get(path)
    fetch.asked = asked
    return fetch


def real(day, name):
    return json.loads((LIVE / day / name).read_text())


class MorningTests(unittest.TestCase):
    def test_closed_market_says_nothing(self):
        self.assertEqual(status.morning(date(2026, 12, 5), repo({})), "")

    def test_no_hand_is_loud(self):
        text = status.morning(date(2026, 12, 3), repo({}))
        self.assertIn("Arena practice hand, Thu Dec 3: NO HAND", text)

    def test_the_real_dec_2_hand(self):
        fetch = repo({"dryrun/live/hands/2026-12-02/hand.json": real("2026-12-02", "hand.json")})
        text = status.morning(date(2026, 12, 2), fetch)
        self.assertIn("locked at 6:08 am. 9 of 14 models answered.", text)
        self.assertIn("Sat out: gemini-3.6-flash, gemini-3.8-flash, qwen3.8-27b, mistral-large-4, ernie-5.5-flash.",
                      text)
        self.assertIn("scored as cash: command-a-plus.", text)
        self.assertNotIn("EXCLUDED", text)

    def test_skipped_and_excluded(self):
        skipped = {"status": "skipped", "reason": "the job started after the 9:30 am lock"}
        text = status.morning(date(2026, 11, 30), repo({"dryrun/live/hands/2026-11-30/hand.json": skipped}))
        self.assertIn("skipped. the job started after the 9:30 am lock.", text)
        hand = real("2026-12-02", "hand.json")
        text = status.morning(date(2026, 12, 2), repo({
            "dryrun/live/hands/2026-12-02/hand.json": hand,
            "dryrun/live/hands/2026-12-02/excluded.json": {"reason": "no timestamp token verified"}}))
        self.assertIn("EXCLUDED from the tests: no timestamp token verified.", text)

    def test_a_missing_timestamp_is_reported(self):
        fetch = repo({"dryrun/live/hands/2026-12-02/hand.json": real("2026-12-02", "hand.json")})
        have = {"dryrun/live/hands/2026-12-02/hand.json.digicert.tsr"}
        text = status.morning(date(2026, 12, 2), fetch, exists=lambda path: path in have)
        self.assertIn("No FreeTSA timestamp. Another one verified before 9:30, so the hand counts.", text)
        both = have | {"dryrun/live/hands/2026-12-02/hand.json.freetsa.tsr"}
        text = status.morning(date(2026, 12, 2), fetch, exists=lambda path: path in both)
        self.assertNotIn("timestamp", text)

    def test_certum_is_expected_from_december_8(self):
        hand = real("2026-12-02", "hand.json")
        fetch = repo({"hands/2026-12-08/hand.json": hand})
        two = {"hands/2026-12-08/hand.json.digicert.tsr", "hands/2026-12-08/hand.json.freetsa.tsr"}
        text = status.morning(date(2026, 12, 8), fetch, exists=lambda path: path in two)
        self.assertIn("No Certum timestamp.", text)

    def test_official_hands_are_read_from_hands(self):
        fetch = repo({})
        text = status.morning(date(2026, 12, 7), fetch)
        self.assertEqual(fetch.asked, ["hands/2026-12-07/hand.json"])
        self.assertIn("Arena hand, Mon Dec 7: NO HAND", text)


class EveningTests(unittest.TestCase):
    def test_the_real_nov_23_score_lands_on_nov_30(self):
        fetch = repo({"dryrun/live/hands/2026-11-23/result.json": real("2026-11-23", "result.json")})
        lines = status.evening(date(2026, 11, 30), fetch).splitlines()
        self.assertIn("Mon Nov 23, scored. The equal split made +1.45%.", lines[0])
        self.assertEqual(lines[1].split(), ["random-split", "+1.47%"])
        self.assertNotIn("equal-weight", "\n".join(lines[1:]))

    def test_locked_but_unscored_is_loud(self):
        fetch = repo({"dryrun/live/hands/2026-12-02/hand.json": {"status": "locked"}})
        self.assertIn("wasn't scored", status.evening(date(2026, 12, 8), fetch))

    def test_no_hand_that_day_says_nothing(self):
        self.assertEqual(status.evening(date(2026, 12, 7), repo({})), "")


if __name__ == "__main__":
    unittest.main()
