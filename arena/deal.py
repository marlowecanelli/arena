"""The morning job: draw the hand, build the packet, collect answers, lock.

    python3 -m arena.deal --dry-run     private practice run, writes under dryrun/live/
    python3 -m arena.deal               an official hand, writes under hands/ and private/

The hand is always today's, in New York time. There is no way to deal for a
past date, and an existing hand is never dealt again. A morning that fails
for any reason is written down as skipped (rule 14).

"Locked" here means the answers were written to disk before 9:30. The public
proof is the git commit and timestamp that the scheduled job will add later;
this script does not commit anything.
"""

from __future__ import annotations

import argparse
import functools
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from . import edgar, models, packet, prices, store, universe
from .draw import draw_hand, equal_weight, random_split
from .tradingdays import is_trading_day, trading_days_between

ET = ZoneInfo("America/New_York")
LOCK = clock_time(9, 30)
LAST_CALL = clock_time(9, 25)   # no model is asked after this
FIRST_OFFICIAL_HAND = date(2026, 12, 7)
PROMOTION_STREAK = 5            # rule 19: valid answers in a row before a candidate takes the slot


@dataclass
class Sources:
    universe: Callable[[], dict]
    prices: object
    filings: object
    data: str   # "live" or "synthetic"


class AlreadyDealt(Exception):
    pass


def live_sources(env: dict) -> Sources:
    return Sources(universe=universe.fetch,
                   prices=prices.TiingoPrices(env.get("TIINGO_API_KEY", "")),
                   filings=edgar.Edgar(env.get("SEC_CONTACT_EMAIL", "")),
                   data="live")


def load_players(path: Path) -> list[dict]:
    return [p for p in store.read_json(path)["players"] if p.get("enabled")]


def hand_path(root: Path, day: str) -> Path:
    return root / "hands" / day / "hand.json"


def _skip(root: Path, day: str, reason: str, now: datetime) -> dict:
    record = {"schema": 1, "hand_date": day, "status": "skipped", "reason": reason,
              "logged_at": now.isoformat(timespec="seconds")}
    store.write_new(hand_path(root, day), store.dumps(record))
    return record


def log_missed_days(root: Path, today: date, now: datetime) -> list[str]:
    """Write a skipped record for each trading day since the last hand that
    has none. This only records that the job never ran; it plays nothing."""
    hands = root / "hands"
    known = sorted(p.name for p in hands.iterdir() if p.is_dir()) if hands.exists() else []
    if not known:
        return []
    missed = []
    for d in trading_days_between(date.fromisoformat(known[-1]), today):
        day = d.isoformat()
        if d < today and not hand_path(root, day).exists():
            _skip(root, day, "the pipeline did not run that morning", now)
            missed.append(day)
    return missed


def _locked_records(root: Path, before: date) -> list[dict]:
    hands = root / "hands"
    out = []
    for folder in sorted(hands.iterdir()) if hands.exists() else []:
        f = folder / "hand.json"
        if folder.name < before.isoformat() and f.exists():
            record = store.read_json(f)
            if record.get("status") == "locked":
                out.append(record)
    return out


def _valid_answer(record: dict, player_id: str) -> bool:
    return any(a["player"] == player_id and a.get("status") == "answered" and a.get("valid")
               for a in record.get("answers", []))


def assign_roles(root: Path, players: list[dict], today: date):
    """Each model's role for today under rules 18 to 20: "holder", "candidate",
    "extra" (dealt and scored under its own name, outside every test, never
    promoted) or "former" (stopped playing). Roles start from players.json,
    carry over from the latest locked hand, and change only when a candidate
    has given a valid answer on PROMOTION_STREAK locked hands in a row."""
    models_ = [p for p in players if p["kind"] == "model"]
    roles = {p["id"]: p.get("role", "holder") for p in models_}
    slot = {p["id"]: p.get("slot", p["id"]) for p in models_}
    locked = _locked_records(root, today)
    if locked:
        for pid, role in (locked[-1].get("roles") or {}).items():
            if pid in roles:
                roles[pid] = role
    recent = locked[-PROMOTION_STREAK:]
    promotions, moved = [], set()
    for p in models_:
        pid = p["id"]
        if roles[pid] != "candidate" or slot[pid] in moved or len(recent) < PROMOTION_STREAK:
            continue
        if all(_valid_answer(r, pid) for r in recent):
            old = [q for q in roles if slot[q] == slot[pid] and roles[q] == "holder"]
            for q in old:
                roles[q] = "former"
            roles[pid] = "holder"
            moved.add(slot[pid])
            promotions.append({"slot": slot[pid], "new_holder": pid, "old_holder": old,
                               "streak_from": recent[0]["hand_date"]})
    return roles, promotions


