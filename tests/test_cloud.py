import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from arena import cloud, store

FIXTURES = Path(__file__).parent / "fixtures" / "tsa"
REPO_GITIGNORE = Path(__file__).resolve().parent.parent / ".gitignore"
HAND_1 = Path(__file__).resolve().parent.parent / "hands" / "2026-12-07"   # the first official hand
HAS_OPENSSL = shutil.which("openssl") is not None
HAS_GIT = shutil.which("git") is not None

REPLY_TEXT = """Status info:
Status: Granted.
Status description: unspecified
Failure info: unspecified

TST info:
Version: 1
Policy OID: 2.16.840.1.114412.7.1
Hash Algorithm: sha256
Serial number: 0x1234
Time stamp: Dec  7 14:29:59.871 2026 GMT
Accuracy: unspecified
"""


def stamp(when, verified=True, error=None):
    return {"time": when, "verified": verified, "error": error}


class ParseTests(unittest.TestCase):
    def test_reads_the_signing_time_with_padding_and_fraction(self):
        self.assertEqual(cloud.parse_reply_text(REPLY_TEXT),
                         datetime(2026, 12, 7, 14, 29, 59, tzinfo=timezone.utc))

    def test_refuses_a_reply_that_was_not_granted(self):
        with self.assertRaises(cloud.CloudError):
            cloud.parse_reply_text(REPLY_TEXT.replace("Granted.", "Rejection."))


class JudgeTests(unittest.TestCase):
    def test_deadline_is_930_eastern_in_winter_and_summer(self):
        self.assertEqual(cloud.lock_deadline("2026-12-07").astimezone(timezone.utc).hour, 14)
        self.assertEqual(cloud.lock_deadline("2027-07-06").astimezone(timezone.utc).hour, 13)

    def test_one_early_verified_token_is_enough(self):
        early = datetime(2026, 12, 7, 14, 29, 59, tzinfo=timezone.utc)
        self.assertIsNone(cloud.judge("2026-12-07", {"a": stamp(early), "b": stamp(None, False, "down")}))

    def test_a_token_at_930_exactly_is_late(self):
        on_time = datetime(2026, 12, 7, 14, 30, 0, tzinfo=timezone.utc)
        verdict = cloud.judge("2026-12-07", {"a": stamp(on_time)})
        self.assertEqual(verdict["status"], "excluded")

    def test_an_early_token_that_did_not_verify_does_not_count(self):
        early = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        late = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
        verdict = cloud.judge("2026-12-07", {"a": stamp(early, False, "bad signature"), "b": stamp(late)})
        self.assertIn("not before", verdict["reason"])

    def test_no_tokens_at_all(self):
        verdict = cloud.judge("2026-12-07", {"a": stamp(None, False, "no token")})
        self.assertEqual(verdict["reason"], "no timestamp token verified")


@unittest.skipUnless(HAS_OPENSSL, "needs openssl")
class TokenTests(unittest.TestCase):
    """Real tokens: DigiCert and FreeTSA requested on 2026-11-29, Certum on 2026-12-07."""

    SIGNED = {"digicert": date(2026, 11, 29), "freetsa": date(2026, 11, 29), "certum": date(2026, 12, 7)}

    def test_every_real_token_verifies(self):
        data = FIXTURES / "data.txt"
        self.assertEqual(set(cloud.TSAS), set(self.SIGNED))
        for tsa in cloud.TSAS:
            if tsa not in cloud.PINNED_ROOTS and not cloud.system_roots():
                continue
            entry = cloud.check_token(cloud.token_path(data, tsa), data, tsa)
            self.assertTrue(entry["verified"], f"{tsa}: {entry['error']}")
            self.assertEqual(entry["time"].date(), self.SIGNED[tsa])

    def test_a_token_does_not_verify_other_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "data.txt"
            other.write_text("hellp\n")
            for tsa in cloud.TSAS:
                with self.assertRaises(cloud.CloudError):
                    cloud.verify_token(cloud.token_path(FIXTURES / "data.txt", tsa), other, tsa)

    def test_a_wrong_pin_fails(self):
        old = cloud.PINNED_ROOTS["freetsa"]
        cloud.PINNED_ROOTS["freetsa"] = "00" * 32
        try:
            with self.assertRaises(cloud.CloudError):
                cloud.verify_token(FIXTURES / "data.txt.freetsa.tsr", FIXTURES / "data.txt", "freetsa")
        finally:
            cloud.PINNED_ROOTS["freetsa"] = old


