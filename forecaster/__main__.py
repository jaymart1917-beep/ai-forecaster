import argparse
import contextlib
import json
import sys
from pathlib import Path
from collections import Counter
from datetime import datetime

from . import anchor, config, daily, db, ledger, outcomes, scoring
from .collect import collect
from .forecast import forecast, preview
from .versions import VERSIONS


def main():
    if sys.stdout:          # there is none when Windows starts the daily run without a window
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="forecaster", description="Research only. No betting or trading.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="find new questions and save them")
    c.add_argument("-n", type=int, default=20)
    c.add_argument("--dry-run", action="store_true", help="show the result without saving it")
    sub.add_parser("questions", help="list saved questions")
    f = sub.add_parser("forecast", help="research saved questions, forecast them and lock the results")
    f.add_argument("-n", type=int, default=5)
    c = sub.add_parser("preview", help="try a version on new questions without locking anything")
    c.add_argument("version", choices=VERSIONS)
    c.add_argument("-n", type=int, default=5)
    c = sub.add_parser("daily", help="do today's run if it is due: check results, then lock new forecasts")
    c.add_argument("--status", action="store_true", help="only show how recent days went")
    sub.add_parser("drafts", help="show the full reasoning behind every working copy")
    sub.add_parser("locked", help="list every locked forecast")
    sub.add_parser("outcomes", help="look up official results for locked questions")
    sub.add_parser("score", help="show Brier scores, baselines and calibration")
    c = sub.add_parser("verify", help="check that no locked record was changed")
    c.add_argument("--anchors", type=Path, help="check against this copy of anchors.jsonl, such as the one from GitHub")
    a = p.parse_args()

    con = db.connect(":memory:") if getattr(a, "dry_run", False) else db.connect()
    if a.cmd == "collect":
        _, chosen, _, rejected, summary = collect(con, a.n)
        show(chosen)
        print("\n" + summary)
        print("Main reasons questions were dropped:")
        for why, k in Counter(r[3].split(":")[0] for r in rejected).most_common(15):
            print(f"  {k:5}  {why}")
        for f in con.execute("SELECT source, what, error FROM failures ORDER BY id DESC LIMIT 10"):
            print("  FAILED", *f)
    elif a.cmd == "forecast":
        forecast(con, a.n, say=lambda line: print(line, flush=True))
    elif a.cmd == "preview":
        preview(con, VERSIONS[a.version], a.n, say=lambda line: print(line, flush=True))
    elif a.cmd == "daily":
        show_days(con) if a.status else run_daily(con)
    elif a.cmd == "drafts":
        show_drafts(con)
    elif a.cmd == "locked":
        show_locked(con)
    elif a.cmd == "outcomes":
        show_outcomes(*outcomes.check(con))
    elif a.cmd == "score":
        show_scores(con)
    elif a.cmd == "verify":
        if a.anchors and not a.anchors.exists():
            sys.exit(f"No file at {a.anchors}")
        problems = ledger.verify(con) + anchor.problems(con, a.anchors)
        n = con.execute("SELECT count(*) FROM ledger").fetchone()[0]
        print("\n".join(["PROBLEM: " + x for x in problems]) or f"All {n} locked records are unchanged.")
        covered = max((s or 0 for _, s, _ in anchor.read(a.anchors)), default=0)
        print(f"Anchors cover records 1 to {covered}." if covered else "WARNING: no anchor file, so there is no outside proof.")
        sys.exit(bool(problems))
    else:
        show(db.load_questions(con))


def run_daily(con):
    config.DAILY_LOG.parent.mkdir(exist_ok=True)
    with open(config.DAILY_LOG, "a", encoding="utf-8", buffering=1) as log, contextlib.redirect_stderr(log):
        def say(line):
            log.write("".join(f"{datetime.now():%Y-%m-%d %H:%M:%S} {x}\n" for x in str(line).splitlines() if x.strip()))
            if sys.stdout:
                print(line, flush=True)
        try:
            status = daily.run(con, say)
        except Exception as e:
            say(f"CRASHED: {e!r}")
            raise
        if sys.stdout:
            print(f"Today: {status}")


def show_days(con):
    days = con.execute("SELECT * FROM daily_runs ORDER BY day DESC LIMIT 14").fetchall()
    for d in days:
        print(f"{d['day']}  {d['status']:8} {d['note']}")
    if not days:
        print("No daily run yet.")


