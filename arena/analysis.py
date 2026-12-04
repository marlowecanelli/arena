"""The pre-registered test, rules 25 to 29 of RULES.md. Frozen with the rules.

    python3 -m arena.analysis              official hands, the fixed window
    python3 -m arena.analysis --dry-run    practice hands under dryrun/live/, any dates

The main test runs once per lab slot held at hand 1. The outcome is d, the
slot holder's return minus the same five stocks held in equal parts. The
estimate is the plain mean of d. The standard error is Newey-West with 4 lags
and Bartlett weights, because each hand's window overlaps the next four
hands. The p-value is two-sided from the normal distribution, and Holm's
step-down method corrects across the slots. Standard library only, so anyone
can re-run it without installing anything.
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date, timedelta
from pathlib import Path

from . import store
from .deal import FIRST_OFFICIAL_HAND
from .tradingdays import previous_trading_day

NW_LAGS = 4
ALPHA = 0.05
MIN_HANDS = 30   # rule 27: fewer scored hands than this get no p-value


def window_end(hand_one: date) -> date:
    """Rule 25: the last trading day before the 52-week anniversary of hand 1."""
    return previous_trading_day(hand_one + timedelta(weeks=52))


def mean_test(xs: list[float], lags: int = NW_LAGS) -> dict:
    """Mean, Newey-West standard error with Bartlett weights, two-sided normal p."""
    n = len(xs)
    if n < MIN_HANDS:
        return {"n": n, "mean": sum(xs) / n if xs else None, "se": None, "z": None, "p": None}
    m = sum(xs) / n
    e = [x - m for x in xs]
    s = sum(v * v for v in e) / n
    for j in range(1, min(lags, n - 1) + 1):
        gamma = sum(e[t] * e[t - j] for t in range(j, n)) / n
        s += 2 * (1 - j / (lags + 1)) * gamma
    se = math.sqrt(max(s, 0.0) / n)
    if se == 0:
        return {"n": n, "mean": m, "se": 0.0, "z": None, "p": None}
    z = m / se
    return {"n": n, "mean": m, "se": se, "z": z, "p": math.erfc(abs(z) / math.sqrt(2))}


def holm(pvalues: dict[str, float]) -> dict[str, float]:
    """Holm step-down adjusted p-values. A slot with no p-value counts as
    p = 1, so it still widens the correction for the others (rule 28)."""
    items = sorted(((1.0 if p is None else p, k) for k, p in pvalues.items()))
    m, out, running = len(items), {}, 0.0
    for i, (p, k) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out


def load(root: Path, start: date | None, end: date | None) -> list[dict]:
    """One row per scored hand in the window: the hand record and its result."""
    rows = []
    hands = root / "hands"
    for folder in sorted(hands.iterdir()) if hands.exists() else []:
        hand_f, result_f = folder / "hand.json", folder / "result.json"
        if not (hand_f.exists() and result_f.exists()):
            continue
        if (folder / "excluded.json").exists():   # rule 8: no timestamp before the lock
            continue
        day = date.fromisoformat(folder.name)
        if (start and day < start) or (end and day > end):
            continue
        rows.append({"day": day, "hand": store.read_json(hand_f), "result": store.read_json(result_f)})
    return rows


def excluded_days(root: Path, start: date | None, end: date | None) -> list[str]:
    """Hands in the window that rule 8 left out of the tests."""
    hands = root / "hands"
    days = []
    for folder in sorted(hands.iterdir()) if hands.exists() else []:
        if not (folder / "excluded.json").exists():
            continue
        day = date.fromisoformat(folder.name)
        if (start and day < start) or (end and day > end):
            continue
        days.append(folder.name)
    return days


def _holder_scores(row: dict, key: str, drop_invalid: bool = False) -> dict[str, float]:
    """slot -> the holder's score on this hand, for holders that were scored."""
    scores = row["result"]["scores"]
    out = {}
    for a in row["hand"]["answers"]:
        if a.get("kind") != "model" or a.get("role", "holder") != "holder":
            continue
        s = scores.get(a["player"])
        if s is None or (drop_invalid and not s.get("valid", True)):
            continue
        out[a.get("slot", a["player"])] = s[key]
    return out


def tested_slots(rows: list[dict]) -> list[str]:
    """Rule 26: slots held at hand 1, read from the first hand in the window."""
    if not rows:
        return []
    first = rows[0]["hand"]
    return sorted({a.get("slot", a["player"]) for a in first["answers"]
                   if a.get("kind") == "model" and a.get("role", "holder") == "holder"})


