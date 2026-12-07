"""The scheduled job on GitHub Actions, and the checks anyone can run on its output.

    python3 -m arena.cloud deal          deal and lock today's hand, timestamp it, commit, push
    python3 -m arena.cloud settle        score hands whose five days are up, commit, push
    python3 -m arena.cloud verify        check every official hand's timestamp tokens (rule 8)
    python3 -m arena.cloud verify --practice    the same for practice hands
    python3 -m arena.cloud unseal FILE   decrypt a sealed archive into ./unsealed (needs ARENA_SEAL_KEY)

Before the first official hand, deal runs as a practice run under dryrun/live/.
Settle keeps scoring practice hands until none are left open.

Rule 8: right after a hand locks, the hand record's SHA-256 hash goes to two
RFC 3161 timestamp services, and their signed tokens are committed next to it
as hand.json.<service>.tsr. A hand whose earliest verified token is at or after
9:30 am Eastern, or that has none, gets an excluded.json and is left out of the
tests. The record holds hashes of the packet and of every raw reply, so the
token covers those files too.

The packet, the raw replies and the prices are never committed in the clear
(the price data's terms forbid publishing prices). With ARENA_SEAL_KEY set they
are committed encrypted under sealed/. Without it they exist only on the runner
and are gone when the job ends.

Commits and pushes happen only on GitHub Actions, or with --push.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from arena import deal, settle, site, store
from arena.deal import ET, FIRST_OFFICIAL_HAND, LOCK
from arena.net import NetError, _request

TSAS = {
    "digicert": "http://timestamp.digicert.com",
    "freetsa": "https://freetsa.org/tsr",
    "certum": "http://time.certum.pl",
}
# The first hand each service stamps. Certum came in by amendment A1 in RULES.md
# after FreeTSA refused to sign hand 1, so hands before December 8 have no Certum
# token and none is ever asked for. Certum was picked over others because its
# tokens verify with the LibreSSL that ships on Macs as well as with OpenSSL.
TSA_FROM = {"certum": "2026-12-08"}
# FreeTSA's root certificate is not in the usual system stores, so it is pinned:
# this is the SHA-256 fingerprint of the root inside FreeTSA's tokens on
# 2026-11-29. Anyone can compare it with the root FreeTSA publishes on freetsa.org.
PINNED_ROOTS = {"freetsa": "A6379E7CECC05FAA3CBF076013D745E327BBBAA38C0B9AF22469D4701D18AABC"}
SYSTEM_ROOTS = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem",
                "/etc/pki/tls/certs/ca-bundle.crt")
STAMP_TRIES = 3
STAMP_WAIT = 15        # seconds, times the try number
PUSH_TRIES = 5
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
SKIP_DIRS = {".git", "__pycache__"}


class CloudError(Exception):
    pass


# ---------- files ----------

def write_new_bytes(path: Path, data: bytes) -> None:
    """store.write_new for bytes: the file must not exist yet."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink()


def snapshot(root: Path) -> set[str]:
    """Every file under root, as a posix path relative to it."""
    out = set()
    if not root.exists():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            out.add((Path(dirpath) / name).relative_to(root).as_posix())
    return out


# ---------- timestamps (rule 8) ----------

def _openssl(*args: str, data: bytes | None = None, env: dict | None = None) -> bytes:
    try:
        r = subprocess.run(["openssl", *args], input=data, capture_output=True, env=env)
    except FileNotFoundError:
        raise CloudError("openssl is not installed") from None
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CloudError(f"openssl {' '.join(args[:2])} failed: {err[-1] if err else r.returncode}")
    return r.stdout


_MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
_STAMP_RE = re.compile(r"Time stamp:\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?\s+(\d{4})\s+GMT")


def parse_reply_text(text: str) -> datetime:
    """The signing time in `openssl ts -reply -text` output, in UTC. Fractions of
    a second are dropped, which never moves a time across the whole-second lock."""
    if not re.search(r"Status:\s+Granted", text):
        raise CloudError("the service did not grant the timestamp")
    m = _STAMP_RE.search(text)
    if not m:
        raise CloudError("no signing time in the reply")
    mon, day, hh, mm, ss, year = m.groups()
    return datetime(int(year), _MONTHS[mon], int(day), int(hh), int(mm), int(ss), tzinfo=timezone.utc)


