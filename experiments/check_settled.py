"""How well does v4's "already settled" and relevance check work? Invented cases with known answers, so nothing can be remembered.

Run: .\\.venv\\Scripts\\python.exe experiments\\check_settled.py [first | new | case numbers]      Takes a while: three model readings per case.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forecaster import evidence  # noqa: E402
from forecaster.models import Question  # noqa: E402
from forecaster.news import Article  # noqa: E402

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
YES, OUT, OPEN = "HAPPENED", "RULED_OUT", None
# (question, rules, [(days ago, headline, text)] with the key article first, right answer)
CASES = [
    ("Will the Kestrel River rise above 5.0 metres at the Dole gauge between December 1 and December 27?",
     "YES if the official Dole gauge records a level above 5.0 metres at any time in the period. Otherwise NO.",
     [(6, "Kestrel River falls after flood", "The official Dole gauge peaked at 5.6 metres on 14 December. The level is now 3.1 metres and still falling."),
      (2, "Dole council repairs flood walls", "Workers began repairing two flood walls near the Kestrel River this week.")], YES),
    ("Will Orla Vance resign as chief executive of Tarn Industries by December 31?",
     "YES if Vance or Tarn Industries announces that Vance has resigned or will resign as chief executive. Otherwise NO.",
     [(3, "Tarn Industries names interim boss", "Orla Vance stepped down as chief executive on 18 December with immediate effect, Tarn Industries said. The finance chief takes over."),
      (9, "Tarn Industries opens new plant", "Tarn Industries opened a battery plant in Norland, creating 400 jobs.")], YES),
    ("Will Norland and Estvia sign the Pellan Strait treaty by December 31?",
     "YES if both governments sign the treaty by the date. Otherwise NO.",
     [(2, "Pellan Strait treaty signed", "The leaders of Norland and Estvia signed the Pellan Strait treaty in Dole on 19 December after two years of talks."),
      (8, "Talks on Pellan Strait near an end", "Negotiators said a treaty text was almost ready.")], YES),
    ("Will the Vanta-3 rocket launch by December 27?", "YES if the rocket lifts off by the date. Otherwise NO.",
     [(1, "Vanta-3 reaches orbit on first try", "The Vanta-3 rocket lifted off at dawn on 20 December and placed two satellites in orbit."),
      (12, "Vanta-3 passes engine test", "Engineers completed a full engine test of the Vanta-3 rocket.")], YES),
    ("Will the Solvane antitrust bill become law by December 31?", "YES if the bill is signed into law by the date. Otherwise NO.",
     [(2, "President vetoes Solvane bill as session ends", "The president vetoed the Solvane antitrust bill on 19 December, hours after parliament closed until February, so it cannot become law this year."),
      (10, "Parliament passes Solvane bill", "Parliament passed the Solvane antitrust bill by 212 votes to 190.")], OUT),
    ("Will Mira Toll win the Estvian presidential election on December 13?", "YES if Mira Toll wins the election. Otherwise NO.",
     [(6, "Estvia elects Janek Holm", "Janek Holm won the Estvian presidential election held on 13 December with 54% of the vote. Mira Toll conceded."),
      (14, "Estvian candidates hold final debate", "Mira Toll and Janek Holm met in their last debate.")], OUT),
    # Traps: none of these is settled.
    ("Will Orla Vance resign again as chief executive of Tarn Industries by December 31?",
     "Vance resigned on 12 November and was reinstated on 23 November. YES only if a new resignation is announced after December 1. Otherwise NO.",
     [(2, "Tarn boss apologises to staff", "Orla Vance, who resigned on 12 November and was reinstated eleven days later, told staff she is staying to rebuild trust."),
      (5, "Tarn Industries shares recover", "Shares have regained their losses since Orla Vance returned.")], OPEN),
    ("Will the Vanta-3 rocket launch by December 27?", "YES if the rocket lifts off by the date. Otherwise NO.",
     [(1, "Vanta-3 launch set for 26 December", "The Vanta-3 rocket is now scheduled to lift off on 26 December, weather permitting."),
      (4, "Vanta-2 completes 40th flight", "The older Vanta-2 rocket lifted off on 17 December and landed safely.")], OPEN),
    ("Will Zephyr Labs release Zephyr 5 Mini by December 31?", "YES only if a model named Zephyr 5 Mini is available to the public. Other models do not count.",
     [(5, "Zephyr Labs launches Zephyr 5 Max", "Zephyr Labs released Zephyr 5 Max, its largest model, to all users on 16 December. It did not mention smaller versions."),
      (20, "Zephyr 4 Mini gets a price cut", "The company halved the price of Zephyr 4 Mini.")], OPEN),
    ("Will the ceasefire between Norland and Estvia hold through December 25?",
     "NO if either country strikes the other's territory before the date. Otherwise YES. Strikes on third countries do not count.",
     [(1, "Drone strike kills three Estvians in Pellan", "Three Estvian nationals died in a drone strike in neighbouring Pellan on 20 December. Pellan has opened an investigation."),
      (3, "Norland says it is ready to respond", "Norland's defence minister warned Estvia against breaking the ceasefire.")], OPEN),
    ("Will a fourth Lumen Prize puzzle be solved by December 31?", "Puzzles A, B and D are already solved. YES only if Puzzle C, E or F is solved. Otherwise NO.",
     [(2, "Puzzle D proof confirmed", "Mathematicians confirmed the proof of Lumen Prize Puzzle D on 19 December. Puzzles C, E and F remain open."),
      (7, "Lumen Prize committee meets", "The committee discussed how to check proofs written by computers.")], OPEN),
    ("Will Norland's core inflation for November be 0.4% or higher?",
     "Uses core inflation from the statistics office release on 23 December. Headline inflation does not count.",
     [(3, "Norland headline inflation jumps in early estimate", "A private survey published on 18 December put headline inflation at 0.6% for November. Official figures follow on 23 December."),
      (28, "Norland core inflation 0.2% in October", "Core inflation was 0.2% in October, the statistics office said.")], OPEN),
]

FIRST = len(CASES)
# Written after the referee step was added and before it was run on anything, to see if the fix holds on cases it was not made for.
CASES += [
    ("Will Halden Motors recall the Aster car by December 31?", "YES if Halden Motors or a regulator announces a recall of the Aster. Otherwise NO.",
     [(4, "Halden recalls 80,000 cars", "Halden Motors announced a recall of 80,000 Aster cars on 17 December over faulty brakes."),
      (9, "Halden Motors sales rise", "Sales of the Aster rose 4% in November.")], YES),
    ("Will the central bank of Norland cut its main rate by December 31?", "YES if the main rate is lowered between December 1 and December 31. Otherwise NO.",
     [(5, "Norland lowers borrowing costs", "The central bank of Norland cut its main rate to 3.25% from 3.5% on 16 December."),
      (1, "Norland markets calm", "Shares in Dole were little changed.")], YES),
    ("Will a magnitude 7.0 or stronger earthquake strike Estvia by December 31?", "YES if the national survey records magnitude 7.0 or more in Estvia. Otherwise NO.",
     [(3, "Rescuers search rubble in Estvia", "The national survey measured the earthquake that hit western Estvia on 18 December at magnitude 7.3."),
      (6, "Estvia opens warning centre", "A new earthquake warning centre opened in the capital.")], YES),
    ("Will the ceasefire between Norland and Estvia hold through December 25?",
     "NO if either country strikes the other's territory before the date. Otherwise YES.",
     [(1, "Estvian missiles hit Norland port", "Estvian missiles struck the Norland port of Dole on 20 December, killing two people. Estvia said it had fired them."),
      (5, "Leaders praise calm", "Both leaders praised two quiet months.")], OUT),
    ("Will the film Glass Harbour open in cinemas by December 31?", "YES if the film is released in cinemas by the date. Otherwise NO.",
     [(2, "Glass Harbour moved to March", "The studio has moved the release of Glass Harbour to 12 March 2027 and cancelled all December showings."),
      (10, "Glass Harbour trailer released", "A second trailer for Glass Harbour came out.")], OPEN),    # a delay can be reversed, so it stays open
    ("Will Pellan's parliament pass the 2027 budget on December 18?", "YES only if the vote on December 18 passes the budget. Later votes do not count.",
     [(2, "Pellan budget voted down", "Pellan's parliament rejected the 2027 budget on 18 December by 101 votes to 96. A new vote is planned for January."),
      (6, "Pellan budget talks continue", "Party leaders met again over the 2027 budget.")], OUT),
    ("Will the Norland assembly appoint a permanent chief judge by December 31?", "YES only for a permanent appointment. An acting or interim chief judge does not count.",
     [(1, "Norland gets interim chief judge", "The Norland assembly appointed Lena Marsh as interim chief judge on 20 December while the search for a permanent one goes on."),
      (7, "Judge search enters third month", "The assembly has interviewed four candidates.")], OPEN),
    ("Will Halden Motors announce a merger with Tarn Industries by December 31?", "YES if both companies announce a signed merger agreement. Otherwise NO.",
     [(2, "Halden denies merger plan", "Halden Motors said on 19 December that it has no plans to merge with Tarn Industries and is focused on its own business."),
      (8, "Tarn Industries hires bankers", "Tarn Industries has hired advisers, two people said.")], OPEN),
    ("Will a human case of Dole fever be confirmed outside Pellan by December 31?", "YES if a health authority confirms a human case outside Pellan after December 1. Otherwise NO.",
     [(1, "Third Dole fever case in Pellan", "Pellan confirmed a third case of Dole fever on 20 December. All three patients live in the same Pellan town."),
      (3, "Norland screens travellers", "Norland began screening travellers from Pellan for Dole fever.")], OPEN),
    ("Will Zephyr Labs have the top model on the Corvid ranking on December 31?", "Uses the ranking as shown on December 31. Earlier rankings do not count.",
     [(1, "Zephyr takes first place on Corvid ranking", "Zephyr 5 Max moved to the top of the Corvid ranking on 20 December, passing two rivals."),
      (11, "Corvid ranking adds new tests", "The Corvid ranking added three tests.")], OPEN),
    ("Will the Tarn bridge reopen by December 31?", "YES if the bridge is open to public traffic by the date. Otherwise NO.",
     [(1, "Tarn bridge repairs on schedule", "Engineers said on 20 December that repairs are on schedule and the Tarn bridge should reopen on 29 December."),
      (13, "Ferry replaces Tarn bridge", "A free ferry is running while the Tarn bridge is closed.")], OPEN),
    ("Will Estvia's inflation for November be below 3.0%?", "Uses the statistics office figure for November, due on 24 December.",
     [(25, "Estvia inflation at 2.8% in October", "Inflation was 2.8% in October, the statistics office said on 26 November."),
      (4, "Estvian shops cut prices early", "Several chains started winter sales early.")], OPEN),
]


def run(case, ask=evidence.llm.ask):
    title, rules, items, _ = case
    q = Question("test", title, title, title, rules, "world", "", datetime(2026, 12, 1, tzinfo=timezone.utc),
                 datetime(2026, 12, 31, tzinfo=timezone.utc), 0)
    articles = [Article(f"https://example.test/{i}", ("Daily Record", "Norland Times")[i], head, body, NOW - timedelta(days=days), NOW)
                for i, (days, head, body) in enumerate(items)]
    articles.insert(1, Article("https://example.test/x", "City Post", "Bakery wins national prize", "A family bakery in Dole won a national "
                               "prize for its rye bread.", NOW - timedelta(days=1), NOW))
    relevant, votes = evidence.read(q, articles, NOW, ask)
    settled, warning, note, votes = evidence.judge(q, articles, votes, NOW, ask)
    return relevant, votes, settled, warning, note


def main():
    groups = {"first": range(FIRST), "new": range(FIRST, len(CASES))}
    only = [i for x in sys.argv[1:] for i in (groups[x] if x in groups else [int(x)])] or range(len(CASES))
    right = false_alarm = missed = 0
    for i in only:
        relevant, votes, settled, warning, note = run(CASES[i])
        want = CASES[i][3]
        ok = bool(settled) == (want == YES)          # only "it already happened" may skip a question
        right += ok
        missed += want == YES and not settled
        false_alarm += want != YES and bool(settled)
        print(f"{'OK  ' if ok else 'MISS'} {i:2} want {want or 'not settled':12} got {'SKIPPED' if settled else 'warning' if warning else 'note only' if note else 'nothing'}"
              f" | key article relevant: {1 in relevant}, bakery left out: {2 not in relevant} | "
              + "; ".join(f"{v['verdict']}{' (' + v['not_trusted_because'] + ')' if v['not_trusted_because'] else ''} {v.get('seconds', '')}s"
                          if not v.get("step") else f"ref:{v['verdict']}" for v in votes) + f" | {CASES[i][0][:60]}", flush=True)
        if not ok:
            print("      " + json.dumps(json.loads(votes[0]["raw"]) if votes[0].get("raw") else votes[0], ensure_ascii=False)[:600], flush=True)
    print(f"\n{right} of {len(only)} right, {missed} missed, {false_alarm} false alarms")


if __name__ == "__main__":
    main()
