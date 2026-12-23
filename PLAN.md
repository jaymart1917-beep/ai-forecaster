# AI Forecaster: plan

Stop after each phase, show the results, and wait for an OK before starting the next one.

| Phase | What | Status |
|---|---|---|
| 1 | Question collector | Done |
| 2 | Research and forecasting | Approved |
| 3 | Locking, outcome checking and scoring | Approved |
| 3b | Forecast version v4 (better data) | Approved 22 Dec 2026, added beside v3 and v1 |
| 4 | Daily run | Approved 22 Dec 2026 |
| 5 | Desktop dashboard | Approved 22 Dec 2026 |
| 6 | README | Approved 22 Dec 2026 |

## Phase 3: locking, outcomes and scoring
- Lock each forecast with a timestamp and hash. Block edits and deletes, and make tampering detectable.
- Save the market's probability at lock time, for comparison only. Never show it to the model.
- Record the official outcome, including canceled questions, and score with Brier.
- Baselines: always 50%, the market, and always No (proposed addition).
- Show the sample size everywhere. Under 50 resolved questions, label results "Too early to judge."
- Tests for locking, scoring and outcome handling.
- Design the locked-forecast storage so Phase 5's own questions fit without changing locked records: where the question
  came from, my own prediction, no market price, and the outcomes "Condition not met" and "Opinion, not scored".

Decided 21 Dec 2026, before any outcome was known:
- v3 is the main version and v1 the challenger. Both forecast the same questions from the same articles.
- v4 joined as a second challenger on 22 Dec 2026, before it had locked anything. It forecasts the same questions but gathers its
  own evidence. When its check says a question is already settled, no version forecasts that question.
- v4 is frozen: any edit to `checks.py`, `evidence.py` or `relevance.py` now needs a new version (v5). Only the code that reads
  official pages and news feeds may be repaired.
- A locked version is frozen. Any change to a prompt, setting or evidence rule becomes a new version.
- After each run the newest hash is added to `proof/anchors.jsonl` (same approach as agent-audit-ledger). The user pushes it to
  GitHub; nothing here commits or pushes. The proof counts from the push, so push before the question is decided.
- The lock step checks the site's official status only. For the first five locks the news was also checked by hand, and none
  had been decided. v4's "already happened" check should do that automatically.
- Every forecast saves its version name, prompt, model settings and sources. New versions and a future "Deep Forecast"
  mode add records and never change old ones.

## Phase 3b: v4, better data instead of prompt tweaks
Build after Phase 3 works.
- Real past values from free official sources such as FRED or BEA, with base rates calculated in Python. If there's no
  data, say "no base rate found."
- At least 3 relevant sources per question, or a "Weak evidence" label.
- No "below 50" rule.
- A stronger check for events that already happened, since v1 and v3 both missed that case.
- Show v4 on new questions before adding it to the daily run.

Data sources, checked 21 and 22 Dec 2026:
- FRED is not used. Its terms ban storing the data and using it with AI or machine learning, and it needs a key.
- Used instead, all free and without a key: BEA release pages, BLS, Federal Reserve H.15, FDIC, NASA GISTEMP, OECD and
  Statistics Canada. Wikipedia and 28 more news feeds (v4 only) supply articles.
- To credit in the README: every agency above, OECD (CC BY 4.0), Statistics Canada (Open Licence), Wikipedia (CC BY-SA), and
  the sentence "BLS.gov cannot vouch for the data or analyses derived from these data."
- BEA figures are as first published. OECD and Statistics Canada figures include later revisions.

"Already happened" check:
- The model reads the articles three times and must quote its proof. Python confirms the quote, the article and the date.
- First try on 12 invented cases: 8 right, 1 missed, 3 false alarms. A second "referee" step was added and 12 more cases were
  written before running it. It did not remove the false alarms: 3 of 3 stayed, and the new cases added 2 more.
- Across all 24 cases, "it already happened" was right 7 times out of 7 with no false alarms (the referee stopped one wrong
  reading). "It can no longer happen" was right only 4 times out of 9.
- So only a confirmed "it already happened" skips a question. "It can no longer happen" is saved as a note and never shown to the
  forecaster. This rule was chosen after seeing all 24 cases, so it still has to prove itself on real questions.

First trial on six new questions (22 Dec 2026), not approved. What went wrong:
- It wrote "No base rate found" when there was one, copying the phrase from its own instructions.
- It missed Statistics Canada's early GDP estimate.
- The model threw out four good MERS articles, and did so again after the filter was loosened.
- Some replies got a trend backwards, or treated "my articles do not mention it" as "it did not happen".

Approved fixes, 22 Dec 2026:
- Python picks the relevant articles by matching key names and words (`relevance.py`). The model can doubt one, not remove it.
- Official releases are read directly (`official.py`): Statistics Canada's early GDP estimate, with a base rate from how far past
  estimates were off, and the Cleveland Fed's inflation nowcast (noncommercial use, credit it in the README).
