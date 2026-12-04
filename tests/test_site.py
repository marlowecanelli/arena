import json
import shutil
import tempfile
import unittest
from pathlib import Path

from arena import site

REPO = Path(__file__).resolve().parent.parent
LIVE = REPO / "dryrun" / "live"


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        shutil.copytree(LIVE / "hands", self.repo / "dryrun" / "live" / "hands")

    def tearDown(self):
        self.tmp.cleanup()

    def page(self):
        return site.write(self.repo).read_text()

    def test_practice_only_page(self):
        html = self.page()
        self.assertIn("Run by Marlowe Canelli.", html)
        self.assertIn("No official hands yet. Hand 1 is Monday, December 7, 2026", html)
        self.assertEqual(html.count('<section class="hand">'), site.SHOWN)
        self.assertIn("Every practice hand", html)
        self.assertIn("Skipped: couldn&#x27;t reach data.sec.gov", html)
        self.assertNotIn("urlopen", html)
        self.assertTrue((self.repo / "docs" / ".nojekyll").exists())

    def test_same_files_same_page(self):
        self.assertEqual(self.page(), self.page())

    def test_official_hands_push_practice_into_a_table(self):
        day = self.repo / "hands" / "2026-12-07"
        day.mkdir(parents=True)
        for name in ("hand.json", "result.json"):
            record = json.loads((LIVE / "hands" / "2026-11-23" / name).read_text())
            record["hand_date"] = "2026-12-07"
            (day / name).write_text(json.dumps(record))
        html = self.page()
        self.assertNotIn("No official hands yet", html)
        self.assertIn("Hand of Mon Dec 7, 2026", html)
        self.assertIn("Standings over 1 scored hand<", html)
        self.assertIn("practice days, Thu Nov 12, 2026 to Fri Dec 4, 2026", html)
        self.assertEqual(html.count('<section class="hand">'), 1)   # practice hands are rows only

        (day / "excluded.json").write_text(json.dumps({"status": "excluded", "reason": "late"}))
        html = self.page()
        self.assertIn("official, excluded from the tests", html)
        self.assertNotIn("Standings over", html)   # the only scored hand doesn't count

    def test_reason(self):
        self.assertEqual(site.reason("NetError: URLError reaching https://data.sec.gov/api/x.json: <urlopen>"),
                         "couldn't reach data.sec.gov")
        self.assertEqual(site.reason(""), "no reason recorded")
        self.assertTrue(site.reason("x" * 300).endswith("..."))


if __name__ == "__main__":
    unittest.main()