def analyze(rows: list[dict]) -> dict:
    slots = tested_slots(rows)
    series = {s: [] for s in slots}
    later = {}
    for row in rows:
        for slot, d in _holder_scores(row, "vs_equal").items():
            (series[slot] if slot in series else later.setdefault(slot, [])).append(d)
    main = {s: mean_test(xs) for s, xs in series.items()}
    adjusted = holm({s: r["p"] for s, r in main.items()})
    for s, r in main.items():
        r["p_holm"] = adjusted.get(s)
        r["verdict"] = ("too few hands" if r["p"] is None
                        else "beats the even split" if r["p_holm"] < ALPHA and r["mean"] > 0
                        else "loses to the even split" if r["p_holm"] < ALPHA
                        else "no difference found")

    pooled = []
    for row in rows:
        ds = [d for s, d in _holder_scores(row, "vs_equal").items() if s in series]
        if ds:
            pooled.append(sum(ds) / len(ds))

    def per_slot(key, keep=lambda row: True, lags=NW_LAGS, drop_invalid=False):
        out = {s: [] for s in slots}
        for row in rows:
            if keep(row):
                for s, v in _holder_scores(row, key, drop_invalid).items():
                    if s in out:
                        out[s].append(v)
        return {s: mean_test(xs, lags) for s, xs in out.items()}

    models = {}
    for row in rows:
        for a in row["hand"]["answers"]:
            s = row["result"]["scores"].get(a["player"])
            if a.get("kind") == "model" and s is not None:
                models.setdefault(a["player"], {"slot": a.get("slot", a["player"]), "d": []})["d"].append(s["vs_equal"])

    # An extra is an older model kept in its lab's slot (rule 18). On each hand
    # both were scored, the holder's d minus the extra's d says how much the
    # newer model gained on the same five stocks.
    pairs = {}
    for row in rows:
        held = _holder_scores(row, "vs_equal")
        for a in row["hand"]["answers"]:
            s = row["result"]["scores"].get(a["player"])
            slot = a.get("slot", a["player"])
            if a.get("kind") == "model" and a.get("role") == "extra" and s is not None and slot in held:
                pairs.setdefault(a["player"], {"slot": slot, "d": []})["d"].append(held[slot] - s["vs_equal"])

    return {
        "hands": len(rows),
        "first": rows[0]["day"].isoformat() if rows else None,
        "last": rows[-1]["day"].isoformat() if rows else None,
        "main": main,
        "secondary": {
            "pooled": mean_test(pooled),
            "vs_spy": per_slot("vs_spy"),
            "monday_only": per_slot("vs_equal", keep=lambda row: row["day"].weekday() == 0, lags=0),
            "invalid_dropped": per_slot("vs_equal", drop_invalid=True),
            "by_model": {pid: {"slot": m["slot"], **mean_test(m["d"])} for pid, m in models.items()},
            "slots_added_later": {s: mean_test(xs) for s, xs in later.items()},
            "holder_minus_extra": {pid: {"slot": m["slot"], **mean_test(m["d"])} for pid, m in pairs.items()},
        },
    }


def _fmt(r: dict) -> str:
    if r["mean"] is None:
        return "no hands"
    pct = lambda x: "    n/a" if x is None else f"{x:+.3%}"
    p = "n/a" if r["p"] is None else f"{r['p']:.3f}"
    return f"n {r['n']:>3}  mean {pct(r['mean'])}  se {pct(r['se'])[1:]}  p {p}"


def describe(out: dict) -> str:
    lines = [f"{out['hands']} scored hands, {out['first']} to {out['last']}", "",
             "Main test, d = slot holder minus the even split, Holm across slots:"]
    for s, r in out["main"].items():
        holm_p = "n/a" if r["p_holm"] is None else f"{r['p_holm']:.3f}"
        lines.append(f"  {s:<12} {_fmt(r)}  Holm p {holm_p}  {r['verdict']}")
    sec = out["secondary"]
    lines += ["", "Secondary, not corrected:", f"  pooled       {_fmt(sec['pooled'])}"]
    for name in ("vs_spy", "monday_only", "invalid_dropped"):
        lines.append(f"  {name}:")
        lines += [f"    {s:<12} {_fmt(r)}" for s, r in sec[name].items()]
    lines.append("  by model:")
    lines += [f"    {pid:<22} {_fmt(r)}" for pid, r in sec["by_model"].items()]
    if sec["slots_added_later"]:
        lines.append("  slots added after hand 1 (never in the main test):")
        lines += [f"    {s:<12} {_fmt(r)}" for s, r in sec["slots_added_later"].items()]
    if sec["holder_minus_extra"]:
        lines.append("  holder's d minus an extra's d, same hands (newer model against older):")
        lines += [f"    {pid:<22} {_fmt(r)}" for pid, r in sec["holder_minus_extra"].items()]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the pre-registered Arena test.")
    ap.add_argument("--dry-run", action="store_true", help="practice hands under dryrun/live/, no date window")
    args = ap.parse_args(argv)
    if args.dry_run:
        root, start, end = store.REPO / "dryrun" / "live", None, None
        print("PRACTICE HANDS. Not the pre-registered test.\n")
    else:
        root, start, end = store.REPO, FIRST_OFFICIAL_HAND, window_end(FIRST_OFFICIAL_HAND)
    rows = load(root, start, end)
    left_out = excluded_days(root, start, end)
    if left_out:
        print(f"Left out under rule 8 (no timestamp before the lock): {', '.join(left_out)}\n")
    print(describe(analyze(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
