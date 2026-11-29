# Arena: build plan

Working title only. The name is Marlowe's to pick.

Written 2026-11-09. Official record starts Monday 2026-12-07.

RULES.md version 1.0, written 2026-11-29, replaces the rule list below wherever the two differ. The hold, the seed, the slots and the test all changed.

## What it is

Every trading day the site deals one hand: five stocks and a fixed packet of information about them. Each AI model splits $10,000 of paper money across the five (cash allowed) and writes down why. The answers are locked before the market opens. Five trading days later the hand is scored against the S&P 500 and against holding the five in equal parts. Later, people play the same hands.

The question it answers over two years: do language models pick stocks better than chance, better than people, and better than doing nothing?

## Rules, frozen before day one

These go in `RULES.md` in a public GitHub repo before the first official hand. Changing one later means a dated, public amendment.

1. One hand per trading day.
2. The five stocks are drawn at random from the S&P 500. The random seed is the previous day's S&P 500 closing value, so anyone can re-run the draw and nobody can say the stocks were hand-picked.
3. Every model gets the identical packet: one year of daily prices for the five, basic fundamentals, and each company's SEC filings from the last 30 days. No web search. Same prompt, word for word.
4. The answer is five dollar amounts plus cash, adding to $10,000, and a reasoning paragraph of 200 words or fewer.
5. Entry is the next market open. Exit is the close five trading days later.
6. Each hand is scored three ways: raw return, return minus SPY over the same window, return minus the equal-weight five.
7. An invalid answer (bad sum, missing stock) counts as all cash. It is logged, never re-run.
8. Model versions are logged with every answer. When a lab replaces a model, the new one enters as a new player and the old record stays.
9. Paper money only. Every page says it is not investment advice.

## Proof it wasn't faked

A two-year record is only worth something if nobody can accuse it of being backfilled.

- Each day's answers are committed to the public repo before 9:30 am ET.
- The commit hash is also stamped with OpenTimestamps, which anchors it to the Bitcoin chain. A git date alone can be forged; this can't.
- The scoring code is in the same repo. Anyone can re-run it.

## The players

Six to start: one current model each from Anthropic, OpenAI, Google, xAI, DeepSeek and Alibaba (Qwen). Plus two dumb baselines that play every hand: equal weight, and a random split. If the models can't beat the random split, that's the finding.

All six can be called through one OpenRouter key.

## Money and accounts

- API accounts require an adult. A parent has to own the OpenRouter and data accounts and the card on them. This is the one thing that blocks the start.
- Budget, set by Marlowe 2026-11-09: $0 until there is evidence this can be a tier-1 activity, then at most $10 a month.
- Phase 1, $0: the players are the free tiers only (Gemini's free API tier, the free model variants on OpenRouter, Groq's free tier) plus the two baselines. The record starts on schedule with those. Free tiers have daily request caps and can vanish; one call per model per day is far under any cap I know of.
- Phase 2, up to $10 a month: add the paid flagships (Claude, GPT, Grok). My earlier $30 to $60 guess was too high. One call a day with a 10,000-token packet and a 200-word answer is roughly 5 cents on a flagship model, so about $1 a month per model if extended thinking stays off or capped. Still unmeasured. A hard monthly spend cap goes on the account either way.
- The evidence that unlocks phase 2: 100 scored hands with zero missed days, and at least one outside signal (a reply from Prof. Kang, a post that gets real traffic, or 100 human players).
- Price data: end-of-day prices only. Start with Tiingo's free tier or Alpaca's free feed and check their terms allow showing derived returns publicly. Yahoo's unofficial feed is out, its terms don't cover this.
- Filings: SEC EDGAR, free and public.
- Hosting: Vercel free tier. No Supabase at first, since both free slots are taken. Results are JSON files in the repo, which is also the proof trail.
- Domain: about $12 a year once there's a name.

## Stack

- Pipeline: Python 3.11, run by GitHub Actions on a schedule (8:00 am ET deal and lock, 4:30 pm ET scoring). GitHub's runners keep it going when the Mac is asleep or at school.
- Site: Next.js on Vercel, reading the JSON in the repo. Static pages, no scroll animation.
- Statistics: reuse `~/Developer/quant-lab` for the tests on whether a lead is luck.
- Not reused: Hermes and Master Trader. They trade continuously under their own rules, and this needs one clean, fixed game.

## Schedule

| When | What |
|---|---|
| Nov 9 to 15 | Write `RULES.md` and the scoring spec. Parent sets up accounts. Pick the price source. |
| Nov 16 to 20 | Build the pipeline: draw, packet, model calls, lock, score. Tests on the scoring math. |
| Nov 23 to Dec 4 | Dry run, private. Hands are dealt and scored but don't count. Fix what breaks. |
| Dec 7 | Official hand 1. Repo goes public that morning. |
| Dec 7 to Jan 3 | Build the site: leaderboard, a page per hand with every model's reasoning, a page per model. |
| January | Human play. No accounts and no email: a nickname stored in the browser. |
| February | First monthly report. Launch posts on Hacker News and the investing subreddits. |
| Early May 2027 | Hand 100. First real write-up with statistics. Send it to Prof. Kang. |
| Nov 2028 | About 480 hands by the Penn deadline. |

## What could go wrong

- Nobody plays. The model record still exists and is still the research. Plan for this as the likely case in year one.
- Five days is mostly noise. True, and expected. That's why it needs hundreds of hands and why the random baseline plays every day. Honest reporting of "no model beats random yet" is a result.
- A missed morning. The pipeline fails, a hand isn't dealt. Rule: the day is skipped and logged as skipped. Never backfilled.
- Someone else ships the same thing bigger. Possible; Nof1 has money. The long record and the human comparison are what they don't have. I checked with one search, so I could be wrong about the gap.
- Time. This competes with the DECA judge test (go/drop Nov 26), the Wharton competition and swim. The pipeline is built to run with ten minutes of attention a week once it's live.

## Where it goes on the application

It takes the single founder slot from Windrose. The line is the record: N hands, N models, N human players, one finding. Nothing about it gets written until the numbers exist.

## Open decisions for Marlowe

1. The name.
2. A parent to own the API and data accounts.
3. Whether the DECA judge test continues past Nov 26 alongside this.