@unittest.skipUnless(HAS_OPENSSL, "needs openssl")
class SealTests(unittest.TestCase):
    def test_round_trip_and_wrong_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private" / "raw" / "d").mkdir(parents=True)
            (root / "private" / "raw" / "d" / "p.txt").write_text("reply\n")
            (root / "private" / "packet.txt").write_text("packet\n")
            dest = cloud.seal(root, ["private/packet.txt", "private/raw/d/p.txt"],
                              root / "sealed" / "x.tar.gz.enc", "k" * 44)
            self.assertNotIn(b"reply", dest.read_bytes())
            names = cloud.unseal(dest, "k" * 44, root / "out")
            self.assertEqual(sorted(names), ["private/packet.txt", "private/raw/d/p.txt"])
            self.assertEqual((root / "out" / "private" / "raw" / "d" / "p.txt").read_text(), "reply\n")
            with self.assertRaises(cloud.CloudError):
                cloud.unseal(dest, "wrong", root / "out2")


class RootsTests(unittest.TestCase):
    def test_practice_until_the_first_official_hand(self):
        repo = Path("/r")
        self.assertEqual(cloud.roots_for("deal", repo, date(2026, 12, 4)), [(repo / "dryrun" / "live", ["--dry-run"])])
        self.assertEqual(cloud.roots_for("deal", repo, date(2026, 12, 7)), [(repo, [])])
        self.assertEqual(cloud.roots_for("settle", repo, date(2026, 12, 7)), [(repo, [])])


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