def _baseline(player_id: str, hand: list[str], day: str, seed_value: float) -> dict:
    if player_id == "equal-weight":
        return equal_weight(hand)
    if player_id == "random-split":
        return random_split(hand, day, seed_value)
    raise ValueError(f"unknown baseline player {player_id!r}")


def _play(today: date, sources: Sources, players, env, clock, prompt, rules_text, call, roles):
    day = today.isoformat()
    listing = sources.universe()
    companies = {c["ticker"]: c for c in listing["companies"]}
    seed = prices.seed_close(sources.prices, today)
    hand = draw_hand(day, seed["value"], list(companies))
    reports, bars = packet.gather(today, hand, companies, sources.prices, sources.filings)
    text = packet.build_packet(day, hand, companies, reports, bars)
    message = models.build_message(prompt, text)

    playing = [p for p in players if p["kind"] == "baseline" or roles.get(p["id"]) != "former"]
    asked = [p for p in playing if p["kind"] == "model"]
    replies = {}
    if asked and clock().time() < LAST_CALL:
        # Every model is asked at once, so one slow model can't eat another's
        # retry time. Answers are still listed in players.json order.
        with ThreadPoolExecutor(max_workers=len(asked)) as pool:
            futures = {p["id"]: pool.submit(call, p, message, env) for p in asked}
            replies = {pid: f.result() for pid, f in futures.items()}

    answers, raw = [], {}
    for p in playing:
        if p["kind"] == "baseline":
            answers.append({"player": p["id"], "kind": "baseline", "status": "answered",
                            "valid": True, "allocation": _baseline(p["id"], hand, day, seed["value"])})
            continue
        entry = {"player": p["id"], "kind": "model", "slot": p.get("slot", p["id"]),
                 "role": roles.get(p["id"], "holder")}
        if p["id"] not in replies:
            entry.update(status="no_answer", error="ran out of time before the lock",
                         model={"provider": p.get("provider"), "requested": p.get("model")})
            answers.append(entry)
            continue
        reply = replies[p["id"]]
        entry.update(status=reply["status"], error=reply["error"],
                     model={k: reply[k] for k in ("provider", "requested", "version", "served_by",
                                                  "response_id", "usage", "attempts")},
                     failed_tries=reply.get("failed_tries", []))
        if reply["status"] == "answered":
            entry.update(models.parse_answer(reply["text"], hand))
            entry["raw_sha256"] = models.sha256(reply["text"])
            raw[p["id"]] = reply["text"]
        answers.append(entry)

    record = {
        "schema": 1, "hand_date": day, "status": "locked", "data": sources.data,
        "seed": seed,
        "universe": {"source": listing["source"], "revision": listing["revision"],
                     "count": len(companies), "tickers": sorted(companies)},
        "hand": hand,
        "companies": {t: {"name": companies[t]["name"], "sector": companies[t]["sector"]}
                      for t in hand},
        "sources": {"prices": sources.prices.name, "filings": sources.filings.name},
        "prompt_sha256": models.sha256(prompt),
        "packet_sha256": models.sha256(text),
        "message_sha256": models.sha256(message),
        "rules_sha256": models.sha256(rules_text),
        "packet_size": packet.size(text),
        "packet_notes": [f"{t} {f['accession']}: {f['excerpt_error']}"
                         for t in hand for f in reports[t]["filings"] if f.get("excerpt_error")],
        "answers": answers,
        "roles": roles,
    }
    return record, text, raw


