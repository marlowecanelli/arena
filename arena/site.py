"""The public results page, docs/index.html, which GitHub Pages serves.

    python3 -m arena.site      rebuild docs/index.html from the hand and result files

The cloud job rebuilds it after every deal and settle and commits it with the
hands. It shows only what is already public in the repo: the five stocks, each
player's split, the reasoning and the returns. No prices, because the vendor's
free terms don't allow republishing them.

The page has no clock in it. It changes only when a hand or result file does,
so a backup trigger that finds nothing to do commits nothing.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from html import escape
from pathlib import Path

from . import board, store
from .deal import ET, FIRST_OFFICIAL_HAND

REPO_URL = "https://github.com/marlowecanelli/arena"
AUTHOR = "Marlowe Canelli"
SHOWN = 10   # newest hands drawn in full; every hand also gets a row in the table

EXTRA_CSS = """
*, *::before, *::after { box-sizing: border-box; }
body { margin: 0; }
a { color: var(--accent); text-underline-offset: 2px; }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.byline { color: var(--muted); }
.links { display: flex; flex-wrap: wrap; gap: 4px 18px; font-size: 0.94rem; }
section.block { display: flex; flex-direction: column; gap: 16px; }
td.left, th.left { text-align: left; }
td.day { white-space: nowrap; }
footer { display: flex; flex-direction: column; gap: 6px; border-top: 1px solid var(--line); padding-top: 18px; }
"""


def load(root: Path) -> list[dict]:
    """Every hand under root/hands, newest first, with its result and whether rule 8 excluded it."""
    hands = board.load([root])
    for h in hands:
        h["excluded"] = (root / "hands" / h["hand"]["hand_date"] / "excluded.json").exists()
    return hands


def last_change(hands: list[dict]) -> datetime | None:
    """The latest lock or score time in the files, so the page carries a date without a clock."""
    times = []
    for h in hands:
        for stamp in (h["hand"].get("locked_at"), (h["result"] or {}).get("scored_at")):
            if stamp:
                times.append(datetime.fromisoformat(stamp).astimezone(ET))
    return max(times) if times else None


def _cell(x) -> str:
    return board.pct(x) if x is not None else '<span class="muted">n/a</span>'


def standings_html(hands: list[dict], heading: str) -> str:
    counted = [h for h in hands if not h["excluded"]]
    rows = sorted(board.standings(counted), key=lambda r: (r["vs_equal"] is None, -(r["vs_equal"] or 0)))
    scored = sum(1 for h in counted if h["result"])
    if not rows or not scored:
        return ""
    body = "".join(
        f'<tr><td class="left"><b>{escape(r["player"])}</b> '
        f'<span class="muted small">{"baseline" if r["kind"] == "baseline" else "model"}</span></td>'
        f'<td>{_cell(r["vs_equal"])}</td><td>{_cell(r["vs_spy"])}</td><td>{_cell(r["raw"])}</td>'
        f'<td class="num">{r["hands"]}</td><td class="num">{r["sat_out"]}</td></tr>'
        for r in rows)
    excluded = sum(1 for h in hands if h["excluded"])
    left_out = (f" {excluded} hand{'s' if excluded != 1 else ''} excluded under rule 8 "
                f"{'are' if excluded != 1 else 'is'} left out.") if excluded else ""
    return (f'<h3>{heading} over {scored} scored hand{"s" if scored != 1 else ""}</h3>'
            '<p class="muted small">Average per scored hand. d is a player\'s return minus the equal '
            'split\'s return on the same five stocks, the main score in the rules. The test runs once '
            f'about 250 official hands are in; until then these averages are mostly noise.{left_out}</p>'
            '<div class="scroll"><table><thead><tr><th class="left">Player</th><th>d, vs equal split</th>'
            '<th>vs SPY</th><th>Return</th><th>Scored</th><th>Sat out</th></tr></thead><tbody>'
            + body + "</tbody></table></div>")


def reason(text: str) -> str:
    """A skip reason short enough for a table: a network error becomes the host that didn't answer."""
    text = (text or "no reason recorded").strip()
    host = re.search(r"https?://([^/\s:]+)", text)
    if text.startswith("NetError") and host:
        return f"couldn't reach {host.group(1)}"
    return text if len(text) <= 120 else text[:117].rstrip() + "..."


def _state(h: dict) -> str:
    hand = h["hand"]
    if hand["status"] != "locked":
        return f'<span class="muted">Skipped: {escape(reason(hand.get("reason", "")))}</span>'
    if h["excluded"]:
        return '<span class="loss">Excluded from the tests (rule 8)</span>'
    return "Scored" if h["result"] else '<span class="muted">Open, not scored yet</span>'


def _best(result) -> str:
    if not result:
        return ""
    scores = [(p, s["vs_equal"]) for p, s in result["scores"].items() if p != "equal-weight"]
    if not scores:
        return ""
    player, d = max(scores, key=lambda kv: kv[1])
    return f"{escape(player)} {board.pct(d)}"