- Python writes the base rate. Moving more than 5 points from it needs a named article.
- Python rejects a reply that uses a number found in none of its sources, cites a missing article, gets the trend backwards,
  treats silence as proof, or clearly contradicts its own leaning (`checks.py`). Up to 3 spare runs replace rejected ones.
- v4 is never told to stay above or below 50. A reply is only rejected when it is more than 10 points on the wrong side.
- Second trial, 22 Dec 2026: on six real events that had already happened, the check caught 2. It missed Starship (the referee was
  wrong), Crimean Bridge (the model gave the date of an earlier strike) and two maths questions (no useful article). It wrongly
  skipped none of the 11 open questions tried so far.
- Second trial, five new questions: official data and article picking worked. With no articles and no base rate, v4 still gave 0%
  on a Russia-Ukraine meeting. Approved 22 Dec 2026: with no article and no base rate, v4 makes no forecast. That is
  locked as "no evidence", without a number, and shown in the scores as unscored.
- Known limit: these checks cannot catch a reply that misreads the rules. The median of five covers for one such reply.

## Phase 3c: v5, thinking first and better starting points (UNFINISHED EXPERIMENT, NOT IN USE)
Set aside by the user on 23 Dec 2026. v5 has never locked a forecast and is not in the daily run, which stays v3, v1 and v4.
v5 may only come back when all three are true:
1. The existing versions have 50 decided questions, so we know what actually needs fixing.
2. Under 10% of its answers are rejected on at least 10 fresh questions.
3. It is written down why answers get rejected, and whether that pushes the results in one direction.

Where it stands: in trials of the final design on 6 questions, 20 of 45 answers were rejected (44%), and one question got no forecast. Rewording
the rules did not help (8 of 15 after it). The cause and any effect on the numbers have not been studied. No model tests until
the user says so.

Asked for and built on 23 Dec 2026. When it was built, one question had been decided. Its rules come from known weak spots, not from fitting market prices.
- Thinks first (`llm.think`), then answers. A fixed reply format switches the model's thinking off, so these are two requests.
- Searches for news on the question itself (`topics.py`): topic and search feeds of publishers whose robots.txt allows it. GDELT
  refuses nearly every request, and Google News allows its feed in personal feed readers only, so neither is used.
- Starting point (`kinds.py`, `past.py`): when no official past values exist, how often questions of the same kind ended in YES,
  counted from about 4,500 questions that finished in the last year and were still open with as many days left. Only results are used, never prices,
  and no model answers those questions, so this is not a backtest.
- With weak evidence, Python moves the number halfway back to the starting point (`wider.py`).
- Changed on 23 Dec 2026 after its first trial, before it had locked anything. It repeated its starting point in nearly every run, even with
  12 articles, because its rules forbade moving without a concrete step. Allowing it in the rules did not help: the model still copied the
  number (21% in all five accepted answers on one question). So a starting point from similar questions is now hidden from the model. It
  makes its own estimate, and Python averages the two halfway on the log-odds scale. Official past values are still shown. The starting point also leans on how long a question had been open and on similar wording.
  Checked on 998 past questions, each using only results known at the time: Brier score 0.146 instead of 0.159, and well calibrated. No model
  and no market price was involved in that check.
- Known limits: the kinds are still broad, and the halfway average is a judgement made before any v5 result, not a measured best value.
- `kinds.py` and `wider.py` are part of v5's fingerprint once it has locked a forecast. `topics.py` and `past.py` may be repaired.

## Phase 4: daily run (Windows Task Scheduler)
- 5 new forecasts a day, plus outcome checks.
- First, check that LM Studio's `lms` command-line tool works on this PC.
- Use `lms` to start the server and load `qwen/qwen3-8b` automatically.
- Unload the model when the run finishes. If it was already loaded before the run, leave it loaded.
- If a game is running, wait and try again later.
- If a scheduled run is missed, run it as soon as the PC is back on.
- If LM Studio or the model can't start, log a clear error and skip that run. Never make up a forecast.

Seen so far, to confirm in Phase 4:
- `lms ps`, `lms load` and `lms unload` worked. `lms load --estimate-only` hung, so every `lms` call needs a time limit.
- The model runs on the processor. A copy loaded fully on the graphics card was slower.

Built 22 Dec 2026:
- `scripts/schedule.ps1` turns the Windows task "AI Forecaster Daily" on, or off with `-Remove`. It starts every 30 minutes and does
  nothing unless the day's run is due and unfinished, so missed runs, games and restarts are all handled by the next start.
- A day runs from 9:00 to 9:00 local time (`DAILY_HOUR`). Days missed completely are recorded as missed, not made up in bulk.
- Order: official results first (needs no model), then new questions, then up to 5 locked questions with v3, v1 and v4.
- Games: a visible window from a known game folder, Windows' own list of games, or a full-screen 3D program. Launchers and wallpapers
  do not count. The check runs before every model reply. If a game starts, the current question is dropped unlocked and redone later.
