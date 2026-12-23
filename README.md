# AI Forecaster

Can a small, free AI on a home PC predict the news? And does it know when it's unsure?

This project tries to find out. Every day it picks 5 real questions about the coming two weeks, reads the news, and locks in a probability before the outcome is known. Later it looks up what happened and scores itself.

Everything runs locally and costs nothing. The AI is Qwen3 8B, running in LM Studio.

**Results so far: 15 questions locked, 1 decided. Too early to judge.** (December 23, 2026)

This is research only. It has no betting, no trading and no account connections.

![The home page of the app](docs/home.png)

## The first 10 forecasts

These were locked on December 21 and 22, 2026. Each number is the chance of "yes".

v3 is the main version. v1 and v4 are other versions that answer the same questions, so I can compare them. The market column is the price on Polymarket or Manifold when the forecast was locked. The AI never sees it.

| Question | v3 (main) | v1 | v4 | Market | Closes |
|---|---|---|---|---|---|
| [Will Core PCE be 0.2% in November?](https://polymarket.com/event/core-pce-mom-november-2026) | 45% | 35% | – | 56.5% | Dec 23 |
| [Will Jensen Huang's exit from Nvidia be announced?](https://polymarket.com/event/jensen-huang-out-as-nvidia-ceo-again-byptptpt) | 10% | 5% | – | 1% | Dec 31 |
| [Will the next GPT Sol (6.3+) be released?](https://polymarket.com/event/next-gpt-sol-6pt3-released-byptptpt) | 20% | 10% | – | 9% | Dec 25 |
| [Will a fourth Millennium Prize problem be solved?](https://manifold.markets/ms/will-a-fourth-millennium-prize-prob) | 15% | 10% | – | 14% | Dec 31 |
| [Will the Israel and Iran ceasefire continue?](https://polymarket.com/event/israel-x-iran-ceasefire-continues-throughptptpt-20260716224448963) | 95% | 70% | – | 97% | Dec 25 |
| [Will Japan's November unemployment rate be 2.4%?](https://polymarket.com/event/november-unemployment-rate-japan) | 35% | 45% | 45% | 48% | Dec 24 |
| [Will Kimberly Powell's exit from Nvidia be announced?](https://polymarket.com/event/nvidia-vp-kimberly-powell-announced-resignation-or-removal-byptptpt) | 30% | 5% | 45% | 3% | Dec 31 |
| [Will the next Meta Muse Spark model be released on December 23?](https://polymarket.com/event/next-muse-spark-model-1pt4-released-onptptpt-20261201) | 35% | 1% | 35% | 24% | Dec 23 |
| [Will there be a hantavirus pandemic in 2026?](https://manifold.markets/bagofsprite/hantavirus-pandemic-in-2026-polymar) | 8% | 1% | no evidence | 1% | Dec 31 |
| [Will Ukraine target Moscow on December 23?](https://polymarket.com/event/will-ukraine-target-moscow-on-december-2026) | 8% | 5% | 5% | 99.9% | Dec 23 |

Some questions are shortened here. v4 joined on the second day, so it has no answer for the first five.

The Moscow question was probably already decided when it was locked. See [What didn't work](#what-didnt-work). It stays in the record and it will count.

## How it works

1. **Collect.** It reads open questions from Polymarket and Manifold. A question must close within 14 days and have clear rules. Sports, vague questions and near-duplicates are dropped, and every reason is logged.
2. **Research.** It gathers recent articles from news feeds. It saves each link, the publication date and the time it was retrieved.
3. **Forecast.** The AI writes how often this kind of thing happens, the case for yes, the case for no, and a probability. It does this 5 times. The middle answer counts.
4. **Lock.** The forecast is saved with a timestamp and a hash, before the outcome is known.
5. **Score.** Each day it looks up the official results on the site the question came from and updates the scores.

## The rules

I set these before any result was known.

- The AI never sees the market's probability. Articles that quote it are filtered out.
- The market price is saved when the forecast is locked, for comparison only.
- There is no testing on past events, because the AI may already know the answers.
- Failures, canceled questions and bad forecasts are logged and stay visible.
- Text from articles is treated as data. The AI is told never to follow instructions in it.
- The sample size is always shown. Under 50 decided questions, the label is "Too early to judge."
- A version is frozen once it has locked a forecast. Any change to it becomes a new version.

## How the scoring works

**Brier score.** This measures how far a forecast was from what happened. If the AI says 80% and it happens, the score is 0.04. If it doesn't happen, the score is 0.64. The scores are averaged, and lower is better. 0 is perfect.

**What it has to beat.** Always saying 50% scores 0.25, so a useful forecaster has to do better than that. The AI is also compared with always saying no, and with the market.

**Did it beat the market?** Both get a Brier score on the same questions. The lower average wins. The app shows who is ahead, and says it's too early to judge until 50 questions are decided.

**Calibration chart.** This shows whether its confidence can be trusted. When it says 70%, the thing should happen about 70% of the time.

## How the records are protected

Each record holds a hash that covers the record before it. If anyone changes an old forecast, every hash after it stops matching. The database also blocks edits and deletes.

The owner of a PC can always get around that. So the hashes are copied to the `proof` folder, which I push to GitHub. After that, a rewritten record no longer matches the public copy.

There are two limits:

- **The proof counts from the push.** The times written in the files come from my own PC. A forecast is only proven to be early if its hash was pushed before the result was known.
- **The hashes don't show the forecasts.** They only prove that a record wasn't changed later. The full records stay on my PC, because they hold data from other sites.

## The three versions

All of them answer the same questions.

| Version | What it does |
|---|---|
| v1 | The first version. A simple prompt and the shared articles. |
| v3 (main) | Also describes the situation now and commits to a yes or no leaning. Answers that contradict themselves are rejected. |
| v4 | Gathers its own evidence. It adds official statistics, 28 more news feeds and Wikipedia. Python works out how often things happened before, and rejects answers with made-up numbers or sources. With no article and no past data, it makes no forecast. |

v2 was stopped before it locked anything. v3 stays the main version. I named it before any result was known, so I can't pick the winner afterwards.

**v5 is an unfinished experiment and is not in use.** It thinks before it answers and looks for news on the question itself. In trials, its checks rejected too many of its answers. It has never locked a forecast, and it isn't in any score. The code is here, but v5 stays off until the conditions in [PLAN.md](PLAN.md) are met.

## What didn't work

- **Making v3 better than v1.** I tried both on 10 made-up situations with known answers. They tied, with 9 of 10 right and the same Brier score of 0.093. Both missed an event that had already happened.
- **Noticing that something already happened.** v4 has a check for this. On 6 real events that had already happened, it caught 2.
- **Noticing that something can no longer happen.** On made-up cases, the AI was right only 4 times out of 9. That answer is now saved as a note and never used.
- **The Moscow question.** It asked about December 23. It was locked at 9:24 PM Eastern on December 22, when it was already December 23 in Moscow. The market stood at 99.9%. Questions about a single day are now skipped once that day has begun anywhere in the world.
- **v2's "about even" option.** It made a check reject good answers, so I replaced the whole version.
- **Some data sources.** GDELT refused or timed out on every request. The terms of Kalshi and FRED don't allow this kind of use, so neither is used.

## Limitations

- **It's a small AI.** It misreads rules, makes up how often things happen, and has favorite numbers. It gave 45% for Core PCE in 4 of the 5 locked answers.
- **The 5 answers aren't 5 opinions.** They come from the same model, prompt and articles, so they share the same mistakes.
- **The news is thin.** It mostly reads headlines and short summaries. Some forecasts had no useful article at all. For v3 and v1, that means a guess.
- **Runs can't be repeated exactly.** The same settings can give a different answer.
- **The questions aren't a fair sample of the world.** They are whatever Polymarket and Manifold are asking, and many are about the same few topics.
- **The first results will mostly be luck.** Even 50 questions is a small sample.

## The app

Double-click the Desktop shortcut to see the forecasts, the scores and what happened each day. Click a forecast to see its reasoning and sources. The app shows v3, the main version. v1 and v4 run in the background.

![A forecast with its reasoning](docs/forecast.png)

You can also ask your own question:

1. Type it in plain English. If it's vague, the AI suggests clearer versions with a deadline.
2. Pick one, edit it or write your own. Nothing is forecast until you approve the wording.
3. Add your own prediction first if you like. Both scores are tracked.
4. The AI researches it, forecasts it and locks it.
5. After the deadline it looks for the result and asks you to confirm it.

"If X, then Y" questions are only scored if X happens. Opinions get an answer but no score. Your questions are scored separately from the automatic ones.

## Set it up

You need Windows 11, Python 3.11 or newer, and [LM Studio](https://lmstudio.ai) with the model `qwen/qwen3-8b`. I run it on a graphics card with 8 GB of memory and 16 GB of RAM.

```powershell
cd C:\Scripts\ai-forecaster
```
```powershell
py -m venv .venv
```
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

**If you copied this project,** delete the two files in the `proof` folder before your first run. They belong to my records. Yours will be created for you.

Add the Desktop shortcut:

```powershell
.\scripts\install_shortcut.ps1
```

Turn on the daily run:

```powershell
.\scripts\schedule.ps1
```

It runs at 9:00 AM, or within about 5 minutes of signing in if the PC was off. If the PC is hibernating, Windows can wake it at 9:00. It starts LM Studio if needed and waits if you are playing a game. If the AI can't start, it logs the error and makes no forecast. Add `-Remove` to either script to undo it.

## Commands

Each one starts with `.\.venv\Scripts\python.exe -m forecaster`.

| Command | What it does |
|---|---|
| `daily` | Does today's run if it is due |
| `daily --status` | Shows how recent days went |
| `locked` | Lists every locked forecast |
| `score` | Shows the scores and what isn't scored yet |
| `outcomes` | Looks up official results now |
| `verify` | Checks that no locked record was changed |
| `collect --dry-run` | Shows which questions it would pick, without saving |

[PLAN.md](PLAN.md) has the full history of the decisions, including the failed attempts.

## Sources and credits

The `data` folder is never published. It holds articles and question data that belong to others.

- **Questions and prices:** [Polymarket](https://polymarket.com) and [Manifold](https://manifold.markets).
- **News:** 54 public feeds, listed in [config.py](forecaster/config.py). v5, which is not in use, also reads the topic and search feeds in [topics.py](forecaster/topics.py).
- **Similar past questions (v5 only, not in use):** results of finished Polymarket questions. Only how they ended is used, never their prices.
- **Wikipedia:** text used under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **US official data:** Bureau of Economic Analysis, Bureau of Labor Statistics, Federal Reserve H.15, FDIC and NASA GISTEMP. Past values are fetched on the day of each forecast. "BLS.gov cannot vouch for the data or analyses derived from these data."
- **Federal Reserve Bank of Cleveland:** [Inflation Nowcasting](https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting), for noncommercial use.
- **OECD:** monthly unemployment rates, used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Statistics Canada:** Adapted from Statistics Canada, Gross domestic product by industry, using the latest release at the time of each forecast. This does not constitute an endorsement by Statistics Canada of this product.

None of these organizations are involved in this project.

Thanks for reading! Please let me know if you find a mistake.
