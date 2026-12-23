"""Brier scores, baselines and calibration. All plain arithmetic on the permanent record."""
from collections import Counter
from datetime import datetime

from . import ledger, outcomes

ENOUGH = 50
EXPLAIN = """Brier score: how far each probability was from what happened, squared, then averaged.
  0 is perfect, 0.25 is what you get by always saying 50%, and 1 is being certain and wrong. Lower is better.
Calibration: when the tool says 70%, does it happen about 70% of the time? If so, its confidence can be trusted."""


def brier(p, happened):
    return (p - happened) ** 2


def mean(values):
    return sum(values) / len(values) if values else None


def judge(n):
    return "Too early to judge" if n < ENOUGH else "Enough to start judging"


def why_unscored(f, outcome):
    """Why a locked forecast has no score, or None if it can be scored."""
    if f["status"] == "no evidence":
        return "no evidence, so no forecast was made"
    if f["status"] != "ok":
        return "forecast failed"
    if outcome is None:
        return "waiting for the official result"
    if outcome["result"] not in outcomes.SCORED:
        return outcome["result"].lower().replace("_", " ")
    when = outcome.get("resolved_at")
    if when and datetime.fromisoformat(when) <= datetime.fromisoformat(f["recorded_at"]):
        return "locked after the result was already in"
    return None


def scored(con, origin="auto"):
    """(rows that count, Counter of reasons others do not). The user's own questions are always kept separate."""
    results, rows, skipped = outcomes.latest(con), [], Counter()
    for f in ledger.entries(con, "forecast"):
        if f["origin"] != origin:
            continue
        result = results.get(outcomes.key(f["question"]))
        why = why_unscored(f, result)
        if why:
            skipped[(f["version"], why)] += 1
            continue
        happened = outcomes.SCORED[result["result"]]
        rows.append({"question": outcomes.key(f["question"]), "title": f["question"]["title"], "version": f["version"],
                     "role": f["role"], "p": f["probability"], "happened": happened,
                     "market": f["market"] and f["market"]["probability"], "own": f["own_prediction"]})
    return rows, skipped


def report(rows):
    """Per version: its score, and every baseline on exactly the same questions."""
    out = {}
    for version in sorted({r["version"] for r in rows}):
        mine = [r for r in rows if r["version"] == version]
        priced = [r for r in mine if r["market"] is not None]
        out[version] = {
            "n": len(mine), "label": judge(len(mine)), "brier": mean([brier(r["p"], r["happened"]) for r in mine]),
            "always_50": mean([brier(0.5, r["happened"]) for r in mine]),
            "always_no": mean([brier(0.0, r["happened"]) for r in mine]),
            "market_n": len(priced), "market": mean([brier(r["market"], r["happened"]) for r in priced]),
            "brier_where_priced": mean([brier(r["p"], r["happened"]) for r in priced])}
    return out


def against_market(rows):
    """Is the AI beating the market? Only questions that had a price when they were locked count."""
    priced = [(brier(r["p"], r["happened"]), brier(r["market"], r["happened"])) for r in rows if r["market"] is not None]
    if not priced:
        return {"n": 0, "enough": False, "leader": None, "ai": None, "market": None, "ai_closer": 0, "market_closer": 0}
    ai, market = (mean(x) for x in zip(*priced))
    return {"n": len(priced), "enough": len(priced) >= ENOUGH, "ai": ai, "market": market,
            "leader": "tie" if abs(ai - market) < 0.0005 else "ai" if ai < market else "market",
            "ai_closer": sum(a < m for a, m in priced), "market_closer": sum(m < a for a, m in priced)}


def head_to_head(rows, a, b):
    """Two versions compared only on questions both of them forecast."""
    pa, pb = ({r["question"]: r for r in rows if r["version"] == v} for v in (a, b))
    both = sorted(pa.keys() & pb.keys())
    sa, sb = ([brier(p[k]["p"], p[k]["happened"]) for k in both] for p in (pa, pb))
    return {"n": len(both), "label": judge(len(both)), a: mean(sa), b: mean(sb),
            f"{a}_closer": sum(x < y for x, y in zip(sa, sb)), f"{b}_closer": sum(y < x for x, y in zip(sa, sb))}


def calibration(rows, bins=10):
    """Forecasts grouped by confidence: how often did each group really happen?"""
    groups = {}
    for r in rows:
        groups.setdefault(min(int(r["p"] * bins + 1e-9), bins - 1), []).append(r)
    return [{"from": i / bins, "to": (i + 1) / bins, "n": len(g), "said": mean([r["p"] for r in g]),
             "happened": mean([r["happened"] for r in g])} for i, g in sorted(groups.items())]