def reply_time(tsr: Path) -> datetime:
    return parse_reply_text(_openssl("ts", "-reply", "-in", str(tsr), "-text").decode("utf-8", "replace"))


def system_roots() -> str | None:
    for p in (ssl.get_default_verify_paths().cafile, *SYSTEM_ROOTS):
        if p and Path(p).is_file():
            return p
    return None


def _token_certs(tsr: Path, work: Path) -> list[Path]:
    token = work / "token.der"
    _openssl("ts", "-reply", "-in", str(tsr), "-token_out", "-out", str(token))
    pem = _openssl("pkcs7", "-inform", "DER", "-in", str(token), "-print_certs").decode("ascii", "replace")
    blocks = re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, re.S)
    paths = []
    for i, block in enumerate(blocks):
        p = work / f"cert{i}.pem"
        p.write_text(block + "\n")
        paths.append(p)
    return paths


def _fingerprint(cert: Path) -> str:
    line = _openssl("x509", "-in", str(cert), "-noout", "-fingerprint", "-sha256").decode()
    return line.split("=", 1)[1].strip().replace(":", "").upper()


def verify_token(tsr: Path, data: Path, tsa: str) -> None:
    """Raise CloudError unless the token signs data's exact bytes and chains to a
    trusted root: the system store, or the pinned root for services not in it."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        certs = _token_certs(tsr, work)
        if not certs:
            raise CloudError(f"the {tsa} token carries no certificates")
        chain = work / "chain.pem"
        chain.write_text("".join(c.read_text() for c in certs))
        if tsa in PINNED_ROOTS:
            roots = [c for c in certs if _fingerprint(c) == PINNED_ROOTS[tsa]]
            if not roots:
                raise CloudError(f"the {tsa} token does not chain to the pinned root")
            cafile = str(roots[0])
        else:
            cafile = system_roots()
            if not cafile:
                raise CloudError("no system root certificates found")
        r = subprocess.run(["openssl", "ts", "-verify", "-in", str(tsr), "-data", str(data),
                            "-CAfile", cafile, "-untrusted", str(chain)],
                           capture_output=True, text=True)
        if "Verification: OK" not in r.stdout:
            tail = (r.stdout + r.stderr).strip().splitlines()
            raise CloudError(f"the {tsa} token did not verify: {tail[-1] if tail else r.returncode}")


def token_path(data: Path, tsa: str) -> Path:
    return data.with_name(f"{data.name}.{tsa}.tsr")


def request_token(data: Path, tsa: str, url: str, post=_request, tries: int = STAMP_TRIES,
                  wait: int = STAMP_WAIT, sleep=time.sleep) -> Path:
    """Ask one service to sign data's hash and save the granted token next to it."""
    query = _openssl("ts", "-query", "-data", str(data), "-sha256", "-cert")
    last = None
    for attempt in range(tries):
        try:
            reply = post(url, data=query, headers={"Content-Type": "application/timestamp-query"},
                         timeout=30)
            with tempfile.TemporaryDirectory() as tmp:
                probe = Path(tmp) / "reply.tsr"
                probe.write_bytes(reply)
                reply_time(probe)            # raises unless granted
            out = token_path(data, tsa)
            write_new_bytes(out, reply)
            return out
        except (NetError, CloudError) as e:
            last = e
            if attempt < tries - 1:
                sleep(wait * (attempt + 1))
    raise CloudError(f"{tsa}: {last}")


def check_token(tsr: Path, data: Path, tsa: str) -> dict:
    entry = {"time": None, "verified": False, "error": None}
    if not tsr.exists():
        entry["error"] = "no token"
        return entry
    try:
        entry["time"] = reply_time(tsr)
        verify_token(tsr, data, tsa)
        entry["verified"] = True
    except CloudError as e:
        entry["error"] = str(e)
    return entry


def services_for(day: str) -> dict:
    """The timestamp services rule 8 (with its amendments) uses for a hand dealt on day."""
    return {tsa: url for tsa, url in TSAS.items() if day >= TSA_FROM.get(tsa, "")}


def stamp_hand(path: Path, requester=request_token) -> dict:
    """tsa -> {time, verified, error} for a fresh hand record."""
    out = {}
    for tsa, url in services_for(store.read_json(path)["hand_date"]).items():
        try:
            tsr = requester(path, tsa, url)
        except CloudError as e:
            out[tsa] = {"time": None, "verified": False, "error": str(e)}
            continue
        out[tsa] = check_token(tsr, path, tsa)
    return out


