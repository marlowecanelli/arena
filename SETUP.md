# Arena setup

Written 2026-11-09, updated 2026-11-10 after the first live run. Everything here costs $0. Paper money only.

## Run it today, with no accounts

```bash
python3 -m unittest discover -s tests
```

```bash
python3 -m arena.dryrun
```

The dry run deals, locks and scores one hand with made-up companies, prices and filings and the two baseline players. It writes to `dryrun/offline/` and touches no network.

## Accounts a parent needs to open

A parent opens each account in their own name, because every one of these services requires an adult. Keys go in a file named `.env` at the top of this folder. Copy `.env.example` to `.env` and paste each key after its name. `.env` is listed in `.gitignore`. Never paste a key into chat, a commit, or a screenshot.

| Account | Where | What to do | Line in `.env` |
|---|---|---|---|
| Tiingo, free Starter plan | tiingo.com | Sign up, open Account then API, copy the token. Add no card. | `TIINGO_API_KEY=` |
| SEC EDGAR | no account | The SEC asks scripts for a contact email and blocks ones without it. Use a parent's address. It is sent to sec.gov and nowhere else. | `SEC_CONTACT_EMAIL=` |
| Google AI Studio | aistudio.google.com | Create an API key in a project with billing turned off. With billing off it can't charge. | `GEMINI_API_KEY=` |
| OpenRouter | openrouter.ai | Sign up, create a key, add no credits. Free models allow about 50 requests a day, and Arena needs one per model per day. | `OPENROUTER_API_KEY=` |
| Cloudflare | dash.cloudflare.com | Sign up and stay on the Workers Free plan. Add no card, because a paid plan bills past the free 10,000 neurons a day. Create an API token with Workers AI permission, and copy the account ID from the dashboard. | `CLOUDFLARE_API_TOKEN=` and `CLOUDFLARE_ACCOUNT_ID=` |
| NVIDIA | build.nvidia.com | Join the free developer program and generate an API key. Free use is for prototyping, about 40 requests a minute. | `NVIDIA_API_KEY=` |
| Cohere | dashboard.cohere.com | Sign up and copy the trial key. Trial keys are free, capped at 1,000 calls a month, and for non-commercial use only. A school research project is non-commercial. | `COHERE_API_KEY=` |
| Groq | not needed now | Its free plan is too small for one packet (see the lineup below). | `GROQ_API_KEY=` |

Tiingo and the SEC email are required for a live hand. A hand still runs without any model key, with the two baselines. But a model with no key can't reply, and under rule 18 a model that misses 2 of the 3 practice mornings before hand 1 doesn't hold its slot. So every key has to be in place before the first cloud practice morning.

