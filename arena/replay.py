"""Practice only: deal a hand for a past date with live data, then score it.

    python3 -m arena.replay --date 2026-11-02 [--fresh]

This tests the live pipeline end to end in one sitting instead of waiting
five trading days. The packet is built from what existed before the hand
date (prices through the day before, filings dated before it), the models
are asked now, and the result is scored with the prices that followed.

A replay is NOT part of any record and never will be. The models answer
after the outcome already happened, the stock list is today's S&P 500, and
the clock times in the file are pretend (8:00 am on the hand date). Each
replay is written to its own folder, dryrun/replay/DATE/, and says so in
the record under "replay".
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date, datetime, time as clock_time
from pathlib import Path

from . import models, store
from .deal import ET, AlreadyDealt, Sources, deal, describe as describe_hand, live_sources, load_players
from .prices import TiingoPrices
from .settle import describe as describe_result, settle
from .tradingdays import is_trading_day

NOTE = ("Practice replay, not part of any record. Asked after the fact with live data as of "
        "the hand date; dealt_at and locked_at are pretend clock times.")


def run(root: Path, hand_date: date, make_sources, score_prices, players, env, prompt,
        rules_text, now: datetime, call=models.call_model):
    """Deal one past hand and score it if its five days are up.
    Returns (hand, result); result is None while the window is still open."""
    if not is_trading_day(hand_date):
        raise ValueError(f"{hand_date} is not a trading day")
    if hand_date >= now.date():
        raise ValueError("a replay is for a past date; today's hand is dealt by arena.deal")

    def sources() -> Sources:
        s = make_sources()
        s.data = f"live, replayed {now.date().isoformat()}"
        return s
    morning = datetime.combine(hand_date, clock_time(8, 0), ET)
    extra = {"replay": {"run_at": now.isoformat(timespec="seconds"), "note": NOTE}}
    hand = deal(root, sources, players, env, lambda: morning, prompt, rules_text,
                call=call, extra=extra)
    results = settle(root, score_prices, lambda: now) if hand["status"] == "locked" else []
    scored = [r for r in results if r.get("status") == "scored"]
    return hand, (scored[0] if scored else None), results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Practice replay of a past hand with live data.")
    ap.add_argument("--date", required=True, help="hand date, YYYY-MM-DD, before today")
    ap.add_argument("--fresh", action="store_true", help="delete this date's earlier replay first")
    args = ap.parse_args(argv)
    hand_date = date.fromisoformat(args.date)
    env = store.load_env()
    root = store.REPO / "dryrun" / "replay" / hand_date.isoformat()
    if args.fresh and root.exists():
        shutil.rmtree(root)
    try:
        hand, result, results = run(
            root, hand_date, lambda: live_sources(env), TiingoPrices(env.get("TIINGO_API_KEY", "")),
            load_players(store.REPO / "players.json"), env,
            (store.REPO / "prompt.txt").read_text(encoding="utf-8"),
            (store.REPO / "RULES.md").read_text(encoding="utf-8"), datetime.now(ET))
    except (ValueError, AlreadyDealt) as e:
        print(e)
        return 2
    print("PRACTICE REPLAY. Live data, asked after the fact. Not part of any record.\n")
    print(describe_hand(hand))
    for r in results:
        print(describe_result(r))
    print(f"\nFiles: {root.relative_to(store.REPO)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
