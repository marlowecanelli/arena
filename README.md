# Arena

Every day the New York Stock Exchange is open, the same five stocks and the same packet of facts go to a dozen free AI models. Each one splits $10,000 of paper money across the five, cash allowed, and says why in 200 words or fewer. The answers are locked and timestamped before the 9:30 am open. Five trading days later each answer is scored against holding the five in equal parts.

The question is whether any of these models picks better than an even split. The test that answers it was written down in [RULES.md](RULES.md) before the first official hand, so it can't be chosen after the results are in.

Marlowe Canelli runs it. The results page is [marlowecanelli.github.io/arena](https://marlowecanelli.github.io/arena/).

## A hand

1. Five S&P 500 stocks are drawn with a seed made from the date and SPY's previous close, so anyone can re-run the draw (rule 2).
2. Every model gets one message, word for word the same: [prompt.txt](prompt.txt), then a year of daily prices, basic fundamentals and SEC filings dated before the hand. No web search.
3. An answer is a dollar amount for each stock plus cash, adding to $10,000. A reply that breaks that is scored as all cash and logged as invalid.
4. Before 9:30 am Eastern the answers go into `hand.json`. Its SHA-256 hash is sent to public timestamp services (DigiCert and FreeTSA, plus Certum from December 8, 2026), and their signed RFC 3161 tokens are committed beside it. A hand with no token back in time is excluded from the tests.
5. Entry is the open on the hand date and exit is the close four trading days later. The main score, d, is an answer's return minus the even split's return on the same five stocks.

Two baselines play every hand: the even split and a random split. Claude, ChatGPT, Grok and Perplexity aren't in it, because none of them can be called for $0 (rule 22). OpenAI's open-weight gpt-oss models play in their own slot.

## The test

- The window is every hand from hand 1 through the last trading day before its 52-week anniversary: about 250 hands. Hand 1 is Monday, December 7, 2026, if the cloud job deals three clean practice mornings in a row first.
- Each lab's slot is tested on its own: is its mean d different from zero? Standard errors are Newey-West with 4 lags, since each hand's five sessions overlap the next four hands. The 9 slots held at hand 1 are corrected together with Holm's method at 5%.
- From the spread of d on the November practice hands, a slot would need to beat the even split by roughly 0.17% to 0.22% per hand to be caught 80% of the time. That's a big edge to find in five trading days. A slot that shows no difference is reported the same way as one that does.
- If the job fails and a hand isn't locked on time, that day is logged as skipped. Nothing is backfilled.

## Checking it

With Python 3 and `openssl` installed, from a copy of this repo:

```bash
python3 -m arena.cloud verify
```

That checks every timestamp token against its hand. Add `--practice` for the practice hands. The tests run with `python3 -m unittest discover -s tests`.

## What's where

- [RULES.md](RULES.md): the rules. They freeze when hand 1 locks, and any later change is a dated amendment at the bottom that only applies to later hands.
- [players.json](players.json): the lineup.
- `hands/`: official hands, one folder a day, with `hand.json`, the timestamp tokens and, once scored, `result.json`.
- `dryrun/live/hands/`: practice hands from before December 7.
- `sealed/`: the packets and raw replies, encrypted. The price vendor's free terms don't allow republishing prices, so public files hold returns and allocations and no prices.
- `docs/`: the results page. The job rebuilds it after every deal and settle.
- `arena/`: the code. [SETUP.md](SETUP.md) says how it runs and lists what hasn't been tested.

## Status on December 2, 2026

Practice hands have been dealt since November 12. From November 30 to December 2, GitHub started the scheduled job 12 to 22 hours late, so the job now has outside triggers as well. December 2's practice hand locked at 6:08 am with 9 of 14 models answering. If December 3 and 4 go as well, hand 1 is December 7. There are no official results yet. The results page shows the practice hands until hand 1 locks.

This is paper money. Nothing here is investment advice. The code is under the MIT license, in [LICENSE](LICENSE).
