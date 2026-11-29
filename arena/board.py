"""Draw the practice hands as one web page.

    python3 -m arena.board      reads dryrun/replay/*/ and dryrun/live/, writes dryrun/board.html

The page is plain HTML and CSS with no script. It shows only what the hand
and result files hold: the draw, each player's split, the reasoning, and
percentage returns. No vendor prices are in those files, so none are here.

This is the private practice view. The public site for official hands is
not built yet.
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from html import escape
from pathlib import Path

from . import CASH, STAKE, store
from .deal import ET

CSS = """
/* Layout: one ledger column. Standings first, then one block per hand, newest on top. */
:root {
  --bg: #f1f4f3; --surface: #ffffff; --ink: #15211d; --muted: #586a63; --line: #d5dedb;
  --accent: #2b3f9c; --gain: #17794a; --loss: #b3362c; --note-bg: #fff4d6; --note-ink: #5a4300;
  --s0: #3566c9; --s1: #14968a; --s2: #c1820f; --s3: #ad4797; --s4: #6f55d0; --cash: #aab5b1;
  --display: "Bricolage Grotesque", "Avenir Next", "Segoe UI", sans-serif;
  --body: "IBM Plex Sans", "Helvetica Neue", Arial, sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, Menlo, Consolas, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #101614; --surface: #18201d; --ink: #e7eeeb; --muted: #9aaba4; --line: #2b3733;
  --accent: #9eb0ff; --gain: #5fce93; --loss: #ff8a7d; --note-bg: #3a2f0c; --note-ink: #f6dc8c;
  --s0: #6f97ee; --s1: #3fc2b5; --s2: #e0a53a; --s3: #d77cc3; --s4: #9c87f0; --cash: #56635f;
  color-scheme: dark } }
:root[data-theme="dark"] {
  --bg: #101614; --surface: #18201d; --ink: #e7eeeb; --muted: #9aaba4; --line: #2b3733;
  --accent: #9eb0ff; --gain: #5fce93; --loss: #ff8a7d; --note-bg: #3a2f0c; --note-ink: #f6dc8c;
  --s0: #6f97ee; --s1: #3fc2b5; --s2: #e0a53a; --s3: #d77cc3; --s4: #9c87f0; --cash: #56635f;
  color-scheme: dark }
body { background: var(--bg); color: var(--ink); font: 16px/1.5 var(--body);
  padding-block: 28px 56px; padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px)); }
.page { max-width: 960px; margin: 0 auto; display: flex; flex-direction: column; gap: 28px; }
h1, h2, h3 { font-family: var(--display); margin: 0; text-wrap: balance; line-height: 1.15; }
h1 { font-size: 2rem; font-weight: 700; letter-spacing: -0.01em; }
h2 { font-size: 1.3rem; font-weight: 650; }
p { margin: 0; max-width: 65ch; }
.top { display: flex; flex-direction: column; gap: 12px; }
.note { background: var(--note-bg); color: var(--note-ink); padding: 10px 14px; border-radius: 6px;
  font-size: 0.94rem; max-width: none; }
.muted { color: var(--muted); }
.small { font-size: 0.86rem; }
.num { font-family: var(--mono); font-variant-numeric: tabular-nums; white-space: nowrap; }
.gain { color: var(--gain); } .loss { color: var(--loss); }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 0.94rem; }
th { text-align: right; font-weight: 500; color: var(--muted); font-size: 0.78rem;
  text-transform: uppercase; letter-spacing: 0.05em; padding: 6px 10px; border-bottom: 1px solid var(--line); }
td { text-align: right; padding: 8px 10px; border-bottom: 1px solid var(--line); }
th:first-child, td:first-child { text-align: left; padding-left: 0; }
th:last-child, td:last-child { padding-right: 0; }
.hand { background: var(--surface); border: 1px solid var(--line); border-radius: 10px;
  padding: 20px; display: flex; flex-direction: column; gap: 18px; }