def fill_missing(path: Path, now: datetime, requester=request_token) -> dict:
    """tsa -> {time, verified, error} for each service whose token is missing,
    asked again on a later run the same morning. Rule 8 goes by the earliest
    token that verifies, so a token signed before 9:30 am still counts; after
    9:30 nothing is asked, because a later token could not change the hand."""
    day = store.read_json(path)["hand_date"]
    if now >= lock_deadline(day):
        return {}
    out = {}
    for tsa, url in services_for(day).items():
        if token_path(path, tsa).exists():
            continue
        try:
            tsr = requester(path, tsa, url)
        except CloudError as e:
            out[tsa] = {"time": None, "verified": False, "error": str(e)}
            continue
        out[tsa] = check_token(tsr, path, tsa)
    return out


def lock_deadline(day: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), LOCK, tzinfo=ET)


def judge(day: str, stamps: dict) -> dict | None:
    """Rule 8. None when the earliest verified token is before 9:30 am Eastern
    on the hand's date. Otherwise the excluded.json record."""
    good = [s["time"] for s in stamps.values() if s["verified"] and s["time"]]
    deadline = lock_deadline(day)
    if good and min(good) < deadline:
        return None
    if good:
        reason = (f"the earliest verified timestamp, {min(good).astimezone(ET).isoformat()}, "
                  f"is not before the 9:30 am lock")
    else:
        reason = "no timestamp token verified"
    return {"schema": 1, "hand_date": day, "status": "excluded", "rule": 8, "reason": reason,
            "deadline": deadline.isoformat(),
            "tokens": {tsa: {"time": s["time"].isoformat() if s["time"] else None,
                             "verified": s["verified"], "error": s["error"]}
                       for tsa, s in stamps.items()}}


# ---------- sealing private files ----------

def _enc_env(key: str) -> dict:
    return {**os.environ, "ARENA_SEAL_KEY": key}


_ENC = ("enc", "-aes-256-cbc", "-pbkdf2", "-md", "sha256", "-pass", "env:ARENA_SEAL_KEY")