@unittest.skipUnless(HAS_OPENSSL and HAS_GIT, "needs openssl and git")
class RunTests(unittest.TestCase):
    """The whole job against a throwaway repo and remote, with a fake step and
    fake timestamps, so nothing touches the network."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.remote, self.repo = base / "remote.git", base / "repo"
        _git(base, "init", "-q", "--bare", str(self.remote))
        _git(base, "-c", "init.defaultBranch=main", "init", "-q", str(self.repo))
        shutil.copy(REPO_GITIGNORE, self.repo / ".gitignore")
        _git(self.repo, "add", ".gitignore")
        _git(self.repo, "commit", "-q", "-m", "start")
        _git(self.repo, "remote", "add", "origin", str(self.remote))
        _git(self.repo, "push", "-q", "-u", "origin", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def fake_deal(self, day):
        def step(argv):
            root = self.repo / "dryrun" / "live" if "--dry-run" in argv else self.repo
            store.write_new(root / "hands" / day / "hand.json",
                            store.dumps({"status": "locked", "hand_date": day}))
            store.write_new(root / "private" / "packets" / f"{day}.txt", "secret prices\n")
            store.write_new(root / "private" / "raw" / day / "m.txt", "secret reply\n")
            return 0
        return step

    def remote_files(self):
        out = subprocess.run(["git", "--git-dir", str(self.remote), "ls-tree", "-r", "--name-only", "main"],
                             capture_output=True, text=True, check=True).stdout
        return set(out.split())

    def test_practice_deal_is_stamped_sealed_and_pushed(self):
        early = lambda path: {"digicert": stamp(datetime(2026, 12, 3, 12, 10, tzinfo=timezone.utc))}
        now = datetime(2026, 12, 3, 12, 10, 5, tzinfo=timezone.utc)
        code = cloud.run("deal", self.repo, date(2026, 12, 3), self.fake_deal("2026-12-03"), "k" * 44,
                         push=True, env={}, stamper=early, now=now)
        self.assertEqual(code, 0)
        files = self.remote_files()
        self.assertIn("dryrun/live/hands/2026-12-03/hand.json", files)
        self.assertIn("dryrun/live/sealed/2026-12-03/deal-071005.tar.gz.enc", files)
        self.assertFalse([f for f in files if "private" in f])
        self.assertTrue((self.repo / "dryrun" / "live" / "private" / "packets" / "2026-12-03.txt").exists())

    def test_sealed_folder_uses_the_eastern_date(self):
        # 3:03 am UTC on Dec 4 is 10:03 pm Eastern on Dec 3
        early = lambda path: {"digicert": stamp(datetime(2026, 12, 3, 12, 10, tzinfo=timezone.utc))}
        now = datetime(2026, 12, 4, 3, 3, 41, tzinfo=timezone.utc)
        cloud.run("deal", self.repo, date(2026, 12, 3), self.fake_deal("2026-12-03"), "k" * 44,
                  push=True, env={}, stamper=early, now=now)
        self.assertIn("dryrun/live/sealed/2026-12-03/deal-220341.tar.gz.enc", self.remote_files())

    def test_results_page_is_rebuilt_and_pushed(self):
        store.write_new(self.repo / "dryrun" / "live" / "hands" / "2026-12-01" / "hand.json",
                        store.dumps({"status": "skipped", "hand_date": "2026-12-01", "reason": "a test"}))
        code = cloud.run("settle", self.repo, date(2026, 12, 3), lambda argv: 0, "k" * 44,
                         push=True, env={}, stamper=lambda p: self.fail("nothing to stamp"))
        self.assertEqual(code, 0)
        self.assertIn("docs/index.html", self.remote_files())
        self.assertIn("Skipped: a test", (self.repo / "docs" / "index.html").read_text())

    def test_late_official_hand_is_excluded_and_flagged(self):
        late = lambda path: {"digicert": stamp(datetime(2026, 12, 7, 14, 31, tzinfo=timezone.utc))}
        code = cloud.run("deal", self.repo, date(2026, 12, 7), self.fake_deal("2026-12-07"), None,
                         push=True, env={}, stamper=late)
        self.assertEqual(code, 1)   # excluded, and no seal key on an official run
        excluded = json.loads((self.repo / "hands" / "2026-12-07" / "excluded.json").read_text())
        self.assertEqual(excluded["status"], "excluded")
        self.assertIn("hands/2026-12-07/excluded.json", self.remote_files())

    def test_second_deal_of_the_day_is_quiet(self):
        code = cloud.run("deal", self.repo, date(2026, 12, 3), lambda argv: 1, "k" * 44,
                         push=True, env={}, stamper=lambda p: self.fail("nothing to stamp"),
                         filler=lambda p, now: self.fail("no hand to fill"))
        self.assertEqual(code, 0)

    def test_one_service_down_is_a_warning_when_the_hand_counts(self):
        # Hand 1, Dec 7 2026: FreeTSA answered "Error during serial number generation"
        half = lambda path: {"digicert": stamp(datetime(2026, 12, 7, 11, 32, 35, tzinfo=timezone.utc)),
                             "freetsa": stamp(None, False, "freetsa: the service did not grant the timestamp")}
        now = datetime(2026, 12, 7, 11, 32, 40, tzinfo=timezone.utc)
        code = cloud.run("deal", self.repo, date(2026, 12, 7), self.fake_deal("2026-12-07"), "k" * 44,
                         push=True, env={}, stamper=half, now=now, filler=lambda p, n: {})
        self.assertEqual(code, 0)
        self.assertFalse((self.repo / "hands" / "2026-12-07" / "excluded.json").exists())
        self.assertIn("hands/2026-12-07/hand.json", self.remote_files())

    def locked_hand(self, day):
        path = self.repo / "hands" / day / "hand.json"
        store.write_new(path, store.dumps({"status": "locked", "hand_date": day}))
        return path

    def test_a_later_run_asks_again_for_a_missing_token(self):
        path = self.locked_hand("2026-12-07")
        asked = []

        def filler(p, now):
            asked.append(p)
            cloud.token_path(p, "freetsa").write_bytes(b"token")
            return {"freetsa": stamp(datetime(2026, 12, 7, 12, 7, 30, tzinfo=timezone.utc))}

        now = datetime(2026, 12, 7, 12, 7, 20, tzinfo=timezone.utc)   # the 7:07 am backup run
        code = cloud.run("deal", self.repo, date(2026, 12, 7), lambda argv: 1, "k" * 44,
                         push=True, env={}, stamper=lambda p: self.fail("already stamped"),
                         now=now, filler=filler)
        self.assertEqual(code, 0)
        self.assertEqual(asked, [path])
        self.assertIn("hands/2026-12-07/hand.json.freetsa.tsr", self.remote_files())

    def test_a_service_still_down_on_the_later_run_stays_a_warning(self):
        self.locked_hand("2026-12-07")
        filler = lambda p, now: {"freetsa": stamp(None, False, "freetsa: the service did not grant the timestamp")}
        now = datetime(2026, 12, 7, 12, 7, 20, tzinfo=timezone.utc)
        code = cloud.run("deal", self.repo, date(2026, 12, 7), lambda argv: 1, "k" * 44,
                         push=True, env={}, stamper=lambda p: self.fail("already stamped"),
                         now=now, filler=filler)
        self.assertEqual(code, 0)


class ServicesTests(unittest.TestCase):
    """Amendment A1: Certum stamps hands dealt from December 8, 2026."""

    def test_certum_starts_on_december_8(self):
        self.assertEqual(list(cloud.services_for("2026-12-07")), ["digicert", "freetsa"])
        self.assertEqual(list(cloud.services_for("2026-12-08")), ["digicert", "freetsa", "certum"])
        self.assertEqual(list(cloud.services_for("2026-11-25")), ["digicert", "freetsa"])

    def test_stamp_hand_asks_the_services_for_the_hand_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            for day, want in (("2026-12-07", ["digicert", "freetsa"]),
                              ("2026-12-08", ["digicert", "freetsa", "certum"])):
                path = Path(tmp) / day / "hand.json"
                path.parent.mkdir()
                path.write_text(json.dumps({"status": "locked", "hand_date": day}))
                asked = []

                def requester(p, tsa, url):
                    asked.append(tsa)
                    raise cloud.CloudError(f"{tsa}: down")

                out = cloud.stamp_hand(path, requester)
                self.assertEqual(asked, want)
                self.assertEqual(list(out), want)

    @unittest.skipUnless(HAS_OPENSSL and cloud.system_roots() and HAND_1.exists(), "needs openssl and hand 1")
    def test_verify_does_not_want_a_certum_token_on_hand_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "hands" / "2026-12-07"
            folder.mkdir(parents=True)
            for name in ("hand.json", "hand.json.digicert.tsr"):
                shutil.copy(HAND_1 / name, folder / name)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cloud.verify_all(Path(tmp))
            self.assertEqual(code, 0)
            self.assertIn("2026-12-07  counts", out.getvalue())
            self.assertNotIn("certum", out.getvalue())


class FillMissingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hand.json"
        self.path.write_text(json.dumps({"status": "locked", "hand_date": "2026-12-07"}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_asks_only_the_services_with_no_token(self):
        cloud.token_path(self.path, "digicert").write_bytes(b"token")
        asked = []

        def requester(path, tsa, url):
            asked.append(tsa)
            raise cloud.CloudError(f"{tsa}: down")

        out = cloud.fill_missing(self.path, datetime(2026, 12, 7, 12, 7, tzinfo=timezone.utc), requester)
        self.assertEqual(asked, ["freetsa"])
        self.assertFalse(out["freetsa"]["verified"])

    def test_asks_certum_again_from_december_8(self):
        path = Path(self.tmp.name) / "dec8.json"
        path.write_text(json.dumps({"status": "locked", "hand_date": "2026-12-08"}))
        for tsa in ("digicert", "freetsa"):
            cloud.token_path(path, tsa).write_bytes(b"token")
        asked = []

        def requester(p, tsa, url):
            asked.append(tsa)
            raise cloud.CloudError(f"{tsa}: down")

        cloud.fill_missing(path, datetime(2026, 12, 8, 12, 7, tzinfo=timezone.utc), requester)
        self.assertEqual(asked, ["certum"])

    def test_asks_nothing_after_the_930_lock(self):
        now = datetime(2026, 12, 7, 14, 30, tzinfo=timezone.utc)   # 9:30 am Eastern
        out = cloud.fill_missing(self.path, now, lambda *a: self.fail("too late to ask"))
        self.assertEqual(out, {})


if __name__ == "__main__":
    unittest.main()