.handhead { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 16px; }
.stocks { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }
.stock { display: flex; flex-direction: column; gap: 2px; min-width: 0; border-top: 4px solid var(--line); padding-top: 8px; }
.stock b { font-family: var(--mono); font-weight: 600; }
.stock .name { overflow-wrap: anywhere; }
.stock .ret { font-size: 1.15rem; font-family: var(--mono); font-variant-numeric: tabular-nums; }
.c0 { border-color: var(--s0); } .c1 { border-color: var(--s1); } .c2 { border-color: var(--s2); }
.c3 { border-color: var(--s3); } .c4 { border-color: var(--s4); }
.players { display: flex; flex-direction: column; }
.player { display: grid; grid-template-columns: minmax(0, 190px) minmax(0, 1fr) auto; gap: 6px 18px;
  padding: 14px 0; border-top: 1px solid var(--line); align-items: start; }
.who { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.who b { font-weight: 600; overflow-wrap: anywhere; }
.split { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.bar { display: flex; height: 14px; border-radius: 3px; overflow: hidden; background: var(--line); }
.bar i { display: block; height: 100%; }
.b0 { background: var(--s0); } .b1 { background: var(--s1); } .b2 { background: var(--s2); }
.b3 { background: var(--s3); } .b4 { background: var(--s4); } .bc { background: var(--cash); }
.amounts { display: flex; flex-wrap: wrap; gap: 2px 12px; font-size: 0.82rem; color: var(--muted); }
.scores { display: grid; grid-template-columns: repeat(3, auto); gap: 0 16px; text-align: right; }
.scores span { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
.scores strong { font-family: var(--mono); font-variant-numeric: tabular-nums; font-weight: 600; }
details { grid-column: 2 / -1; font-size: 0.92rem; }
summary { cursor: pointer; color: var(--accent); width: fit-content; }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
details p { margin-top: 6px; }
.facts { display: flex; flex-wrap: wrap; gap: 4px 18px; }
@media (max-width: 720px) {
  h1 { font-size: 1.6rem; }
  .hand { padding: 16px; }
  .stocks { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .player { grid-template-columns: minmax(0, 1fr); }
  .scores { text-align: left; justify-content: start; }
  details { grid-column: 1; }
}
"""

FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:'
         'opsz,wght@12..96,600;12..96,700&family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:'
         'wght@400;500;600&display=swap">')


def pct(x: float, digits: int = 2) -> str:
    """+2.31% / −0.89%, with a real minus sign, wrapped in a gain or loss colour."""
    sign = "+" if x > 0 else ("−" if x < 0 else "")
    cls = "gain" if x > 0 else ("loss" if x < 0 else "")
    return f'<span class="num {cls}">{sign}{abs(x) * 100:.{digits}f}%</span>'


def nice_date(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.strftime('%a %b')} {d.day}, {d.year}"


def load(roots: list[Path]) -> list[dict]:
    """Every hand under the given roots, newest first, each with its result if scored."""
    found = []
    for root in roots:
        hands = root / "hands"
        for folder in sorted(hands.iterdir()) if hands.exists() else []:
            if (folder / "hand.json").exists():
                result = folder / "result.json"
                found.append({"hand": store.read_json(folder / "hand.json"),
                              "result": store.read_json(result) if result.exists() else None})
    return sorted(found, key=lambda h: h["hand"]["hand_date"], reverse=True)


def standings(hands: list[dict]) -> list[dict]:
    rows: dict[str, dict] = {}
    for h in hands:
        if h["hand"]["status"] != "locked":
            continue
        for a in h["hand"]["answers"]:
            row = rows.setdefault(a["player"], {"player": a["player"], "kind": a["kind"], "scored": [],
                                                "sat_out": 0, "invalid": 0})
            if a["status"] != "answered":
                row["sat_out"] += 1
                continue
            row["invalid"] += 0 if a["valid"] else 1
            if h["result"] and a["player"] in h["result"]["scores"]:
                row["scored"].append(h["result"]["scores"][a["player"]])
    out = []
    for row in rows.values():
        n = len(row["scored"])
        for k in ("raw", "vs_spy", "vs_equal"):
            row[k] = sum(s[k] for s in row["scored"]) / n if n else None
        row["hands"] = n
        out.append(row)
    return sorted(out, key=lambda r: (r["vs_spy"] is None, -(r["vs_spy"] or 0)))


def _standings_html(hands: list[dict]) -> str:
    rows = standings(hands)
    if not rows:
        return ""
    body = []
    for r in rows:
        cells = "".join(f"<td>{pct(r[k]) if r[k] is not None else '<span class=muted>n/a</span>'}</td>"
                        for k in ("vs_spy", "vs_equal", "raw"))
        kind = "baseline" if r["kind"] == "baseline" else "model"
        body.append(f'<tr><td><b>{escape(r["player"])}</b> <span class="muted small">{kind}</span></td>'
                    f'{cells}<td class="num">{r["hands"]}</td><td class="num">{r["sat_out"]}</td></tr>')
    scored = sum(1 for h in hands if h["result"])
    return (f'<section><h2>Standings over {scored} scored hand{"s" if scored != 1 else ""}</h2>'
            '<p class="muted small">Average return per hand. A sample this small says nothing about skill.</p>'
            '<div class="scroll"><table><thead><tr><th>Player</th><th>vs SPY</th><th>vs equal split</th>'
            '<th>Return</th><th>Hands</th><th>Sat out</th></tr></thead><tbody>'
            + "".join(body) + "</tbody></table></div></section>")


def _tokens(usage) -> str:
    if not isinstance(usage, dict):
        return ""
    total = usage.get("totalTokenCount") or usage.get("total_tokens")
    return f"{total:,} tokens" if isinstance(total, int) else ""


def _player_html(a: dict, hand: list[str], result) -> str:
    kind = "baseline" if a["kind"] == "baseline" else "model"
    who = [f"<b>{escape(a['player'])}</b>"]
    if kind == "model":
        m = a.get("model") or {}
        served = m.get("version") or m.get("requested") or ""
        by = f" by {escape(str(m['served_by']))}" if m.get("served_by") else ""
        who.append(f'<span class="muted small">answered as {escape(str(served))}{by}</span>'
                   if a["status"] == "answered" else
                   f'<span class="muted small">asked for {escape(str(m.get("requested") or ""))}</span>')
    else:
        who.append('<span class="muted small">baseline, no judgment</span>')

    if a["status"] != "answered":
        return (f'<div class="player"><div class="who">{"".join(who)}</div>'
                f'<div class="split"><span class="muted">Sat out. {escape(str(a.get("error") or ""))}</span></div>'
                '<div></div></div>')

    alloc = a["allocation"]
    order = hand + [CASH]
    segs = "".join(f'<i class="{"bc" if t == CASH else "b" + str(hand.index(t))}" '
                   f'style="width:{alloc.get(t, 0) / STAKE * 100:.2f}%"></i>'
                   for t in order if alloc.get(t, 0) > 0)
    amounts = "".join(f'<span class="num">{escape(t)} ${alloc.get(t, 0):,.0f}</span>'
                      for t in order if alloc.get(t, 0) > 0)
    flag = "" if a["valid"] else ('<span class="loss small">Invalid answer, scored as all cash: '
                                  f'{escape(str(a.get("problem") or ""))}</span>')
    s = (result or {}).get("scores", {}).get(a["player"])
    scores = ("".join(f"<span>{label}</span>" for label in ("Return", "vs SPY", "vs equal"))
              + "".join(f"<strong>{pct(s[k])}</strong>" for k in ("raw", "vs_spy", "vs_equal"))
              ) if s else '<span class="muted">not scored yet</span>'
    why = ""
    if a.get("reasoning"):
        cut = " (cut at 200 words)" if a.get("reasoning_truncated") else ""
        meta = ", ".join(x for x in (f"{a.get('reasoning_words')} words{cut}",
                                     _tokens((a.get("model") or {}).get("usage"))) if x)
        why = (f"<details><summary>Reasoning</summary><p>{escape(a['reasoning'])}</p>"
               f'<p class="muted small">{escape(meta)}</p></details>')
    return (f'<div class="player"><div class="who">{"".join(who)}</div>'
            f'<div class="split"><div class="bar" role="img" aria-label="how the $10,000 was split">{segs}</div>'
            f'<div class="amounts">{amounts}</div>{flag}</div>'
            f'<div class="scores">{scores}</div>{why}</div>')


def _hand_html(h: dict) -> str:
    hand, result = h["hand"], h["result"]
    day = hand["hand_date"]
    if hand["status"] != "locked":
        return (f'<section class="hand"><div class="handhead"><h2>{nice_date(day)}</h2>'
                f'<span class="muted">Skipped. {escape(hand.get("reason", ""))}</span></div></section>')
    stocks = []
    for i, t in enumerate(hand["hand"]):
        c = hand["companies"][t]
        ret = pct(result["stock_returns"][t]) if result else '<span class="muted">open</span>'
        stocks.append(f'<div class="stock c{i}"><b>{escape(t)}</b>'
                      f'<span class="name small">{escape(c["name"])}</span>'
                      f'<span class="muted small">{escape(c["sector"])}</span><span class="ret">{ret}</span></div>')
    if result:
        window = (f'Bought at the open on {nice_date(result["entry_date"])}, sold at the close on '
                  f'{nice_date(result["exit_date"])}. SPY {pct(result["spy_return"])}, '
                  f'equal split {pct(result["equal_weight_return"])}.')
    else:
        window = "The five trading days are not over, so nothing is scored yet."
    rank = (result or {}).get("scores", {})
    answers = sorted(hand["answers"], key=lambda a: (a["status"] != "answered",
                                                     -rank.get(a["player"], {}).get("vs_spy", 0)))
    facts = [f'Seed: SPY close {hand["seed"]["value"]} on {hand["seed"]["close_date"]}',
             f'Packet: {hand["packet_size"]["chars"]:,} characters, the same for every player',
             f'Drawn from {hand["universe"]["count"]} S&amp;P 500 tickers']
    replay = (f'<p class="note">Practice replay run on {nice_date(hand["replay"]["run_at"])}. The models '
              'were asked after these five days had already happened.</p>') if hand.get("replay") else ""
    return (f'<section class="hand"><div class="handhead"><h2>Hand of {nice_date(day)}</h2>'
            f'<span class="muted small">{escape(hand["data"])}</span></div>{replay}'
            f'<div class="stocks">{"".join(stocks)}</div><p>{window}</p>'
            f'<div class="players">{"".join(_player_html(a, hand["hand"], result) for a in answers)}</div>'
            f'<div class="facts muted small">{"".join(f"<span>{f}</span>" for f in facts)}</div></section>')


def render(hands: list[dict], made: datetime) -> str:
    practice = all(h["hand"].get("replay") or h["hand"].get("data") != "live" for h in hands)
    note = ('<p class="note">Everything on this page is practice. None of it counts toward a record. '
            'The first official hand is December 7, 2026.</p>') if practice else ""
    intro = ("Each hand, five S&amp;P 500 stocks are drawn by a seed anyone can check. Every player gets the "
             "same packet of prices, fundamentals and SEC filings and splits $10,000 of paper money across "
             "the five stocks and cash. Five trading days later each split is scored against SPY and against "
             "an equal split of the five.")
    body = "".join(_hand_html(h) for h in hands) or '<p class="muted">No hands yet.</p>'
    return (f'<title>Arena practice board</title>\n'
            f'<meta name="claude:viewport-fit-sides" content="cover">\n{FONTS}\n<style>{CSS}</style>\n'
            f'<div class="page"><header class="top"><h1>Arena practice board</h1><p>{intro}</p>{note}</header>'
            f'{_standings_html(hands)}{body}'
            f'<p class="muted small">Paper money only. Page made {nice_date(made.isoformat())} at '
            f'{made.strftime("%H:%M")} ET from the hand and result files. Returns use adjusted prices; '
            f'no prices are shown.</p></div>\n')


def main(argv=None) -> int:
    base = store.REPO / "dryrun"
    replay = base / "replay"
    roots = (sorted(p for p in replay.iterdir() if p.is_dir()) if replay.exists() else []) + [base / "live"]
    hands = load(roots)
    out = base / "board.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(hands, datetime.now(ET)), encoding="utf-8")
    print(f"{len(hands)} hand(s) drawn to {out.relative_to(store.REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