def seal(root: Path, rel_paths: list[str], dest: Path, key: str) -> Path:
    """Encrypt these files (paths relative to root) into one archive at dest."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in sorted(rel_paths):
            tar.add(str(root / rel), arcname=rel, recursive=False)
    write_new_bytes(dest, _openssl(*_ENC, "-salt", data=buf.getvalue(), env=_enc_env(key)))
    return dest


def unseal(path: Path, key: str, out_dir: Path) -> list[str]:
    raw = _openssl(*_ENC, "-d", "-in", str(path), env=_enc_env(key))
    names = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for m in tar.getmembers():
            p = Path(m.name)
            if not m.isfile() or p.is_absolute() or ".." in p.parts:
                raise CloudError(f"unsafe entry in the archive: {m.name}")
            target = out_dir / p
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())
            names.append(m.name)
    return names


# ---------- git ----------

def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise CloudError(f"git {args[0]} failed: {r.stderr.strip()[-300:]}")
    return r


def commit_and_push(repo: Path, paths: list[Path], message: str, tries: int = PUSH_TRIES,
                    sleep=time.sleep) -> str | None:
    """Commit what changed under these paths and push it. Returns a problem or None."""
    existing = [p.relative_to(repo).as_posix() for p in paths if p.exists()]
    if not existing:
        return None
    git(repo, "add", "-A", "--", *existing)
    if git(repo, "diff", "--cached", "--quiet", check=False).returncode == 0:
        print("Nothing new to commit.")
        return None
    git(repo, "-c", f"user.name={BOT[0]}", "-c", f"user.email={BOT[1]}", "commit", "-q", "-m", message)
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    for attempt in range(tries):
        if git(repo, "push", "-q", "origin", f"HEAD:{branch}", check=False).returncode == 0:
            print(f"Pushed to {branch}.")
            return None
        sleep(5 * (attempt + 1))
        if git(repo, "pull", "-q", "--rebase", "origin", branch, check=False).returncode != 0:
            git(repo, "rebase", "--abort", check=False)
    return f"push failed after {tries} tries; the commit is only on the runner"


def commit_message(step: str, today: date, practice: bool, env: dict) -> str:
    title = f"{'practice ' if practice else ''}{step} {today.isoformat()}"
    if env.get("GITHUB_RUN_ID"):
        url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env.get('GITHUB_REPOSITORY', '')}" \
              f"/actions/runs/{env['GITHUB_RUN_ID']}"
        return f"{title}\n\nRun: {url}"
    return title


# ---------- the job ----------

def is_practice(today: date) -> bool:
    return today < FIRST_OFFICIAL_HAND


def roots_for(step: str, repo: Path, today: date) -> list[tuple[Path, list[str]]]:
    """(root, arguments for the step) for each set of hands this run handles."""
    live = repo / "dryrun" / "live"
    if step == "deal":
        return [(live, ["--dry-run"])] if is_practice(today) else [(repo, [])]
    out = [(live, ["--dry-run"])] if (live / "hands").exists() else []
    if not is_practice(today):
        out.append((repo, []))
    return out


def _print_stamps(day: str, stamps: dict, note: str = "") -> None:
    for tsa, s in stamps.items():
        when = s["time"].astimezone(ET).strftime("%H:%M:%S ET") if s["time"] else "none"
        state = "verified" if s["verified"] else f"NOT VERIFIED ({s['error']})"
        print(f"  {day} {tsa:<9} timestamp {when}, {state}{note}")


def process(step: str, root: Path, argv: list[str], step_fn: Callable[[list[str]], int],
            key: str | None, official: bool, stamper: Callable[[Path], dict],
            now: datetime, filler: Callable[[Path, datetime], dict] = fill_missing
            ) -> tuple[list[str], list[str]]:
    """Run one step on one set of hands, then stamp and seal what it wrote.
    Returns (problems, warnings). A problem turns the run red. A warning is
    something to know that leaves the hand counting, such as one of the two
    timestamp services failing while the other's token verified."""
    label = "official" if official else "practice"
    before = snapshot(root)
    code = step_fn(argv)
    problems, warnings = [], []
    if code not in ((0, 1) if step == "deal" else (0,)):   # deal's 1 is "already dealt today"
        problems.append(f"{label} {step} exited with code {code}")
    new = sorted(snapshot(root) - before)

    for rel in new:
        if not (rel.startswith("hands/") and rel.endswith("/hand.json")):
            continue
        path = root / rel
        record = store.read_json(path)
        if record.get("status") != "locked":
            continue
        stamps = stamper(path)
        _print_stamps(record["hand_date"], stamps)
        verdict = judge(record["hand_date"], stamps)
        missed = [f"{record['hand_date']} {tsa}: {s['error']}" for tsa, s in stamps.items()
                  if not s["verified"]]
        if verdict:
            store.write_new(path.with_name("excluded.json"), store.dumps(verdict))
            problems += missed
            problems.append(f"{label} hand {record['hand_date']} is EXCLUDED: {verdict['reason']}")
        else:
            warnings += [f"{m} (the hand still counts: another token verified before 9:30; "
                         f"a later run this morning asks again)" for m in missed]

    # A later deal run the same morning (the backup timer, Hermes) finds the hand
    # already locked. It asks again any timestamp service that gave no token.
    today = now.astimezone(ET).date().isoformat()
    path = root / "hands" / today / "hand.json"
    if step == "deal" and f"hands/{today}/hand.json" not in new and path.exists() \
            and store.read_json(path).get("status") == "locked":
        filled = filler(path, now)
        if filled:
            _print_stamps(today, filled, " (asked again)")
            stamps = {tsa: check_token(token_path(path, tsa), path, tsa) for tsa in services_for(today)}
            excluded = path.with_name("excluded.json")
            if judge(today, stamps) is None and excluded.exists():
                excluded.unlink()   # rule 8: a verified token before 9:30 makes the hand count
                print(f"  {today}: a token from before 9:30 now verifies, so excluded.json was removed")
            for tsa, s in filled.items():
                if not s["verified"]:
                    warnings.append(f"{today} {tsa}, asked again: {s['error']}")

    private = [rel for rel in new if rel.startswith("private/")]
    if private and key:
        local = now.astimezone(ET)   # named by the Eastern date and time, like the hands
        dest = root / "sealed" / local.date().isoformat() / f"{step}-{local:%H%M%S}.tar.gz.enc"
        seal(root, private, dest, key)
        print(f"  sealed {len(private)} private files into {dest.relative_to(root).as_posix()}")
    elif private:
        msg = f"ARENA_SEAL_KEY is not set, so {len(private)} private {label} files were not kept"
        if official:
            problems.append(msg)
        else:
            print(f"  warning: {msg}")
    return problems, warnings


