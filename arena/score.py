"""Answer validation (rules 4 and 6) and scoring (rules 8 to 10)."""

import math

from . import CASH, STAKE

TOLERANCE = 0.01  # dollars


def validate(answer: object, hand: list[str]) -> tuple[dict[str, float], bool]:
    """Return (allocation, was_valid). An invalid answer becomes all cash."""
    all_cash = {**{t: 0.0 for t in hand}, CASH: STAKE}
    if not isinstance(answer, dict):
        return all_cash, False
    if set(answer) - set(hand) - {CASH}:
        return all_cash, False
    alloc = {}
    for slot in [*hand, CASH]:
        value = answer.get(slot, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return all_cash, False
        if not math.isfinite(value) or value < 0:
            return all_cash, False
        alloc[slot] = float(value)
    if abs(sum(alloc.values()) - STAKE) > TOLERANCE:
        return all_cash, False
    return alloc, True


def score(
    alloc: dict[str, float],
    entry: dict[str, float],
    exit_: dict[str, float],
    spy_entry: float,
    spy_exit: float,
) -> dict[str, float]:
    """Score one validated allocation. Returns are fractions: 0.012 means 1.2%."""
    hand = [t for t in alloc if t != CASH]
    stock_returns = {t: exit_[t] / entry[t] - 1 for t in hand}
    raw = sum(alloc[t] * stock_returns[t] for t in hand) / STAKE
    spy = spy_exit / spy_entry - 1
    equal = sum(stock_returns.values()) / len(hand)
    return {"raw": raw, "vs_spy": raw - spy, "vs_equal": raw - equal}
