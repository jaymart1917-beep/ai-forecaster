"""Research a question, ask the model several times with every active version, then lock the results."""
from dataclasses import asdict, dataclass, field
from statistics import median

from . import anchor, checks, config, db, evidence, ledger, llm, market, news, wider
from .config import CATEGORIES, LLM_MODEL
from .filters import DAY_BEGUN, day_has_begun, reject_reason
from .safety import as_data, strip_odds
from .versions import ACTIVE, MAIN

NO_EVIDENCE = "no evidence"         # locked like any other record, so it stays visible, but it has no number to score


@dataclass
class Sample:
    n: int
    seed: int
    raw: str = ""
    seconds: float = 0.0
    status_quo: str | None = None
    base_rate: str | None = None
    case_yes: str | None = None
    case_no: str | None = None
    leaning: str | None = None
    adjustment: str | None = None
    probability: float | None = None
    error: str | None = None


@dataclass
class Result:
    status: str                      # "ok", "failed" or NO_EVIDENCE
    probability: float | None
    note: str
    samples: list = field(default_factory=list)


def build_prompt(q, articles, now, version, extra=""):
    hours = (q.closes_at - now).total_seconds() / 3600
    lines = [f"[{i}] {a.published_at:%d %b %Y} | {as_data(a.source)} | {as_data(a.title)}\n{as_data(a.summary)}".strip()
             for i, a in enumerate(articles, 1)]
    opened = (f"Question opened: {q.opened_at:%A %d %B %Y} ({(now - q.opened_at).days} days ago). It was checked just now "
              "and has not been resolved.\n" if version.shows_opened and q.opened_at else "")
    return (f"Now: {now:%A %d %B %Y, %H:%M} UTC\n{opened}Question closes: {q.closes_at:%A %d %B %Y, %H:%M} UTC "
            f"({hours / 24:.1f} days from now)\n\n<question>\n{as_data(strip_odds(q.title))}\n\nResolution rules:\n"
            f"{as_data(strip_odds(q.criteria))[:2500]}\n</question>\n\n{extra}<articles>\n"
            f"{chr(10).join(lines) or 'No relevant articles were found.'}\n</articles>")


def run_samples(version, prompt, ask=llm.ask, progress=lambda s: None, review=lambda reply: None):
    """`review` returns why a reply cannot be trusted, or None. Rejected replies are kept, and spare runs may replace them."""
    samples = []
    for n in range(1, version.runs + version.spare_runs + 1):
        if sum(s.error is None for s in samples) == version.runs:
            break
        s = Sample(n, seed=version.first_seed + n - 1)
        try:
            s.raw, s.seconds = ask(version, prompt, s.seed)
            reply = llm.parse(version, s.raw)
            why_not = review(reply)
            if why_not:
                raise ValueError(why_not)
            for name, value in reply.items():
                setattr(s, name, value)
        except Exception as e:
            s.error = f"{type(e).__name__}: {e}"[:500]
        samples.append(s)
        progress(s)
    return summarise(samples, version.min_valid_runs)


def summarise(samples, min_valid):
    good = [s.probability for s in samples if s.error is None]
    if len(good) < min_valid:
        return Result("failed", None, f"only {len(good)} of {len(samples)} runs were usable", samples)
    note = f"median of {len(good)} of {len(samples)} runs, range {min(good):.0%} to {max(good):.0%}"
    return Result("ok", median(good), note, samples)


def still_open(con, run_id, q, fetch):
    """Never forecast something already decided. If the check itself fails, skip the question and log why."""
    try:
        problem = market.not_open_reason(q.source, fetch(q.source, q.source_id))
    except Exception as e:
        db.log_failure(con, run_id, q.source, f"status check: {q.title}", repr(e)[:300])
        return False
    if problem:
        db.add_rejections(con, run_id, [(q.source, q.source_id, q.title, problem)])
    return not problem


def known_settled(con):
    """Questions the evidence check already found to be settled. Without this they would be picked again every day."""
    return {tuple(r) for r in con.execute("SELECT DISTINCT source, source_id FROM rejections WHERE reason LIKE 'already settled:%'")}


def next_questions(con, run_id, now, n=5, fetch=market.fetch, skip=()):
    """Soonest to close first, one per category before any repeats. A question is only ever locked once."""
    done = {(f["question"]["source"], f["question"]["source_id"]) for f in ledger.entries(con, "forecast")} | set(skip)
    ready = []
    for q in sorted(db.load_questions(con), key=lambda q: (q.closes_at, q.source_id)):
        if (q.source, q.source_id) in done:
            continue
        why = reject_reason(q, now)
        if why:
            db.add_rejections(con, run_id, [(q.source, q.source_id, q.title, why)])
        else:
            ready.append(q)
    lanes = {c: [q for q in ready if q.category == c] for c in CATEGORIES}
    chosen = []
    while len(chosen) < n and any(lanes.values()):
        for c in CATEGORIES:
            while lanes[c] and len(chosen) < n:
                q = lanes[c].pop(0)
                if still_open(con, run_id, q, fetch):
                    chosen.append(q)
                    break
    con.commit()
    return chosen