The daily job runs on GitHub Actions (see "The cloud job" below), so the same eight names (Groq's left out) go into the repo's Settings, Secrets and variables, Actions, plus a ninth, ARENA_SEAL_KEY. The public repo is https://github.com/marlowecanelli/arena, created on November 29 with a parent's OK. It sits on Marlowe's GitHub account because that's the one logged in on the Mac. GitHub can transfer it to a parent's account later, and the old address redirects.

Then turn players on by changing `"enabled": false` to `true` in `players.json`, and practice with live data:

```bash
python3 -m arena.deal --dry-run
```

```bash
python3 -m arena.settle --dry-run
```

Those write under `dryrun/live/`. Run the deal before 9:30 am Eastern on a trading day and the settle after 6 pm. Without `--dry-run` the deal refuses to run before December 7.

The keys go in `.env`, not `.env.example`. On November 10 they had been pasted into `.env.example`, which git does not ignore. I moved them to `.env` and blanked the example file.

## Seeing a hand

A practice replay deals a past date with the real data as of that date, asks the models now, and scores it with the prices that followed. It is labelled as a replay in its hand file and is never part of a record.

```bash
python3 -m arena.replay --date 2026-11-02 --fresh
```

```bash
python3 -m arena.board
```

The board command reads every hand under `dryrun/replay/` and `dryrun/live/` and writes one page, `dryrun/board.html`. Open it in a browser.

## What I checked about billing on November 10

- OpenRouter: the key reports `is_free_tier: true`, zero credits bought, zero usage, and each reply reports a cost of 0. The code also refuses any OpenRouter model whose id doesn't end in `:free`, so a typo in `players.json` can't spend money.
- Google: AI Studio shows the key's project on the free tier with billing not set up. With no billing account there is nothing to charge.
- Tiingo: the free plan is a flat plan with request limits. It has no per-request charge.
- SEC EDGAR and Wikipedia are free and need no account.
- Groq: I could not see its billing page without signing in, so it is unverified. No Groq model has been called and both Groq players are off.

If a parent ever adds a card or credits to OpenRouter or turns on billing for the Google project, this stops being true. Don't.

## The price data terms, and what I did about them

I read the terms of six free price sources on November 9. None of them says in writing that a free account may feed a public website.

- Tiingo's documentation, section 1.1.6, says free data is "for internal and personal use only" and that you may not redistribute it "in any form". For a website it says to email sales@tiingo.com.
- Alpaca's support page says "you cannot redistribute Alpaca API data".
- Twelve Data's free plan says data "cannot be displayed to users".
- Alpha Vantage, Financial Modeling Prep and EODHD limit free plans to personal use.

I picked Tiingo because its adjusted prices are good, its limits fit (a hand needs 12 requests, the plan allows 1,000 a day), and it names a person to ask. The code is built so that no Tiingo price goes into a public file, with one exception below. Public files hold percentage returns, allocations and hashes. The packet, the models' raw replies and the entry and exit prices go under `private/`, which git ignores.

This is my reading, not a lawyer's. Before December 7 Tiingo gets one short email (drafted in Marlowe's Gmail on November 29, to sales@tiingo.com) saying what Arena is (a student's free, non-commercial, paper-money project), that it publishes five-day percentage returns and no price history, and asking if that is allowed on the free plan. Ask about the seed in the same email.

Five things follow from keeping prices private:

1. The seed is one raw number from Tiingo, SPY's closing price, published once per hand so anyone can redo the draw. It is the one piece of vendor data that goes public. If Tiingo says no, the seed has to come from somewhere else. The US Treasury's daily yield figures are public domain and would work.
2. The packet's hash is public but the packet is not, so an outsider can't check what the models saw. Tiingo's answer decides whether packets can be published.
3. The packet goes to Google, OpenRouter, Cloudflare, NVIDIA and Cohere when a model is asked. Google's free tier says it uses free-tier content to improve its products. That is a gray area under "personal use" and belongs in the same email.

4. On GitHub Actions the private files exist only while the job runs, so the job encrypts them into `sealed/` and commits that. Nobody without the key can read them, and I think that keeps them out of "redistribute". I could be wrong, so it goes in the same email.

5. Each model's reasoning (200 words at most) goes in the public hand record, and models quote prices in it. The November 27 practice hand has one saying a stock "broke out from $129.85 to $146.09." So Tiingo prices already reach public files through the reasoning. The email asks whether that's allowed. If Tiingo says no, price figures have to be stripped from published reasoning.

When humans play, they will need to see price history on the site. That needs Tiingo's permission or a paid display license, which is a phase 2 question.

## Settled on November 29

RULES.md is now version 1.0. It freezes when hand 1 is locked, and after that a change is a dated amendment that only applies to later hands. The nine open questions from November 10 were answered like this:

1. The seed is SPY's unadjusted close from the previous trading day (rule 2).
2. A hand runs from the open on the hand date to the close four trading days later, so a Monday hand ends Friday (rule 9). `HOLD_DAYS` in `arena/prices.py` is 4.
3. The packet stays the same size for everyone (rule 3). Groq stays off, and the two Groq models play through Cloudflare instead.
4. Reasoning past 200 words is cut at 200 and flagged, and the allocation still counts (rule 5).
5. A model gets three tries, about 2 and then 6 minutes apart, with no try after 9:25 am. No reply means it sits the hand out. A reply in the wrong format is all cash (rules 6 and 7).
6. Filings count if they're dated before the hand date (rule 3).
7. A stock with no exit price three trading days after the exit day is sold at its last close in the window, and the money sits in cash (rule 12).
8. GOOG and GOOGL can land in the same hand (rule 2).
9. Scoring runs after 6 pm Eastern (rule 13).

The pre-registered test is rules 24 to 31, and `arena/analysis.py` runs it. To see it on the practice hands, which proves only that the code runs:

```bash
python3 -m arena.analysis --dry-run
```

With 2 scored practice hands it prints "too few hands" for every slot. That's rule 27: a slot needs 30 scored hands before it gets a p-value.

## Model lineup at $0

Rule 15 gives each lab one slot. A lab's best free model holds it, and a newer, bigger free model takes over after 5 valid answers in a row (rule 19). Twelve labs have a model in `players.json`. Nine hold a slot at hand 1, set on December 4 from the three practice mornings (rule 18). DeepSeek lost its slot on November 29: Cloudflare retired DeepSeek V4 Pro on November 20, its V4.1 Flash is paid-only on the free plan, and neither OpenRouter nor NVIDIA has a free DeepSeek model. If one turns up before hand 1, it gets the slot back.

| Slot | Model | Host | Role at hand 1 | Replied on Dec 2, 3, 4 |
|---|---|---|---|---|
| gemini | `gemini-3.6-flash` | Google | holder | no, yes, yes |
| gemini | `gemini-3.8-flash` | Google | candidate | no, no, yes (HTTP 503 on Dec 2 and 3) |
| nemotron | `nemotron-3-ultra` | OpenRouter | holder | yes, yes, yes |
| gpt-oss | `gpt-oss-120b`, OpenAI's open-weight model, not ChatGPT | Cloudflare | holder | yes, yes (invalid), yes |
| qwen | `qwen3.8-27b` | Cloudflare | candidate, no slot | no, no, no (HTTP 408 each time). Streamed from hand 1 on, see below |
| llama | `llama-4-scout` | Cloudflare | holder | yes, yes, yes (invalid) |
| glm | `glm-5.3-flash` (321B) | NVIDIA | holder | yes, yes, yes |
| glm | `glm-4.7-flash` (31B) | Cloudflare | extra | yes, yes, yes |
| mistral | `mistral-large-4` | NVIDIA | candidate, no slot | no, no, no (connection dropped Dec 2 and 4, timed out Dec 3) |
| kimi | `kimi-k3.1-pro` (2.78T) | NVIDIA | holder | yes, yes, yes |
| minimax | `minimax-m3.1-flash` (220B) | NVIDIA | holder | yes, yes, yes |
| ernie | `ernie-5.5-flash` | OpenRouter | candidate, no slot | no, no, yes (HTTP 429 on Dec 2, a blank reply on Dec 3) |
| command | `command-a-plus` (219B) | Cohere | holder | yes (invalid), yes, yes (invalid) |
| step | `step-5-preview` | NVIDIA | holder | yes, yes, yes |

Any text counted as a reply, even an invalid one, which rule 6 scores as cash. A blank or an error didn't. The one extra (rule 18) is GLM-4.7 Flash, kept so an older and a newer model from the same lab can be compared on the same hands. It's scored under its own name and stays outside every test.

Cloudflare returned HTTP 408 to Qwen3.8 27B on all three mornings. The same message, streamed, came back whole in 161 seconds on the afternoon of December 4, so Qwen's replies are streamed from hand 1 on (rule 3). Streaming didn't save Mistral Large 4: NVIDIA sent 998 pieces of its reply and then went silent, so its call still fails. Qwen, Mistral and ERNIE are candidates in labs with no slot, and a slot one of them earns later is reported on its own (rule 22).

Every model id matched the host's public model list on November 29. That check missed two retirements: when the Cloudflare key arrived that evening, a test call to each Cloudflare model found DeepSeek V4 Pro and GLM-5.2 retired on November 20 and GLM-5.3 paid-only. A model on a list isn't reachable until it replies. The Cloudflare web address in `arena/models.py` works. So do the NVIDIA and Cohere ones. A model call now waits up to 600 seconds instead of 180, because GLM-5.3 Flash took 111 seconds to say "OK".

Four labs have no $0 API and get no slot: Anthropic (Claude), OpenAI's ChatGPT models, xAI (Grok) and Perplexity, whose models also search the web. Google gets one slot, so Gemma is off.

Claude could join later as a paid player by dated amendment. It would sit outside the main test, like any slot added after hand 1. At one call per trading day with a packet of about 14,000 tokens, Opus 5.5 would cost roughly $1.50 to $2.50 a month and Haiku 5.5 about $0.04. That's under the $10 a month cap, but it's a parent's call and a parent's account.

The four Cloudflare models share 10,000 free neurons a day. A one-line test to GLM-4.7 Flash cost about 5 neurons, but I don't know how many one full packet costs on each model. If the four together go over, the last ones get rate-limited and sit the hand out. The first cloud practice morning measures it.

Google sometimes answers a request for one model with a different one. A request for `gemini-3.5-flash` came back from `gemini-3.6-flash`. The hand file records the version that answered, not the one asked for.

## The cloud job

`.github/workflows/arena.yml` runs `python3 -m arena.cloud` on GitHub's servers, so the Mac can sleep.

- Deal at 12:07 UTC on weekdays (7:07 am Eastern in winter, 8:07 am in summer), and again at 12:47 in case GitHub drops the first run. The second run finds the hand already dealt and does nothing. Settle at 23:37 UTC.
- Until December 7 the deal is a practice run under `dryrun/live/`. From December 7 it's official. Settle keeps scoring practice hands until none are left open.
- After a hand locks, the job sends the SHA-256 hash of `hand.json` to DigiCert and FreeTSA (and to Certum from December 8, amendment A1) and commits their signed tokens next to it. That is rule 8. It replaced "GitHub's record of the push" on November 29, because GitHub deletes run logs after 90 days and a referee in 2028 needs proof that still exists then. If no token comes back before 9:30, the hand gets `excluded.json` and the tests skip it.
- The packet, the raw replies and the prices go into `sealed/`, encrypted with ARENA_SEAL_KEY.
- Anything the job can't do (a hand with no verified token, a failed push, no seal key on an official day) makes the run fail. One service giving no token while another verified before 9:30 is only a yellow warning on the run; later runs that morning ask that service again, and the 9:50 am Telegram report names it. By default GitHub emails whoever last changed the workflow's schedule.

Make ARENA_SEAL_KEY with this and paste the output in as the secret:

```bash
openssl rand -base64 32
```

Keep a copy in a password manager. If the key is lost, every sealed file is unreadable for good, and there is no way left to show a referee what the models saw. To open a sealed file on the Mac, put the key in `.env` too and run (with the real file name):

```bash
python3 -m arena.cloud unseal dryrun/live/sealed/2026-12-02/deal-120915.tar.gz.enc
```

Sealed folders and files are named by the Eastern date and time from December 3 on. Before that they used UTC, so the December 2 settle, which ran at 10:03 pm Eastern, is in `dryrun/live/sealed/2026-12-03/settle-030341.tar.gz.enc`. I left that file where it is.

Anyone with a copy of the repo can check every timestamp (`--practice` checks the practice hands):

```bash
python3 -m arena.cloud verify
```

FreeTSA's root certificate isn't in the usual certificate stores, so its fingerprint is pinned in `arena/cloud.py`, copied from FreeTSA's own tokens on November 29. Someone should compare it once with the root FreeTSA publishes on freetsa.org. The signing certificates run to 2037 (DigiCert), 2040 (FreeTSA) and 2036 (Certum), so tokens stay checkable long after the study.

To run a step by hand: the repo's Actions tab, "arena", Run workflow, then pick `test`, `verify`, `deal` or `settle`.

## Three things start the job

From November 30 to December 2, GitHub's own schedule started every run 12 to 22 hours late, so only December 2's hand was dealt before the open. A run started by hand (`workflow_dispatch`) skips that queue. Two outside timers now start it, and GitHub's schedule stays on as the third. The job deals each hand once at most, and `concurrency: arena` in the workflow makes runs wait in line, so three triggers can't deal twice.

| Trigger | Deal (Eastern, winter) | Settle | Notes |
|---|---|---|---|
| Cloudflare Worker `arena-trigger` | 6:07 and 7:07 am | 6:40 pm | Fires within a minute. UTC times, so an hour later in summer. |
| Hermes on the Mac | 6:40 am | 6:50 pm | Weekdays. Runs late if the Mac was asleep. |
| GitHub's schedule | 7:07 and 7:47 am | 6:37 pm | Often hours late. |

The Mac's deal does nothing after 9:25 am and its settle does nothing before 6 pm, so a Mac that wakes up late can't start a run at the wrong time. Its scripts are `~/.hermes/scripts/arena_deal.sh` and `arena_settle.sh`; the old ones that dealt on the Mac are in `~/.hermes/scripts/backup-2026-12-02/`. On December 2 at 10:03 pm the Mac started a real settle run this way, and it passed.

Hermes also sends two Telegram messages on weekdays, both read from the public repo by `python3 -m arena.status`. At 9:50 am: did today's hand lock, how many models answered, who sat out. At 8:15 pm: the scores of a hand whose five days ended that day. "NO HAND" means nothing reached the repo that morning, and the Actions tab has the log.

### Turning on the Cloudflare timer

The Worker is in `trigger/`. Until it's deployed, only the Mac and GitHub's schedule start the job. One script does it:

```bash
bash /Users/marlowecanelli/Developer/arena/trigger/setup.sh
```

It stops three times for you. First it opens a Cloudflare login in the browser: use the account that runs the Workers AI models and click Allow. Then it deploys the Worker. Then it opens GitHub's page for a fine-grained token: name `arena-trigger`, owner `marlowecanelli`, only the `arena` repo, Actions set to Read and write, nothing else, the longest expiry offered. Paste the token when the script asks. It doesn't show on screen, gets checked against GitHub, and goes to Cloudflare as the GITHUB_TOKEN secret. Nothing writes it to a file. If no other run is waiting, the script then starts a harmless `verify` run to prove the token can start the job.

The script prints the date the token runs out. Put it on a calendar, because when the token expires the timer stops and nothing tells you. Hermes and GitHub's schedule still start the job without it.

Done December 3, 2026. The token was made with a 1-year expiry, so it runs out around December 3, 2027. Make a new one before then and run `setup.sh` again.

Check it worked: the next deal shows up in the Actions tab at 6:07 am as a `workflow_dispatch` run, and the Worker's page on Cloudflare lists each firing under Cron Events.

Cost is $0 on the Workers free plan. The free plan also caps how many cron triggers an account has; this uses 3. I believe the cap is 5, but I didn't re-check it.

To test the Worker's code without deploying it: `node --test trigger/worker.test.mjs`.

## Before hand 1

1. A parent opens Cloudflare, NVIDIA and Cohere and puts the keys in `.env`.
2. Done November 29: rule 17 sizes from Hugging Face. GLM-5.3 Flash 321.3B over GLM-4.7 Flash 31.2B; Kimi K3.1 Pro 2.78T; MiniMax M3.1 Flash 220.5B holds because the bigger M3 (427B) isn't free anywhere checked. No holder changed.
3. Done November 29: the public repo exists, and a manual `test` run passed all 102 tests on GitHub's machine, token checks included. Still to do: put the secrets in. Add the seal key to `.env`, copy it into a password manager, then upload every name in `.env` as a secret:

   ```bash
   printf '\nARENA_SEAL_KEY=%s\n' "$(openssl rand -base64 32)" >> .env
   ```

   ```bash
   gh secret set -f .env --repo marlowecanelli/arena
   ```

   Run the second command again whenever a new key goes into `.env`.
4. Run three practice mornings in the cloud, Wednesday December 2 to Friday December 4. They're the rule 24 check that the job works and the rule 18 check of which models reply. Done December 2: Hermes on the Mac no longer deals or settles itself. It only starts the cloud job, so there's one deal a morning and one `dryrun/live/` folder (two deals would spend the free quotas twice, and Cloudflare's 10,000 neurons won't cover two). All three were clean: December 2 locked at 6:08 am, December 3 at 7:27 am and December 4 at 6:32 am, so hand 1 is Monday, December 7.
5. Set each slot's `role` in `players.json` from those three mornings, then freeze. Done December 4 (see the lineup below). RULES.md and `arena/analysis.py` freeze when hand 1 locks.

## What has not been tested

- Tiingo, EDGAR and two models ran live on November 10. The first run broke three things, all fixed: Morgan Stanley's note-offering documents crowded its earnings filings off the list, bank revenue used a tag the code didn't read, and the token estimate was off by more than double.
- Of the 11 practice mornings from November 12 to 27, 6 were skipped, 5 of them because the Mac was asleep or offline. That's why the job has to run in the cloud.
- On the afternoon of December 4, all 14 models answered a full rehearsal deal: December 4's hand dealt again into a scratch folder, with the clock held at 6:10 am and the hand-1 roles. Qwen, now streamed, answered on its third try, and again on its second in a Cloudflare-only rerun. Its one logged failure was a stream Cloudflare closed early, so expect Qwen to miss some mornings. Streaming has never run on a scheduled morning. Mistral answered that afternoon after failing all three mornings, so afternoon results may not hold at 6:07 am. Every failed try is now written into the hand record (`failed_tries`).
- The scheduled runs started November 30. GitHub ran each one 12 to 22 hours late through December 2, which is why three things start the job now. The secrets and the job's own push work: December 2's hand locked at 6:08 am and wasn't excluded.
- The Cloudflare timer was deployed December 3 and its token started a real `verify` run that passed. Its 6:40 pm settle on December 3 and its 6:07 am deal on December 4 both fired on time.
- The results page has only been built from practice hands. Its official-hand layout is tested with a copied practice hand, not a real one.
- GitHub turns off schedules in a public repo after 60 days with no activity. The job commits every weekday, which should count, but I haven't confirmed that commits made by the job itself count.
- FreeTSA is a free service with no uptime promise. It was down for hand 1 on December 7 ("Error during serial number generation"), so hand 1 counts on DigiCert's token alone. Certum was added for later hands (amendment A1), so two services still sign when one fails. IdenTrust (http://timestamp.identrust.com) also verified on a Mac in the December 7 test and is the spare if one of the three goes for good.
- 8-K text is taken from the main document only. The press release attached as exhibit 99.1, which holds the earnings numbers, is not in the packet yet.
- The holiday calendar is worked out from the exchange's rules and checked for 2026 to 2028. It can't know about an unscheduled closure, so scoring reads its dates from the price data.

## The results page

[marlowecanelli.github.io/arena](https://marlowecanelli.github.io/arena/) is `docs/index.html`, served by GitHub Pages from the `docs` folder on `main` (turned on December 2). `arena/site.py` builds it from the hand and result files, and the cloud job rebuilds and commits it after every deal and settle. To rebuild it on the Mac: `python3 -m arena.site`.

It shows the five stocks, each player's split and reasoning, and returns. No prices. Until hand 1 it shows practice hands; after that, official hands get the standings and the full cards, and practice shrinks to a table. Standings sort by d, the score against the equal split, and leave out any hand rule 8 excluded. The page has no clock in it, so a run that changes no hand changes no page and commits nothing. If building it fails, the job prints a warning and still pushes the hand.
