"""The evening job: score every locked hand whose holding window has closed.

    python3 -m arena.settle --dry-run   scores hands under dryrun/live/
    python3 -m arena.settle             scores official hands

A hand is scored once, after 6 pm New York time on its exit day, because the
price vendor publishes closes around 5:30 pm. The public result holds
returns only. The entry and exit prices behind them go under private/.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time as clock_time, timedelta
from pathlib import Path

from . import store
from .deal import ET
from .prices import BENCHMARK, TiingoPrices, holding_window
from .score import score
from .tradingdays import next_trading_day

SCORE_AFTER = clock_time(18, 0)
GRACE_DAYS = 3   # rule 12: trading days to wait for a missing price before the delisting rule applies


def _r(x: float) -> float:
    return round(x, 6)


def settle(root: Path, price_source, clock) -> list[dict]:
    """Score what can be scored. Returns one summary dict per hand looked at."""
    out = []
    hands = root / "hands"
    for folder in sorted(hands.iterdir()) if hands.exists() else []:
        hand_file, result_file = folder / "hand.json", folder / "result.json"
        if not hand_file.exists() or result_file.exists():
            continue
        record = store.read_json(hand_file)
        if record["status"] != "locked":
            continue
        day = record["hand_date"]
        hand_date = date.fromisoformat(day)
        spy = price_source.daily(BENCHMARK, hand_date, hand_date + timedelta(days=21))
        window = holding_window(spy, hand_date)
        now = clock()
        if not window or (now.date().isoformat(), now.time()) < (window[1], SCORE_AFTER):
            out.append({"hand_date": day, "status": "waiting"})
            continue
        entry_day, exit_day = window
        spy_by_day = {b["date"]: b for b in spy}
        bars = {t: {b["date"]: b for b in price_source.daily(t, entry_day, exit_day)}
                for t in record["hand"]}
        missing = [t for t in record["hand"] if not (entry_day in bars[t] and exit_day in bars[t])]
        if missing:
            # A missing price may only be late. Wait GRACE_DAYS trading days
            # before treating the stock as gone (rule 12).
            last_wait = date.fromisoformat(exit_day)
            for _ in range(GRACE_DAYS):
                last_wait = next_trading_day(last_wait)
            if (now.date().isoformat(), now.time()) < (last_wait.isoformat(), SCORE_AFTER):
                out.append({"hand_date": day, "status": "waiting",
                            "reason": f"no entry or exit price yet for {', '.join(missing)}"})
                continue
        entry, exit_, early_exit, no_entry = {}, {}, {}, []
        for t in record["hand"]:
            if entry_day not in bars[t]:
                entry[t] = exit_[t] = 1.0          # a return of zero for everyone
                no_entry.append(t)
                continue
            entry[t] = bars[t][entry_day]["adj_open"]
            last = exit_day if exit_day in bars[t] else max(d for d in bars[t] if d <= exit_day)
            exit_[t] = bars[t][last]["adj_close"]  # sold at its last close, then cash
            if last != exit_day:
                early_exit[t] = last
        spy_entry, spy_exit = spy_by_day[entry_day]["adj_open"], spy_by_day[exit_day]["adj_close"]
        scores, sat_out = {}, []
        for a in record["answers"]:
            if a["status"] != "answered":
                sat_out.append(a["player"])
                continue
            s = score(a["allocation"], entry, exit_, spy_entry, spy_exit)
            scores[a["player"]] = {**{k: _r(v) for k, v in s.items()}, "valid": a["valid"]}
        returns = {t: exit_[t] / entry[t] - 1 for t in record["hand"]}
        result = {
            "schema": 1, "hand_date": day, "status": "scored",
            "entry_date": entry_day, "exit_date": exit_day,
            "stock_returns": {t: _r(v) for t, v in returns.items()},
            "spy_return": _r(spy_exit / spy_entry - 1),
            "equal_weight_return": _r(sum(returns.values()) / len(returns)),
            "scores": scores, "sat_out": sat_out,
            **({"price_notes": {"early_exit": early_exit, "no_entry_price": no_entry}}
               if early_exit or no_entry else {}),
            "price_source": price_source.name,
            "scored_at": now.isoformat(timespec="seconds"),
        }
        store.write_new(root / "private" / "prices" / f"{day}.json", store.dumps({
            "hand_date": day, "entry_date": entry_day, "exit_date": exit_day,
            "entry_adj_open": {t: None if t in no_entry else v for t, v in entry.items()},
            "exit_adj_close": {t: None if t in no_entry else v for t, v in exit_.items()},
            BENCHMARK: {"entry_adj_open": spy_entry, "exit_adj_close": spy_exit}}))
        store.write_new(result_file, store.dumps(result))
        out.append(result)
    return out


def describe(result: dict) -> str:
    if result["status"] != "scored":
        return f"{result['hand_date']}: {result['status']}" + (
            f" ({result['reason']})" if result.get("reason") else "")
    lines = [f"{result['hand_date']}: scored, {result['entry_date']} open to "
             f"{result['exit_date']} close. SPY {result['spy_return']:+.2%}, "
             f"equal weight {result['equal_weight_return']:+.2%}"]
    lines.append("  " + "  ".join(f"{t} {r:+.2%}" for t, r in result["stock_returns"].items()))
    for player, s in result["scores"].items():
        lines.append(f"  {player:<18} raw {s['raw']:+.2%}   vs SPY {s['vs_spy']:+.2%}   "
                     f"vs equal weight {s['vs_equal']:+.2%}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score Arena hands whose five days are up.")
    ap.add_argument("--dry-run", action="store_true", help="score hands under dryrun/live/")
    args = ap.parse_args(argv)
    env = store.load_env()
    root = store.REPO / "dryrun" / "live" if args.dry_run else store.REPO
    try:
        source = TiingoPrices(env.get("TIINGO_API_KEY", ""))
    except ValueError as e:
        print(e)
        return 2
    results = settle(root, source, lambda: datetime.now(ET))
    print("\n".join(describe(r) for r in results) or "Nothing to score.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