def research(con, run_id, questions, now):
    """Return {question: [articles]} and record anything that failed or was blocked."""
    failures = []
    log = lambda *row: failures.append(row)
    pool, gdelt = news.fetch_feeds(log), news.Gdelt(log)
    good, blocked = news.screen(pool, now)
    found = {}
    for q in questions:
        extra, extra_blocked = news.screen(gdelt.search(q), now)
        blocked += extra_blocked
        found[q] = news.add_full_text(q, news.pick(q, good + extra), log)
    for row in failures:
        db.log_failure(con, run_id, *row)
    db.add_rejections(con, run_id, [("article", a.url, a.title, why) for a, why in blocked])
    con.commit()
    return found


def record(q, articles, version, prompt, result, price, model, *, role, origin="auto", own_prediction=None, extra=None):
    """Everything needed to understand or check this forecast later, in one self-contained document."""
    return {
        "schema": 1, "origin": origin, "version": version.name, "mode": version.mode, "role": role,
        "version_fingerprint": version.fingerprint,
        "question": {"source": q.source, "source_id": q.source_id, "title": q.title, "criteria": q.criteria,
                     "category": q.category, "url": q.url, "opened_at": q.opened_at and q.opened_at.isoformat(),
                     "closes_at": q.closes_at.isoformat()},
        "status": result.status, "probability": result.probability, "note": result.note,
        "runs": [asdict(s) for s in result.samples],
        "prompt": {"system": version.system, "user": prompt},
        "model": {**model, "temperature": version.temperature, "max_tokens": version.max_tokens, "runs": version.runs,
                  "min_valid_runs": version.min_valid_runs, "reply_schema": version.schema},
        "sources": [{"url": a.url, "source": a.source, "title": a.title, "published_at": a.published_at.isoformat(),
                     "retrieved_at": a.retrieved_at.isoformat(), "text": a.summary} for a in articles],
        "market": price, "own_prediction": own_prediction, "extra": extra or {}}


def lock(con, run_id, q, records, fetch=market.fetch, proof=None):
    """Check once more that the question is undecided, note the market price, then lock every version together.

    `records` takes the price and returns the documents, so no price exists until all model runs are finished."""
    try:
        snapshot = fetch(q.source, q.source_id)
        problem = market.not_open_reason(q.source, snapshot)
        if not problem and db.utcnow() >= q.closes_at:
            problem = "closing time has passed"
        if not problem and day_has_begun(q, db.utcnow()):       # it may have begun while the model was working
            problem = DAY_BEGUN
        price = None if problem else market.price(q.source, snapshot)
    except Exception as e:
        problem = f"could not confirm it was still open: {e!r}"[:300]
    if problem:
        db.log_failure(con, run_id, "lock", q.title, f"NOT LOCKED: {problem}")
        return None
    if price:
        price["fetched_at"] = db.utcnow().isoformat()
    added = ledger.append(con, [("forecast", r) for r in records(price)])
    ledger.write_proof(con, proof)
    return added


def forecast(con, n=5, say=print, ask=llm.ask, fetch=market.fetch, proof=None, versions=ACTIVE, main=MAIN):
    problems = ledger.verify(con, proof) + anchor.problems(con)
    if problems:
        raise SystemExit("Stopped: the permanent record failed its check.\n" + "\n".join(problems))
    try:
        _forecast_and_lock(con, n, say, ask, fetch, proof, versions, main)
    finally:        # even if a run is cut short, whatever it locked gets anchored
        line = anchor.write(con, proof=proof)
        if line:
            say(f"Anchored record {line['seq']} in {config.ANCHOR_PATH.name}. Push that file to GitHub to prove the time.")


def _forecast_and_lock(con, n, say, ask, fetch, proof, versions, main):
    now, run_id = db.utcnow(), db.start_run(con, "forecast")
    questions = next_questions(con, run_id, now, n, fetch, skip=known_settled(con))
    found = research(con, run_id, questions, now)
    locked = failed = settled = unsure = 0
    for q, checked in with_checks(con, run_id, questions, versions, say, ask):
        if why_settled(checked):
            settled += 1
            continue
        results = run_versions(con, run_id, q, versions, found[q], checked, say, ask)
        failed += sum(r.status == "failed" for *_, r in results)
        unsure += sum(r.status == NO_EVIDENCE for *_, r in results)
        model = llm.model_info()
        added = lock(con, run_id, q, lambda price: [
            record(q, articles, v, prompt, result, price, model, role="main" if v.name == main else "challenger",
                   extra=shown_to(v, checked))
            for v, articles, prompt, result in results], fetch, proof)
        locked += len(added or [])
        say(f"  LOCKED as records {added}" if added else "  NOT LOCKED, reason logged")
    summary = f"{len(questions)} questions, {locked} records locked, {failed} failed, {unsure} without evidence, {settled} already settled"
    db.finish_run(con, run_id, summary)
    say("\n" + summary)


def why_settled(checked):
    """The reason a question is already decided, from whichever evidence found it, or None."""
    return next((e.settled for e in checked.values() if e.settled), None)