- LM Studio cannot start: logged, that day's forecasts are skipped. LM Studio crashes mid-run or another error: tried again, up to 3 times.
- Only what the run started is stopped again (model, server).
- First real run, 22 Dec 2026: 13 minutes for 5 questions (15 records), with the model on the graphics card.
- Found in that run: "Will Ukraine target Moscow on December 23?" was locked at 9:24 PM ET, when it was already 23 Dec in Moscow and the
  market stood at 99.9%. It was probably decided already. No article said so, so v4's check could not see it. The records stay and count.
  Fixed 22 Dec 2026, for later questions only: a question about one day ("on December 23") is skipped once that day has begun
  anywhere in the world, and this is checked again at locking. It uses the date only, never the market price. It cannot see a
  one-day limit that is written only in the rules and not in the title.
- Changed 23 Dec 2026: the task starts every 5 minutes instead of 30, as the first run after a shutdown began 27 minutes after sign-in.
  A second task, "AI Forecaster Wake", wakes a hibernating PC at 9:00. It cannot turn on a PC that was shut down.
- Seen 23 Dec 2026: the AI wrote 2.6 tokens a second instead of about 35. The graphics card's memory clock read 0 MHz under full load
  and 1742 MHz after a Windows restart, which fixed it. The PC had been started with Fast Startup, the likely but unproven cause: an earlier
  Fast Startup (20 Dec, 8 PM) ran at normal speed. Fast Startup was turned off on 23 Dec (HiberbootEnabled = 0). The daily run now times the AI after loading it and shows a warning when it is slow.
- Log: `data/daily.log`. Recent days: `python -m forecaster daily --status`.
- Starting LM Studio from fully closed: tested 22 Dec 2026, ready in 34 seconds. LM Studio itself stays open in the background afterwards.

## Phase 5: desktop dashboard
- A double-click desktop app with a Desktop shortcut, using the same approach as `C:\Scripts\agent-audit-ledger`.
  Read that repo first and don't modify it.
- Open forecasts, resolved results, calibration chart, and score against the baselines.
- Clicking a forecast shows its reasoning and sources.
- Simple, clean, easy for anyone to use, with subtle animations and a loading screen.

### "Ask your own question" box
Asking and rewriting:
- I type a question in plain English.
- If it's vague, offer 3 rewritten versions, each with a clear deadline and a clear way to decide the outcome. Use
  different deadlines or measures, and say in one line how each would be scored.
- I can pick one, edit it, or write my own. Never forecast until I approve the wording.

Forecasting:
- I can enter my own prediction before seeing the AI's. Track both scores.
- Run the same research and forecasting steps as the automatic questions, then show the probability, reasoning and
  sources.
- Lock it like any other forecast. When the deadline passes, look up the outcome and ask me to confirm it.

Special cases:
- "If X, then Y" questions: only score them if X happens. Otherwise mark them "Condition not met."
- Questions that can't be scored: still answer them, but label them "Opinion, not scored."

Scoring:
- Keep my questions' scores separate from the automatic ones, since they usually have no market price to compare against.
- Keep opinions and "Condition not met" questions out of all accuracy stats.

Built 22 Dec 2026:
- `app.py` (window), `app_ui/` (page), `forecaster/view.py` (what pages show), `forecaster/own.py` (your own questions).
  Shortcut: `scripts/install_shortcut.ps1`, or `-Remove`. Same approach as agent-audit-ledger: pywebview, no web server, offline page.
- Own questions use v3, v1 and v4 like the others, with origin "own" and no market price. They never count towards the 5 a day.
- Python checks every suggested wording: a real future date that matches the text, and a sentence on how it is decided.
- The one-day rule does not apply to own questions.
- After the deadline the daily run looks for the result. It is only a suggestion with a checked quote. The user confirms it, and a
  correction is added beside the old answer.
- The app and the daily run never use the model at the same time.

## Phase 6: README
- Method, results, limitations and what didn't work. The GitHub repo is created by hand.
- Never publish the `data` folder: it holds raw question data from Manifold and Polymarket.

### Phase 2 findings to report in the README
- The 5 runs per question are separate but not independent opinions: same model, prompt and articles, so same mistakes.
- The model reuses favourite numbers (45, 8, 15, 5). Core PCE gave 45% in all 5 runs, and again in all 5 with the "must be
  below 50" sentence removed, so that sentence was not the cause.
- Repeating a seed did not reproduce the same reply, so runs cannot be replayed exactly.
- Method v3 is not proven better than v1. On 10 invented situations with known answers they tied: 9 of 10 right, Brier
  0.093 each, both missing the same case (an event that had already happened).
- Method v2's "about even" option made the contradiction check reject good answers. It was stopped and replaced.
- GDELT refused or timed out on every request.
