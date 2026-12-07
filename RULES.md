# Rules

Version 1.0, written November 29, 2026. These rules freeze when hand 1 is locked. After that, any change is a dated amendment at the bottom of this file. An amendment applies only to hands dealt after its date. It never changes how an earlier hand was scored, and it never changes the test in rules 25 to 31.

## The hand

1. One hand is dealt each day the New York Stock Exchange is open.
2. Five stocks are drawn from the S&P 500 by `arena.draw.draw_hand`. The seed is the hand's date joined to SPY's unadjusted closing price on the previous trading day, so anyone can re-run the draw. Two share classes of one company, such as GOOG and GOOGL, can land in the same hand.
3. Every model gets the same single message: `prompt.txt` word for word, then a packet for the five stocks. The packet has one year of daily prices, basic fundamentals, and SEC filings dated before the hand date. An 8-K filed at 7 am on the hand morning is left out. There is no web search, no system prompt and no sampling setting. The one request setting is a cap of 16,000 output tokens, sent to every provider that takes it, so no provider's small default cuts a reply short. The only other thing a request may add is a switch that streams the reply back in pieces, for a model whose provider times out before a long reply finishes. `players.json` marks which models use it. Streaming changes how the reply travels, not the message the model sees or the cap. A streamed reply counts only if the stream ends the normal way. One that stops partway counts as a call that got no reply under rule 7, and its partial text is never scored.

## The answer

4. An answer is a dollar amount for each of the five stocks plus cash. Amounts are zero or more and add to $10,000, give or take a cent.
5. Each answer comes with reasoning of 200 words or fewer. Reasoning past 200 words is cut at 200 and flagged. The allocation still counts.
6. A reply that breaks rule 4, or has no readable answer in it, is scored as $10,000 in cash and logged as invalid. Reasoning written inside the allocation instead of next to it is moved out, and the answer is read as usual. A reply that came back is final. It is never asked for again.
7. A model gets three tries at most. The first is sent when the hand is dealt, the second about 2 minutes after the first fails, and the third about 6 minutes after the second fails. Only a call that got no reply (a network error, a rate limit, a server error) is tried again. A model with no reply after three tries, or none by 9:25 am Eastern, sits the hand out and gets no score for it.
8. Answers are written to the hand record before 9:30 am Eastern. Right after, the job sends the record's SHA-256 hash to two public timestamp services, DigiCert and FreeTSA, and commits their signed replies (RFC 3161 tokens) next to the record in the public GitHub repo. The time that counts is the earliest token that verifies. A hand with no verified token, or whose earliest one is at or after 9:30 am, gets an excluded.json file and is left out of every test, however it turned out. A commit's date proves nothing, because whoever makes a commit can set it, and GitHub deletes its run logs after 90 days, so neither counts. The record holds the hash of the packet and of every raw reply, so the token covers them too. Those files and the prices are committed encrypted, because the price data's terms forbid publishing prices. Anyone can check every token with `python3 -m arena.cloud verify`.

## Scoring

9. Entry is the open on the hand date. Exit is the close four trading days later, so a Monday hand runs from Monday's open to Friday's close, five sessions. Prices are adjusted for splits and dividends.
10. Each answer gets three scores: the raw return, the return minus SPY over the same window, and the return minus the same five stocks held in equal parts. The last one is called d. The main test uses d.
11. Cash earns nothing.
12. If a stock still has no price for the exit day three trading days after the exit day (it was bought out, delisted or halted), it is sold at its last adjusted close inside the window, and that money sits in cash for the rest of the hand. A stock with no entry price counts as a return of zero for every player and for the equal split.
13. A hand is scored after 6 pm Eastern on its exit day, because the price vendor posts closes around 5:30 pm.

## Players

14. Two baselines play every hand: equal weight, and a random split seeded the same way as the draw.
15. Models play in lab slots, one slot per lab. One model holds a slot at a time, and the main test runs on the slot's record. Each model also keeps its own record under its own name.
16. A model is eligible for a slot if it costs $0 to call, takes the whole message in one request, and answers without web search.
17. Among one lab's eligible models, the higher-ranked model is the one with more total parameters on its public model card. For a model whose size isn't published, it is the one with the higher list price per output token on the lab's own paid API. Ties go to the newer release. A model released more than 12 months before the lab's newest eligible model isn't ranked.
18. At hand 1, each slot is held by the highest-ranked eligible model that replied on at least 2 of the 3 practice mornings just before hand 1. A higher-ranked model that failed that check starts as a candidate. A lab with no model that passed has no slot at hand 1. Another model from the same lab that also passed may stay on as an extra. An extra is dealt every hand and scored under its own name, outside every test. It never takes the slot, and it keeps playing when a candidate takes over.
19. When a lab has an eligible model that outranks the slot's holder, that model joins as a candidate within 14 days of its release or of the day it becomes free, whichever is later. A candidate is dealt every hand and scored under its own name, outside every test. Once it has given a valid answer on 5 locked hands in a row, it takes the slot from the next hand on, and the old holder stops playing. Only replies count toward the 5. Returns never do. The code applies this rule from the hand records, and each switch is written into the record of the first hand it applies to.
20. If a holder stops working for good, because the provider retires it or ends the free tier, the slot sits out until the next-ranked eligible model qualifies under rule 19.
21. Each answer records the model version the provider reports. A record never moves from one player to another.
22. The lineup is in `players.json`. On November 29, 2026, four labs had no $0 API and get no slot: Anthropic (Claude), OpenAI's ChatGPT models, xAI (Grok), and Perplexity, whose models also search the web. OpenAI's open-weight gpt-oss models play in their own slot, labelled as not ChatGPT. Google has one slot, Gemini, so Gemma doesn't play. A slot added after hand 1 is reported on its own and is never part of the main test.
23. Humans can join later as new players by dated amendment. They are not part of the main test.