def show(questions):
    for i, q in enumerate(questions, 1):
        print(f"{i:2}. [{q.category}] {q.title}\n     closes {q.closes_at:%Y-%m-%d %H:%M} UTC | {q.source} | {q.url}")


def pct(p):
    return "  -" if p is None else f"{p:.0%}".rjust(4)


def show_locked(con):
    results = outcomes.latest(con)
    for f in ledger.entries(con, "forecast"):
        o = results.get(outcomes.key(f["question"]))
        print(f"{f['seq']:3} {f['recorded_at'][:16]} {f['version']:>4} {f['role']:10} AI {pct(f['probability'])}  market "
              f"{pct(f['market'] and f['market']['probability'])}  {o['result'] if o else 'open':8} "
              f"{f['question']['title'][:62]}  {f['hash'][:12]}")


def show_outcomes(fresh, fixed, waiting):
    for label, items in (("NEW", fresh), ("CORRECTED", fixed)):
        for q, result in items:
            print(f"{label} {result:8} {q['title']}")
    print(f"{len(fresh)} new, {len(fixed)} corrected, {len(waiting)} still waiting for an official result")


def show_scores(con):
    rows, skipped = scoring.scored(con)
    print(scoring.EXPLAIN)
    for version, r in scoring.report(rows).items():
        print(f"\n{version}: {r['n']} resolved questions. {r['label']}.\n  AI {r['brier']:.3f} | always 50% "
              f"{r['always_50']:.3f} | always No {r['always_no']:.3f}")
        if r["market_n"]:
            print(f"  On the {r['market_n']} with a market price: AI {r['brier_where_priced']:.3f} | market {r['market']:.3f}")
        for b in scoring.calibration([x for x in rows if x["version"] == version]):
            print(f"  said {b['from']:.0%}-{b['to']:.0%}: average {b['said']:.0%}, happened {b['happened']:.0%} (n={b['n']})")
    if not rows:
        print(f"\n0 resolved questions. {scoring.judge(0)}.")
    else:
        for other in ("v1", "v4", "v5"):
            h = scoring.head_to_head(rows, "v3", other)
            if h["n"]:
                print(f"\nv3 vs {other} on the same {h['n']} questions: {h['v3']:.3f} vs {h[other]:.3f}. v3 closer on "
                      f"{h['v3_closer']}, {other} closer on {h[other + '_closer']}. {h['label']}.")
    print("\nNot scored:")
    for (version, why), k in sorted(skipped.items()):
        print(f"  {k:3} {version}: {why}")


def show_drafts(con):
    for d in con.execute("SELECT d.*, q.title, q.url, q.closes_at FROM drafts d JOIN questions q ON q.id = d.question_id"
                         " ORDER BY d.id").fetchall():
        print(f"\n{'=' * 90}\n{d['title']}\nWORKING COPY, {d['method']} | made {d['created_at']} | closes {d['closes_at']}")
        print(f"Result: {d['status']}" + ("" if d["probability"] is None else f", {d['probability']:.0%}") + f" | {d['note']}")
        for a in con.execute("SELECT a.*, position, COALESCE(draft_articles.retrieved_at, a.retrieved_at) got FROM draft_articles JOIN articles a ON a.id = article_id"
                             " WHERE draft_id=? ORDER BY position", (d["id"],)):
            print(f"  [{a['position']}] {a['published_at'][:10]} {a['source']}: {a['title']}\n      {a['url']}"
                  f" (retrieved {a['got']})")
        if d["extra"]:
            x = json.loads(d["extra"])
            print(f"  Past data: {x['base_rate']['text']}\n  Evidence: {x['evidence_label']}")
        for s in con.execute("SELECT * FROM samples WHERE draft_id=? ORDER BY n", (d["id"],)):
            if s["error"]:
                print(f"\n  Run {s['n']}: FAILED - {s['error']}\n    Reply: {s['raw']}")
                continue
            print(f"\n  Run {s['n']}: {s['probability']:.0%} ({s['seconds']:.0f}s)"
                  + (f"\n    Situation now: {s['status_quo']}" if s["status_quo"] else "")
                  + (f"\n    Base rate: {s['base_rate']}" if s["base_rate"] else "") +
                  f"\n    Case for yes: {s['case_yes']}\n    Case for no: {s['case_no']}"
                  + (f"\n    Moved from the starting point: {s['adjustment']}" if s["adjustment"] else ""))


if __name__ == "__main__":
    main()