def run(step: str, repo: Path, today: date, step_fn: Callable[[list[str]], int], key: str | None,
        push: bool, env: dict, stamper: Callable[[Path], dict] = stamp_hand,
        now: datetime | None = None,
        filler: Callable[[Path, datetime], dict] = fill_missing) -> int:
    now = now or datetime.now(timezone.utc)
    problems, warnings, paths = [], [], []
    for root, argv in roots_for(step, repo, today):
        p, w = process(step, root, argv, step_fn, key, root == repo, stamper, now, filler)
        problems += p
        warnings += w
        paths += [root / "hands", root / "sealed"]
    try:   # the public page; a failure here must never keep a hand from being pushed
        site.write(repo)
        paths.append(repo / "docs")
    except Exception as e:
        print(f"  warning: the results page wasn't rebuilt ({type(e).__name__}: {e})")
    if push:
        problem = commit_and_push(repo, paths, commit_message(step, today, is_practice(today), env))
        if problem:
            problems.append(problem)
    else:
        print("Not on GitHub Actions, so nothing was committed. --push commits and pushes.")
    for w in warnings:
        print(f"WARNING: {w}")
        if env.get("GITHUB_ACTIONS"):
            print(f"::warning::{w}")   # a yellow note on the run page; the run stays green
    for p in problems:
        print(f"PROBLEM: {p}")
    return 1 if problems else 0


def verify_all(root: Path) -> int:
    """Check every locked hand's tokens, and that excluded.json is there exactly
    when rule 8 says it should be."""
    hands = root / "hands"
    checked = mismatches = 0
    for folder in sorted(hands.iterdir()) if hands.exists() else []:
        f = folder / "hand.json"
        if not f.exists() or store.read_json(f).get("status") != "locked":
            continue
        checked += 1
        stamps = {tsa: check_token(token_path(f, tsa), f, tsa) for tsa in services_for(folder.name)}
        should_exclude = judge(folder.name, stamps) is not None
        is_excluded = (folder / "excluded.json").exists()
        parts = []
        for tsa, s in stamps.items():
            when = s["time"].astimezone(ET).strftime("%H:%M:%S") if s["time"] else "-"
            parts.append(f"{tsa} {when} {'ok' if s['verified'] else s['error']}")
        verdict = "excluded" if is_excluded else "counts"
        if should_exclude != is_excluded:
            mismatches += 1
            verdict = f"MISMATCH: marked {verdict}, rule 8 says {'excluded' if should_exclude else 'counts'}"
        print(f"{folder.name}  {verdict:<9}  " + "; ".join(parts))
    print(f"\n{checked} locked hands checked, {mismatches} mismatches.")
    return 1 if mismatches else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run an Arena step on GitHub Actions, or check its output.")
    ap.add_argument("step", choices=["deal", "settle", "verify", "unseal"])
    ap.add_argument("file", nargs="?", help="unseal: the .tar.gz.enc archive")
    ap.add_argument("--out", default="unsealed", help="unseal: the folder to write into")
    ap.add_argument("--practice", action="store_true", help="verify: check dryrun/live/ instead")
    ap.add_argument("--push", action="store_true", help="commit and push even off GitHub Actions")
    args = ap.parse_args(argv)
    env = store.load_env()

    if args.step == "verify":
        return verify_all(store.REPO / "dryrun" / "live" if args.practice else store.REPO)
    if args.step == "unseal":
        if not args.file or not env.get("ARENA_SEAL_KEY"):
            print("unseal needs a file and ARENA_SEAL_KEY (in .env or the environment).")
            return 2
        for name in unseal(Path(args.file), env["ARENA_SEAL_KEY"], Path(args.out)):
            print(f"{args.out}/{name}")
        return 0

    step_fn = {"deal": deal.main, "settle": settle.main}[args.step]
    push = args.push or os.environ.get("GITHUB_ACTIONS") == "true"
    return run(args.step, store.REPO, datetime.now(ET).date(), step_fn,
               env.get("ARENA_SEAL_KEY") or None, push, env)


if __name__ == "__main__":
    sys.exit(main())