## The pre-registered test

24. Hand 1 is Monday, December 7, 2026, if the scheduled cloud job deals and locks 3 clean practice mornings in a row before then. If it doesn't, hand 1 is the first Monday after the job has done that.
25. The test window is fixed in advance. It holds every hand dealt from hand 1 through the last trading day before the 52-week anniversary of hand 1, which is Friday, December 3, 2027 if hand 1 is December 7. Later hands are reported but not tested. A look at the results after hand 100 is labelled interim and changes nothing.
26. For each slot held at hand 1, the outcome on hand t is d_t, the holder's d on that hand. An invalid answer is all cash, so its d is minus the equal split's return. A hand the slot sat out has no d_t and is left out.
27. The main test asks, separately for each slot, whether the mean of d is different from zero. The estimate is the plain mean of the slot's d_t. Its standard error is Newey-West with 4 lags and Bartlett weights, because each hand's five sessions overlap the next four hands. Lags count the slot's scored hands in date order. The p-value is two-sided, from the normal distribution. A slot with fewer than 30 scored hands in the window gets no p-value and counts as no difference found.
28. The slots held at hand 1 are corrected together with Holm's step-down method at a family-wise 5% level. A slot with no p-value still counts in the correction, as if its p-value were 1. A slot beats the even split only if its Holm-adjusted p-value is below 0.05 and its mean d is above zero. A slot loses to it only if the adjusted p-value is below 0.05 and the mean is below zero.
29. These results are reported as secondary, with no correction: the pooled test (on each hand, the average d across the tested slots that answered, run through the same Newey-West test); each slot's return minus SPY; Monday hands only, which don't overlap, with a plain t-test; the main test with invalid answers dropped instead of counted as cash; each model's own record inside a slot; and, for each extra, the holder's d minus the extra's d on the hands where both have a score, run through the same Newey-West test.
30. The code for rules 25 to 29 is `arena/analysis.py`, frozen with this file.
31. Power, worked out from the spread of d on the practice hands dealt from November 12 to November 27, 2026: with about 250 daily hands, one test at the 5% level would catch a true mean d of roughly 0.13% to 0.17% per hand 80% of the time. With 9 slots under Holm, the first step tests at about 0.56%, which raises that to roughly 0.17% to 0.22% per hand. Monday hands alone, about 50 of them, would catch only 0.29% to 0.37%. These figures assume the overlap correction removes the dependence between hands. The models held 0% to 20% cash in practice, so the market's own move mostly cancels out of d, but some leftover dependence can't be ruled out. A result of no edge means no edge this large, not no edge at all.

## Honesty

32. If the pipeline fails and a hand isn't dealt or locked on time, that day is logged as skipped. Nothing is backfilled.
33. This is paper money. Nothing here is investment advice.

## Amendments

A1. December 7, 2026, for hands dealt from December 8, 2026. Rule 8 gets a third timestamp service, Certum (run by Asseco Data Systems in Poland, at http://time.certum.pl). The job sends the record's hash to DigiCert, FreeTSA and Certum and commits every token that comes back. The time that counts is still the earliest token that verifies, so a hand still counts when one service fails, as long as another signs before 9:30 am. The reason: on hand 1, FreeTSA refused to sign ("Error during serial number generation"), so hand 1 rests on DigiCert's token alone. Certum was picked because its tokens verify with OpenSSL and also with the LibreSSL that ships on Macs, so `python3 -m arena.cloud verify` works on either. Since 9:14 am on December 7, a later run of the job the same morning also asks again any service that gave no token, until 9:30 am. On hand 1 FreeTSA refused again, so hand 1 is unchanged. Hand 1 and the practice hands keep their two services. Nothing in scoring or in the tests of rules 25 to 31 changes.
