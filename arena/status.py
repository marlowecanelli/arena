"""One short message about the Arena, for Telegram. Hermes runs it on the Mac.

    python3 -m arena.status morning   after the 9:30 am lock: was today's hand dealt and locked?
    python3 -m arena.status evening   after the settle: scores for the hand whose five days ended today

It reads the public repo on GitHub, not this folder, so it reports what the
cloud job pushed. It prints nothing on a day the market is closed, and nothing
in the evening when no hand ended that day.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime

from . import net
from .cloud import services_for
from .deal import ET, FIRST_OFFICIAL_HAND
from .tradingdays import is_trading_day, previous_trading_day

RAW = "https://raw.githubusercontent.com/marlowecanelli/arena/main/"
ACTIONS = "https://github.com/marlowecanelli/arena/actions"
HOLD_DAYS = 4   # rule: in at the hand day's open, out at the close 4 trading days later


def folder(day: date) -> str:
    return "hands/" if day >= FIRST_OFFICIAL_HAND else "dryrun/live/hands/"


def fetch_json(path: str) -> dict | None:
    """A file from the public repo, or None if it isn't there."""
    try:
        return json.loads(net.get_text(RAW + path))
    except net.NetError as e:
        if e.status == 404:
            return None
        raise


def file_exists(path: str) -> bool | None:
    """Whether a file is in the public repo. None when GitHub couldn't say."""
    try:
        net.get(RAW + path, tries=1)
        return True
    except net.NetError as e:
        return False if e.status == 404 else None


TSA_NAMES = {"digicert": "DigiCert", "freetsa": "FreeTSA", "certum": "Certum"}


def _label(day: date) -> str:
    kind = "practice hand" if day < FIRST_OFFICIAL_HAND else "hand"
    return f"Arena {kind}, {day:%a %b} {day.day}"


def morning(today: date, fetch=fetch_json, exists=None) -> str:
    if not is_trading_day(today):
        return ""
    base = f"{folder(today)}{today.isoformat()}/"
    head = _label(today)
    hand = fetch(base + "hand.json")
    if hand is None:
        return f"{head}: NO HAND. Nothing was pushed for today. The log says why: {ACTIONS}"
    if hand.get("status") != "locked":
        return f"{head}: skipped. {hand.get('reason', 'No reason given')}."
    models = [a for a in hand.get("answers", []) if a.get("kind") == "model"]
    answered = [a for a in models if a.get("status") == "answered"]
    out = [a["player"] for a in models if a.get("status") != "answered"]
    invalid = [a["player"] for a in answered if not a.get("valid")]
    locked = datetime.fromisoformat(hand["locked_at"]).astimezone(ET)
    lines = [f"{head}: locked at {locked:%-I:%M} am. {len(answered)} of {len(models)} models answered."]
    if out:
        lines.append("Sat out: " + ", ".join(out) + ".")
    if invalid:
        lines.append("No usable answer, scored as cash: " + ", ".join(invalid) + ".")
    excluded = fetch(base + "excluded.json")
    if excluded is not None:
        lines.append(f"EXCLUDED from the tests: {excluded.get('reason', 'see excluded.json')}.")
    elif exists is not None:   # rule 8: one verified token before 9:30 is enough
        missing = [TSA_NAMES.get(tsa, tsa) for tsa in services_for(today.isoformat())
                   if exists(f"{base}hand.json.{tsa}.tsr") is False]
        if missing:
            lines.append(f"No {' or '.join(missing)} timestamp. "
                         "Another one verified before 9:30, so the hand counts.")
    return "\n".join(lines)


def evening(today: date, fetch=fetch_json) -> str:
    if not is_trading_day(today):
        return ""
    day = today
    for _ in range(HOLD_DAYS):
        day = previous_trading_day(day)
    base = f"{folder(day)}{day.isoformat()}/"
    result = fetch(base + "result.json")
    if result is None:
        hand = fetch(base + "hand.json")
        if hand is not None and hand.get("status") == "locked":
            return (f"{_label(day)}: its five days ended today but it wasn't scored. "
                    f"The log says why: {ACTIONS}")
        return ""
    lines = [f"{_label(day)}, scored. The equal split made {result['equal_weight_return']:+.2%}. "
             "Each player against it:"]
    scores = sorted(result.get("scores", {}).items(), key=lambda kv: -kv[1]["vs_equal"])
    for player, s in scores:
        if player == "equal-weight":
            continue
        note = "" if s.get("valid", True) else "  (no usable answer)"
        lines.append(f"  {player}  {s['vs_equal']:+.2%}{note}")
    if result.get("sat_out"):
        lines.append("Sat out: " + ", ".join(result["sat_out"]) + ".")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["morning"], ["evening"]):
        print(__doc__.strip())
        return 2
    today = datetime.now(ET).date()
    try:
        text = morning(today, exists=file_exists) if argv[0] == "morning" else evening(today)
    except net.NetError as e:
        text = f"Arena: couldn't read the repo on GitHub ({e})."
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
