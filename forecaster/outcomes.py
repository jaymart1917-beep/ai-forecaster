"""Look up official results for locked questions and add them to the permanent record."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import anchor, db, ledger, market

SCORED = {"YES": 1, "NO": 0}
# Recorded but never scored. The last two are reserved for the user's own questions in Phase 5.
UNSCORED = {"CANCELED", "SPLIT", "CONDITION_NOT_MET", "OPINION"}
RECHECK_DAYS = 30     # sites sometimes correct a result, so recent ones are checked again


def key(q):
    return q["source"], q["source_id"]


def latest(con):
    """The newest outcome per question. Earlier ones stay in the ledger."""
    return {key(o["question"]): o for o in ledger.entries(con, "outcome")}


def locked_questions(con):
    return {key(f["question"]): f["question"] for f in ledger.entries(con, "forecast")}


def check(con, fetch=market.fetch, proof=None):
    """Returns (new outcomes, corrections, still waiting). Lookup errors are logged and tried again next time."""
    run_id, now, known = db.start_run(con, "outcomes"), db.utcnow(), latest(con)
    todo = [q for k, q in locked_questions(con).items() if q["source"] in ("polymarket", "manifold") and (
        k not in known or datetime.fromisoformat(known[k]["recorded_at"]) > now - timedelta(days=RECHECK_DAYS))]

    def look(q):
        try:
            return q, market.outcome(q["source"], fetch(*key(q))), None
        except Exception as e:
            return q, None, repr(e)[:300]

    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(look, todo))
    fresh, fixed, waiting, add = [], [], [], []
    for q, result, error in found:
        old = known.get(key(q))
        if error:
            db.log_failure(con, run_id, q["source"], f"outcome: {q['title']}", error)
        if result is None:
            if old is None:
                waiting.append(q)
            continue
        if old and old["result"] == result["result"]:
            continue
        add.append(("outcome", {"schema": 1, "question": {k: q[k] for k in ("source", "source_id", "title", "url")},
                                **result, "decided_by": q["source"], "replaces": old and old["seq"]}))
        (fixed if old else fresh).append((q, result["result"]))
    if add:
        ledger.append(con, add)
        ledger.write_proof(con, proof)
    anchor.write(con, proof=proof)
    db.finish_run(con, run_id, f"checked {len(todo)}, new {len(fresh)}, corrected {len(fixed)}, waiting {len(waiting)}")
    return fresh, fixed, waiting
