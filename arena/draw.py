"""The public draw and the two baseline players. Everything here is deterministic."""

import hashlib
import random

from . import CASH, HAND_SIZE, STAKE


def _rng(hand_date: str, prev_close: float, salt: str = "") -> random.Random:
    # Two decimals, so 5123.4 and 5123.40 give the same seed.
    seed_text = f"{hand_date}:{prev_close:.2f}:{salt}"
    digest = hashlib.sha256(seed_text.encode()).hexdigest()
    return random.Random(int(digest, 16))


def draw_hand(hand_date: str, prev_close: float, universe: list[str]) -> list[str]:
    """Pick the day's stocks. Sorting first makes the result independent of list order."""
    tickers = sorted(set(universe))
    if len(tickers) < HAND_SIZE:
        raise ValueError(f"universe has {len(tickers)} tickers, need {HAND_SIZE}")
    return sorted(_rng(hand_date, prev_close).sample(tickers, HAND_SIZE))


def equal_weight(hand: list[str]) -> dict[str, float]:
    alloc = {t: round(STAKE / len(hand), 2) for t in hand}
    alloc[CASH] = round(STAKE - sum(alloc.values()), 2)
    return alloc


def random_split(hand: list[str], hand_date: str, prev_close: float) -> dict[str, float]:
    """Random dollars across the five stocks and cash, seeded like the draw."""
    rng = _rng(hand_date, prev_close, salt="random-player")
    slots = sorted(hand) + [CASH]
    weights = [rng.random() for _ in slots]
    total = sum(weights)
    alloc = {s: round(STAKE * w / total, 2) for s, w in zip(slots, weights)}
    # Put the rounding remainder in cash so the split adds to the stake exactly.
    alloc[CASH] = round(alloc[CASH] + STAKE - sum(alloc.values()), 2)
    return alloc
