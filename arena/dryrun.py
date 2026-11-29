"""One full hand with made-up data and the two baseline players.

    python3 -m arena.dryrun [--date YYYY-MM-DD]

Needs no API keys and no network. It runs the same deal and settle code as
the real thing, with a pretend clock: 8:00 am on the hand date for the
deal, 6:30 pm on the exit day for the scoring. Output goes to
dryrun/offline/, which is wiped at the start of each run.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date, datetime, time as clock_time
from pathlib import Path

from . import edgar, prices, store, universe
from .deal import ET, Sources, deal, describe as describe_hand
from .settle import describe as describe_result, settle
from .tradingdays import is_trading_day, next_trading_day, previous_trading_day

BASELINES = [{"id": "equal-weight", "kind": "baseline"}, {"id": "random-split", "kind": "baseline"}]


def run(root: Path, hand_date: date, prompt: str, rules_text: str = ""):
    """Deal, lock and score one synthetic hand. Returns (hand, result)."""
    morning = datetime.combine(hand_date, clock_time(8, 0), ET)
    sources = Sources(universe=universe.sample,
                      prices=prices.SamplePrices(today=previous_trading_day(hand_date)),
                      filings=edgar.SampleEdgar(today=hand_date), data="synthetic")
    hand = deal(root, lambda: sources, BASELINES, {}, lambda: morning, prompt, rules_text)
    exit_day = hand_date
    for _ in range(prices.HOLD_DAYS):
        exit_day = next_trading_day(exit_day)
    evening = datetime.combine(exit_day, clock_time(18, 30), ET)
    results = settle(root, prices.SamplePrices(today=exit_day), lambda: evening)
    return hand, next(r for r in results if r["hand_date"] == hand_date.isoformat())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Offline dry run with synthetic data.")
    ap.add_argument("--date", help="hand date, YYYY-MM-DD (default: the next trading day)")
    args = ap.parse_args(argv)
    hand_date = date.fromisoformat(args.date) if args.date else date.today()
    if not is_trading_day(hand_date):
        if args.date:
            print(f"{hand_date} is not a trading day.")
            return 2
        hand_date = next_trading_day(hand_date)
    root = store.REPO / "dryrun" / "offline"
    if root.exists():
        shutil.rmtree(root)
    hand, result = run(root, hand_date, (store.REPO / "prompt.txt").read_text(encoding="utf-8"),
                       (store.REPO / "RULES.md").read_text(encoding="utf-8"))
    print("SYNTHETIC DATA. None of these prices, companies or filings are real.\n")
    print(describe_hand(hand))
    print(describe_result(result))
    print(f"\nFiles: {root.relative_to(store.REPO)}/hands/{hand_date}/ and "
          f"{root.relative_to(store.REPO)}/private/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