def deal(root: Path, make_sources: Callable[[], Sources], players: list[dict], env: dict,
         clock: Callable[[], datetime], prompt: str, rules_text: str = "",
         call=None, extra: dict | None = None):
    """Deal and lock today's hand. Returns the record written, or None on a
    day the market is closed."""
    now = clock()
    today, day = now.date(), now.date().isoformat()
    if not is_trading_day(today):
        return None
    log_missed_days(root, today, now)
    if hand_path(root, day).exists():
        raise AlreadyDealt(f"{day} already has a hand record; it is never dealt twice")
    if now.time() >= LOCK:
        return _skip(root, day, "the job started after the 9:30 am lock", now)
    if call is None:   # the real thing: rule 7's spaced tries, none after the last call
        call = functools.partial(models.call_model, waits=models.SPACED_WAITS,
                                 may_retry=lambda: clock().time() < LAST_CALL)
    try:
        roles, promotions = assign_roles(root, players, today)
        record, text, raw = _play(today, make_sources(), players, env, clock, prompt,
                                  rules_text, call, roles)
        record["promotions"] = promotions
    except Exception as e:  # any failure at all makes this a skipped morning
        return _skip(root, day, f"{type(e).__name__}: {e}", clock())
    locked = clock()
    if locked.date() != today or locked.time() >= LOCK:
        return _skip(root, day, "answers were not in before the 9:30 am lock", locked)
    record.update(extra or {})
    record["dealt_at"] = now.isoformat(timespec="seconds")
    record["locked_at"] = locked.isoformat(timespec="seconds")
    store.write_new(root / "private" / "packets" / f"{day}.txt", text)
    for player_id, reply in raw.items():
        store.write_new(root / "private" / "raw" / day / f"{player_id}.txt", reply)
    store.write_new(hand_path(root, day), store.dumps(record))
    return record


def describe(record) -> str:
    if record is None:
        return "The market is closed today. No hand."
    if record["status"] == "skipped":
        return f"{record['hand_date']}: SKIPPED. {record['reason']}"
    lines = [f"{record['hand_date']}: locked at {record['locked_at'][11:19]} ET, "
             f"hand {' '.join(record['hand'])}, seed {record['seed']['value']} "
             f"({record['seed']['close_date']}), packet {record['packet_size']['chars']:,} chars"]
    for a in record["answers"]:
        if a["status"] != "answered":
            lines.append(f"  {a['player']:<18} sat out: {a['error']}")
            continue
        alloc = "  ".join(f"{k} {v:,.0f}" for k, v in a["allocation"].items())
        tag = f" ({a['role']})" if a.get("role") in ("candidate", "extra") else ""
        lines.append(f"  {a['player'] + tag:<30} {'' if a['valid'] else 'INVALID, all cash  '}{alloc}")
    for move in record.get("promotions") or []:
        lines.append(f"  slot {move['slot']}: {move['new_holder']} takes over from "
                     f"{', '.join(move['old_holder']) or 'nobody'}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deal and lock today's Arena hand.")
    ap.add_argument("--dry-run", action="store_true",
                    help="practice run with live data, written under dryrun/live/")
    args = ap.parse_args(argv)
    env = store.load_env()
    now = datetime.now(ET)
    if not args.dry_run and now.date() < FIRST_OFFICIAL_HAND:
        print(f"Official hands start {FIRST_OFFICIAL_HAND}. Use --dry-run until then.")
        return 2
    root = store.REPO / "dryrun" / "live" if args.dry_run else store.REPO
    try:
        record = deal(root, lambda: live_sources(env), load_players(store.REPO / "players.json"),
                      env, lambda: datetime.now(ET),
                      (store.REPO / "prompt.txt").read_text(encoding="utf-8"),
                      (store.REPO / "RULES.md").read_text(encoding="utf-8"))
    except AlreadyDealt as e:
        print(e)
        return 1
    print(describe(record))
    return 0


if __name__ == "__main__":
    sys.exit(main())
