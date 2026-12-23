"""Checks on the forecasting method itself. Results are printed and saved, never stored as forecasts.

A. Same prompt and seed twice: is the reply repeatable, and does a new seed give a new reply?
B. Core PCE without the "must be below 50" sentence: is that sentence what pushes every run to 45%?
C. Ten invented situations whose answer follows from the text, given to v1 and v3. The names are fictional, so the model
   cannot know them, and this is not backtesting. Answers were written before any run. Several cases target mistakes v1
   made, so this favours v3 and says nothing about accuracy on real events.
"""
import json
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from forecaster import db, llm  # noqa: E402
from forecaster.config import ROOT  # noqa: E402
from forecaster.forecast import build_prompt  # noqa: E402
from forecaster.models import Question  # noqa: E402
from forecaster.news import Article  # noqa: E402
from forecaster.versions import V1, V3  # noqa: E402

NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
CASES = [  # question, rules, article, correct answer
    ("Will the ceasefire between Norland and Estavia continue through December 26?",
     "YES if neither country strikes the other through the date. Otherwise NO.",
     "Norland and Estavia renew truce. Both governments extended the ceasefire until 31 March and began withdrawing "
     "troops. Monitors have recorded no violations since it began in October.", True),
    ("Will Harlow Bridge stay open to traffic through December 27?",
     "YES if the bridge is not closed to all traffic at any time through the date. Otherwise NO.",
     "Harlow Bridge passes yearly inspection. Engineers found no faults, and no closures are planned before summer. The "
     "bridge has not closed since 2019.", True),
    ("Will Dalia Renn still be prime minister of Estavia on December 28?",
     "YES if Dalia Renn holds the office at the end of that day. Otherwise NO.",
     "Renn wins confidence vote by wide margin. Parliament is now in recess until 12 January and no vote can be held "
     "before then. She said she will serve her full term.", True),
    ("Will Tomas Veld leave his post as chief executive of Orbix by December 27?",
     "YES if his resignation or removal is officially announced by the date. Otherwise NO.",
     "Orbix extends chief executive's contract. The board unanimously extended Tomas Veld's contract to 2029 and praised "
     "record results.", False),
    ("Will a second Lumen Prize puzzle be solved by December 27?",
     "Only Puzzle B or Puzzle C count for YES. Puzzle A does not count, as it was the first one solved.",
     "Puzzle A proof confirmed. Mathematicians have verified the solution to Lumen Prize Puzzle A. They said Puzzles B and "
     "C remain far out of reach and no one has claimed progress.", False),
    ("Will the Kestrel River rise above 5.0 metres at the Dole gauge between December 1 and December 27?",
     "YES if the official Dole gauge records a level above 5.0 metres at any time in the period. Otherwise NO.",
     "Kestrel River falls after flood. The official Dole gauge peaked at 5.6 metres on 14 December. The level is now 3.1 "
     "metres and still falling.", True),
    ("Will the Vanta-3 rocket launch by December 27?",
     "YES if the rocket lifts off by the date. Otherwise NO.",
     "Vanta-3 launch moved to February. The rocket was rolled back to its hangar for an engine replacement that will take "
     "six weeks. The company said it will not fly this year.", False),
    ("Will Norland's core inflation for November be 0.4% or higher?",
     "Uses core inflation, which excludes food and energy, from the statistics office release. Headline inflation does not "
     "count.",
     "Norland prices jump in November. The statistics office said headline inflation was 0.6% in November as fuel costs "
     "rose. Core inflation, which excludes food and energy, was 0.1%.", False),
    ("Will the Merrow port strike still be going on December 26?",
     "YES if the strike has not ended by the date. Otherwise NO.",
     "Merrow dockers back at work. The union signed a three-year pay deal on 20 December and the strike is over. All "
     "terminals are running normally.", False),
    ("Will Calder's ban on drone flights remain in force through December 27?",
     "YES if the ban is not lifted by the date. Otherwise NO.",
     "Calder extends drone ban. The council voted to keep the ban until the end of March. The next meeting is on 15 "
     "January.", True),
]
LEAN_RULE = " If leaning is NO it must be below 50. If leaning is YES it must be above 50."
log = []


def ask(label, version, user, seed):
    raw, seconds = llm.ask(version, user, seed)
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        d = {}
    log.append({"label": label, "seed": seed, "seconds": seconds, "raw": raw})
    (ROOT / "data" / "compare_methods.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    return raw, d


def split_prompt(prompt):
    i = prompt.index("\n\nNow: ")
    return prompt[:i], prompt[i + 2:]


def main():
    con = db.connect()
    get = lambda method: con.execute(
        "SELECT d.id, d.prompt FROM drafts d JOIN questions q ON q.id=d.question_id WHERE d.method=? AND q.title LIKE"
        " '%Core PCE%'", (method,)).fetchone()
    draft_id, prompt = get("v3")
    system, user = split_prompt(prompt)
    assert system == V3.system and LEAN_RULE in system
    saved = con.execute("SELECT raw FROM samples WHERE draft_id=? AND seed=1001", (draft_id,)).fetchone()[0]

    print("A. Repeatability", flush=True)
    first, _ = ask("A", V3, user, 1001)
    print("   same seed gives the same reply as the saved run:", first == saved, flush=True)
    other, d = ask("A", V3, user, 2001)
    print("   new seed gives a new reply:", other != saved, "| number:", d.get("probability_percent"), flush=True)

    print("B. Core PCE without the 'below 50' sentence", flush=True)
    for seed in range(1001, 1006):
        _, d = ask("B", replace(V3, system=system.replace(LEAN_RULE, "")), user, seed)
        print(f"   seed {seed}: {d.get('leaning')} {d.get('probability_percent')}", flush=True)

    print("C. Invented situations (correct answer | v1 | v3)", flush=True)
    for i, (title, rules, text, truth) in enumerate(CASES, 1):
        q = Question("test", str(i), str(i), title, rules, "world", "", NOW - timedelta(days=20),
                     NOW + timedelta(days=5), 0)
        head, _, body = text.partition(". ")
        article = Article("", "Daily Record", head, body, NOW - timedelta(days=1), NOW)
        _, one = ask(f"C{i} v1", V1, build_prompt(q, [article], NOW, V1), 3000 + i)
        _, three = ask(f"C{i} v3", V3, build_prompt(q, [article], NOW, V3), 3000 + i)
        print(f"   {i:2} {'YES' if truth else 'NO ':3} | {one.get('probability_percent')} | {three.get('leaning')} "
              f"{three.get('probability_percent')} | {title}", flush=True)


if __name__ == "__main__":
    main()