def table_html(hands: list[dict], folder: str) -> str:
    rows = []
    for h in hands:
        day = h["hand"]["hand_date"]
        result = h["result"]
        rows.append(f'<tr><td class="left day"><a href="{REPO_URL}/tree/main/{folder}{day}">{board.nice_date(day)}</a></td>'
                    f'<td class="left">{_state(h)}</td>'
                    f'<td>{board.pct(result["equal_weight_return"]) if result else ""}</td>'
                    f'<td class="left">{_best(result)}</td></tr>')
    return ('<div class="scroll"><table><thead><tr><th class="left">Hand</th><th class="left">State</th>'
            '<th>Equal split</th><th class="left">Best d</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table></div>")


def card_html(h: dict, official: bool) -> str:
    label = ("official, excluded from the tests" if h["excluded"] else "official") if official else "practice"
    hand = {**h["hand"], "data": label}
    if hand["status"] != "locked":
        hand["reason"] = reason(hand.get("reason", ""))
    return board._hand_html({"hand": hand, "result": h["result"]})


def section_html(hands: list[dict], official: bool, full: bool) -> str:
    folder = "hands/" if official else "dryrun/live/hands/"
    title = "Official hands" if official else "Practice hands"
    if not hands:
        return ""
    if not full:
        first, last = hands[-1]["hand"]["hand_date"], hands[0]["hand"]["hand_date"]
        return (f'<section class="block"><h2>{title}</h2>'
                f'<p>{len(hands)} practice days, {board.nice_date(first)} to {board.nice_date(last)}. '
                'They don\'t count toward anything; they were how the job got tested.</p>'
                + table_html(hands, folder) + "</section>")
    cards = "".join(card_html(h, official) for h in hands[:SHOWN])
    more = f'<h3>Every {"official" if official else "practice"} hand</h3>' + table_html(hands, folder)
    return (f'<section class="block"><h2>{title}</h2>'
            + standings_html(hands, "Standings")
            + f'<h3>The {min(SHOWN, len(hands))} newest</h3>' + cards + more + "</section>")


INTRO = ("Every day the New York Stock Exchange is open, the same five S&amp;P 500 stocks and the same "
         "packet of facts go to a dozen free AI models. Each one splits $10,000 of paper money across the "
         "five, cash allowed, and says why in 200 words or fewer. The answers are locked and timestamped "
         "before the 9:30 am open. Five trading days later each split is scored against holding the five "
         "in equal parts.")

QUESTION = ("The question is whether any of these models picks better than an even split. The test that "
            f'answers it was written into the <a href="{REPO_URL}/blob/main/RULES.md">rules</a> before the '
            "first official hand, so it can't be chosen after the results are in.")


def render(official: list[dict], practice: list[dict]) -> str:
    if official:
        note = ""
    else:
        d = FIRST_OFFICIAL_HAND
        note = (f'<p class="note">No official hands yet. Hand 1 is {d:%A}, {d:%B} {d.day}, {d.year}, if the '
                'job deals three clean practice mornings in a row first. Everything below is practice '
                'and counts toward nothing.</p>')
    latest = last_change(official + practice)
    updated = (f"Last change in the files: {board.nice_date(latest.isoformat())}, "
               f"{latest:%-I:%M} {'am' if latest.hour < 12 else 'pm'} Eastern. ") if latest else ""
    body = section_html(official, True, True) + section_html(practice, False, not official)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Arena: free AI models against an even split</title>
<meta name="description" content="A year-long, pre-registered test of whether free AI models pick stocks better than an even split. Paper money.">
{board.FONTS}
<style>{board.CSS}{EXTRA_CSS}</style>
</head>
<body>
<main class="page">
<header class="top">
<h1>Arena</h1>
<p class="byline">Run by {AUTHOR}.</p>
<p>{INTRO}</p>
<p>{QUESTION}</p>
<nav class="links"><a href="{REPO_URL}">Code and data on GitHub</a><a href="{REPO_URL}/blob/main/RULES.md">Rules</a><a href="{REPO_URL}/blob/main/prompt.txt">The prompt every model gets</a><a href="{REPO_URL}/blob/main/players.json">The players</a></nav>
{note}
</header>
{body}
<footer class="muted small">
<p>Paper money only. Nothing here is investment advice.</p>
<p>{updated}Built from the hand and result files in the repo. Returns use adjusted prices; no prices are shown, because the price vendor's free terms don't allow republishing them.</p>
<p>Each locked hand has RFC 3161 timestamp tokens from DigiCert and FreeTSA next to it, and from Certum too since December 8, 2026. <code>python3 -m arena.cloud verify</code> checks them. Code under the MIT license.</p>
</footer>
</main>
</body>
</html>
"""


def write(repo: Path) -> Path:
    out = repo / "docs" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(load(repo), load(repo / "dryrun" / "live")), encoding="utf-8")
    (out.parent / ".nojekyll").touch()
    return out


def main(argv=None) -> int:
    out = write(store.REPO)
    print(f"wrote {out.relative_to(store.REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