def shown_to(version, checked):
    """What to save about the evidence behind this version's forecast. v1 and v3 have none beyond their articles."""
    return checked[version.evidence].as_dict() if version.evidence in checked else None


def with_checks(con, run_id, questions, versions, say, ask):
    """Yield (question, {kind of evidence: what was found}). A question found to be settled is logged with the reason."""
    levels, failures = [k for k in ("checked", "wider") if any(v.evidence == k for v in versions)], []
    library = evidence.Library(db.utcnow(), lambda *row: failures.append(row)) if levels and questions else None
    gather = {"checked": (evidence.gather, library), "wider": (wider.gather, wider.Library(library) if library else None)}
    for q in questions:
        say(f"\n{q.title}")
        checked = {}
        for level in levels if library else ():
            get, shelf = gather[level]
            e = checked[level] = get(q, shelf, db.utcnow(), library.log, ask)
            if len(levels) > 1:
                say(f"  Evidence for {', '.join(v.name for v in versions if v.evidence == level)}")
            say(f"  Past data: {e.base.text}\n  Evidence: {e.label}: {', '.join(e.sources) or 'none'}")
            for v in e.votes:
                say(f"  {'Referee' if v.get('step') else 'Settled check'}: {v['verdict']}" + (f", not trusted: {v['not_trusted_because']}" if v["not_trusted_because"] else ""))
            if e.settled:
                say(f"  SKIPPED, already settled: {e.settled}")
                db.add_rejections(con, run_id, [(q.source, q.source_id, q.title, f"already settled: {e.settled}")])
            elif e.warning:
                say(f"  WARNING, may be settled: {e.warning}")
            if e.note:
                say(f"  NOTE, saved but not shown to the forecaster: {e.note}")
            if e.settled:
                break
        while failures:
            db.log_failure(con, run_id, *failures.pop(0))
        while library and library.blocked:
            a, why = library.blocked.pop(0)
            db.add_rejections(con, run_id, [("article", a.url, a.title, why)])
        con.commit()
        yield q, checked


def run_versions(con, run_id, q, versions, basic, checked, say, ask):
    """Ask every version about one question. Returns [(version, articles, prompt, result)] and keeps a working copy."""
    asked_at, results = db.utcnow(), []
    qid = con.execute("SELECT id FROM questions WHERE source=? AND source_id=?", (q.source, q.source_id)).fetchone()[0]
    for v in versions:
        found = checked.get(v.evidence)         # None for v1 and v3
        shown = wider.shown(found) if v.evidence == "wider" else found
        articles = found.articles if found else basic
        prompt = build_prompt(q, articles, asked_at, v, evidence.sections(shown) if found else "")
        say(f"  {v.name}: {len(articles)} articles")
        if v.needs_evidence and not articles and found.base.rate is None:
            result = Result(NO_EVIDENCE, None, "no articles and no base rate were found, so no forecast was made")
        else:
            result = run_samples(v, prompt, ask, progress=lambda s: say(f"  {v.name} run {s.n}: " + (
                f"{s.probability:.0%} in {s.seconds:.0f}s" if s.error is None else f"FAILED {s.error}")),
                review=(lambda r: checks.problem(r, v.system + prompt, len(articles), shown.base)) if found else lambda r: None)
            if v.weak_pull and result.status == "ok" and (why := wider.why_settle(found)):
                before, result.probability = result.probability, wider.settle(result.probability, found.base.rate, v.weak_pull)
                result.note += (f". {why}, so {before:.0%} was moved to {result.probability:.0%}, towards the "
                                f"{found.base.rate:.0%} starting point")
        db.save_draft(con, run_id, qid, LLM_MODEL, v.name, v.system + "\n\n" + prompt, articles, result,
                      shown_to(v, checked))
        if result.status == "failed":
            db.log_failure(con, run_id, "model", f"{v.name}: {q.title}", result.note)
        results.append((v, articles, prompt, result))
        number = "" if result.probability is None else f"{result.probability:.0%} "
        say(f"  => {v.name} {result.status} {number}({result.note})")
    return results


def preview(con, version, n=5, say=print, ask=llm.ask, fetch=market.fetch):
    """Try a version on questions it has not seen. Saved as working copies: nothing is locked, scored or anchored."""
    now, run_id = db.utcnow(), db.start_run(con, f"preview {version.name}")
    seen = [tuple(r) for r in con.execute("SELECT q.source, q.source_id FROM drafts d JOIN questions q ON q.id = d.question_id"
                                          " WHERE d.method = ?", (version.name,))]
    questions, done = next_questions(con, run_id, now, n, fetch, skip=seen), 0
    basic = research(con, run_id, questions, now) if version.evidence == "basic" else {}
    for q, checked in with_checks(con, run_id, questions, [version], say, ask):
        if not why_settled(checked):
            run_versions(con, run_id, q, [version], basic.get(q), checked, say, ask)
            done += 1
    summary = f"{len(questions)} questions, {done} previewed with {version.name}, nothing locked"
    db.finish_run(con, run_id, summary)
    say("\n" + summary)
