"""Turns the permanent record into what the app's pages show. Reads only."""
from collections import Counter

from . import anchor, config, ledger, outcomes, own, scoring
from .versions import MAIN


def grouped(con):
    """{question key: {version: record}}, newest question first."""
    out = {}
    for r in ledger.entries(con, "forecast"):
        out.setdefault(outcomes.key(r["question"]), {})[r["version"]] = r
    return dict(reversed(out.items()))


def main_of(records):
    return next((r for r in records.values() if r["role"] == "main"), next(iter(records.values())))


def card(records, outcome):
    m = main_of(records)
    q, asked = m["question"], m.get("asked") or {}
    return {"source": q["source"], "id": q["source_id"], "title": q["title"], "category": q["category"], "closes_at": q["closes_at"],
            "locked_at": m["recorded_at"], "own": m["origin"] == "own", "opinion": bool(asked.get("opinion")),
            "probability": m["probability"], "version": m["version"], "own_prediction": m["own_prediction"],
            "market": m["market"] and m["market"]["probability"],
            "versions": [{"version": v, "probability": r["probability"], "status": r["status"], "main": r["role"] == "main"}
                         for v, r in records.items()],
            "market_brier": scoring.brier(m["market"]["probability"], outcomes.SCORED[outcome["result"]])
            if outcome and m["market"] and not scoring.why_unscored(m, outcome) else None,
            "result": outcome and outcome["result"], "why_unscored": outcome and scoring.why_unscored(m, outcome),
            "brier": scoring.brier(m["probability"], outcomes.SCORED[outcome["result"]])
            if outcome and not scoring.why_unscored(m, outcome) else None}


def forecasts(con):
    results = outcomes.latest(con)
    return [card(records, results.get(k)) for k, records in grouped(con).items()]


def typical(r):
    """The run closest to the final number, so the reasoning shown fits it."""
    good = [s for s in r["runs"] if s["error"] is None]
    return min(good, key=lambda s: abs(s["probability"] - r["probability"])) if good and r["probability"] is not None else None


def detail(con, source, source_id):
    records = grouped(con).get((source, source_id))
    if not records:
        return None
    outcome = outcomes.latest(con).get((source, source_id))
    m = main_of(records)
    text = ("status_quo", "base_rate", "case_yes", "case_no", "adjustment")
    versions = []
    for v, r in records.items():
        t, extra = typical(r), r["extra"]
        versions.append({
            "version": v, "main": r["role"] == "main", "status": r["status"], "probability": r["probability"], "note": r["note"],
            "reasoning": t and {k: t.get(k) for k in text},
            "runs": [{"n": s["n"], "probability": s["probability"], "error": s["error"]} for s in r["runs"]],
            "sources": [{k: s[k] for k in ("url", "source", "title", "published_at")} for s in r["sources"]],
            "past_data": extra.get("base_rate", {}).get("text"), "evidence": extra.get("evidence_label"),
            "seq": r["seq"], "hash": r["hash"]})
    return {**card(records, outcome), "url": m["question"]["url"], "rules": m["question"]["criteria"], "asked": m.get("asked"),
            "resolved_at": outcome and outcome["resolved_at"], "decided_by": outcome and outcome["decided_by"], "detail": versions,
            "found": own.found(con, source_id) if source == "own" else None}


def scores(con, origin):
    rows, skipped = scoring.scored(con, origin)
    main = [r for r in rows if r["version"] == MAIN]
    mine = [r for r in main if r["own"] is not None]
    return {"n": len(main), "enough": scoring.ENOUGH, "label": scoring.judge(len(main)), "main": MAIN,
            "versions": scoring.report(rows), "against_market": scoring.against_market(main), "calibration": scoring.calibration(main),
            "pairs": [{"other": v, **h} for v in ("v1", "v4", "v5") if (h := scoring.head_to_head(rows, MAIN, v))["n"]],
            "own": {"n": len(mine), "label": scoring.judge(len(mine)), "you": scoring.mean([scoring.brier(r["own"], r["happened"]) for r in mine]),
                    "ai": scoring.mean([scoring.brier(r["p"], r["happened"]) for r in mine])} if origin == "own" else None,
            "not_scored": [{"why": why, "n": n} for why, n in Counter({w: k for (v, w), k in skipped.items() if v == MAIN}).most_common()]}


def due(con):
    return [{"id": r["question"]["source_id"], "title": r["question"]["title"], "closes_at": r["question"]["closes_at"],
             "condition": r["asked"]["condition"], "found": own.found(con, r["question"]["source_id"])} for r in own.due(con)]


def home(con):
    cards = forecasts(con)
    auto, waiting = [c for c in cards if not c["own"]], due(con)
    late = {d["id"] for d in waiting}
    day = con.execute("SELECT * FROM daily_runs ORDER BY day DESC LIMIT 1").fetchone()
    return {"open": sum(c["result"] is None for c in cards), "resolved": sum(c["result"] is not None for c in cards),
            "score": scores(con, "auto"), "day": dict(day) if day else None, "hour": config.DAILY_HOUR, "due": waiting,
            "latest": auto[:4], "next": sorted((c for c in cards if c["result"] is None and c["id"] not in late), key=lambda c: c["closes_at"])[:4]}


def activity(con):
    return {"days": [dict(r) for r in con.execute("SELECT * FROM daily_runs ORDER BY day DESC LIMIT 30")],
            "problems": [dict(r) for r in con.execute("SELECT at, source, what, error FROM failures ORDER BY id DESC LIMIT 40")],
            "records": con.execute("SELECT count(*) FROM ledger").fetchone()[0]}


def integrity(con):
    return {"problems": ledger.verify(con) + anchor.problems(con), "records": con.execute("SELECT count(*) FROM ledger").fetchone()[0],
            "anchored": max((s or 0 for _, s, _ in anchor.read()), default=0)}
