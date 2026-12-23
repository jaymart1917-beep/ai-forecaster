"""Phase 1: gather, filter, de-duplicate and choose questions by fixed rules (never by price)."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from . import db
from .config import CATEGORIES, FRESH_DAYS, MAX_PER_ENTITY, MAX_SAME_DATE_SHARE
from .dedupe import entities, is_duplicate
from .filters import reject_reason
from .sources import FETCHERS


def rank(questions, now):
    """Fresh then most active first within each (category, source). Sources alternate as activity units differ."""
    fresh = lambda q: q.opened_at is not None and q.opened_at >= now - timedelta(days=FRESH_DAYS)
    lanes = {}
    for q in sorted(questions, key=lambda q: (not fresh(q), -q.activity, q.source, q.source_id)):
        lanes.setdefault((q.category, q.source), []).append(q)
    queues = {c: [] for c in CATEGORIES}
    for c in CATEGORIES:
        a, b = lanes.get((c, "polymarket"), []), lanes.get((c, "manifold"), [])
        for i in range(max(len(a), len(b))):
            queues[c] += a[i:i + 1] + b[i:i + 1]
    return queues


def choose(questions, n, now, existing=()):
    """Take turns across categories. Returns (chosen, [(question, reason skipped)])."""
    queues, chosen, skipped = rank(questions, now), [], {}
    names = Counter()
    date_cap = max(1, int(n * MAX_SAME_DATE_SHARE))

    def problem(q, relax_dates):
        twin = next((o for o in (*existing, *chosen) if is_duplicate(q, o)), None)
        if twin:
            return f"near-duplicate of: {twin.title}"
        crowded = next((e for e in sorted(entities(q.title)) if names[e] >= MAX_PER_ENTITY), None)
        if crowded:
            return f"already enough about: {crowded}"
        nearby = sum(abs(o.closes_at - q.closes_at) <= timedelta(days=1) for o in chosen)
        if not relax_dates and nearby >= date_cap:
            return "too many closing around that date"
        return None

    for relax_dates in (False, True):
        pending = {c: list(qs) for c, qs in queues.items()}
        while len(chosen) < n and any(pending.values()):
            for c in CATEGORIES:
                while pending[c] and len(chosen) < n:
                    q = pending[c].pop(0)
                    if q in chosen:
                        continue
                    why = problem(q, relax_dates)
                    if why:
                        skipped[q] = why
                        continue
                    skipped.pop(q, None)
                    chosen.append(q)
                    names.update(entities(q.title))
                    break
    return chosen, [(q, why) for q, why in skipped.items() if q not in chosen]


def collect(con, n=20):
    now, run_id = db.utcnow(), db.start_run(con, "collect")
    failures = []  # sqlite connections stay on one thread, so workers only append here
    log = lambda *row: failures.append(row)

    def safe_fetch(item):
        name, fetch = item
        try:
            return fetch(now, log)
        except Exception as e:
            log(name, "fetch", repr(e))
            return [], []

    with ThreadPoolExecutor(len(FETCHERS)) as pool:
        results = list(pool.map(safe_fetch, FETCHERS.items()))
    for row in failures:
        db.log_failure(con, run_id, *row)

    good, rejected = [], []
    for kept, dropped in results:
        rejected += dropped
        for q in kept:
            why = reject_reason(q, now)
            if why:
                rejected.append((q.source, q.source_id, q.title, why))
            else:
                good.append(q)

    chosen, skipped = choose(good, n, now, db.load_questions(con))
    rejected += [(q.source, q.source_id, q.title, why) for q, why in skipped]
    accounted = {*chosen, *(q for q, _ in skipped)}
    rejected += [(q.source, q.source_id, q.title, "passed the rules, not picked") for q in good if q not in accounted]
    for q in chosen:
        db.add_question(con, run_id, q)
    db.add_rejections(con, run_id, rejected)
    seen = sum(len(k) + len(d) for k, d in results)
    summary = f"seen {seen}, passed rules {len(good)}, chosen {len(chosen)}, failures {len(failures)}"
    db.finish_run(con, run_id, summary)
    return run_id, chosen, good, rejected, summary
