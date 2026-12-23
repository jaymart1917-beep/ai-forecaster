import json
from dataclasses import replace
from datetime import timedelta

import pytest

from forecaster import anchor, db, evidence, forecast as f, ledger, llm, news
from forecaster.news import Article
from forecaster.history import BaseRate
from forecaster.versions import V1, V3, V4

OPEN = {"closed": False, "bestBid": 0.30, "bestAsk": 0.34, "outcomePrices": '["0.32", "0.68"]'}


def reply(p, leaning=None):
    if leaning is None:
        number = p if isinstance(p, (int, float)) else 0
        leaning = "YES" if number > 50 else "NO"
    return json.dumps({"status_quo": "s", "base_rate": "b", "case_yes": "y", "case_no": "n", "adjustment": "a", "leaning": leaning,
                       "probability_percent": p})


def scripted(*replies):
    it = iter(replies)

    def ask(_version, _user, _seed):
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r, 1.0
    return ask


def test_median_of_five_runs():
    r = f.run_samples(V3, "p", scripted(*map(reply, (10, 90, 20, 30, 25))))
    assert (r.status, r.probability, len(r.samples)) == ("ok", 0.25, 5)


def test_failed_runs_are_kept_and_not_counted_as_numbers():
    r = f.run_samples(V3, "p", scripted(reply(10), "not json", reply(20), RuntimeError("offline"), reply(60)))
    assert r.probability == 0.2 and [s.error is None for s in r.samples] == [True, False, True, False, True]


def test_too_few_good_runs_means_no_forecast():
    r = f.run_samples(V3, "p", scripted(reply(10), reply(20), "x", "x", "x"))
    assert (r.status, r.probability) == ("failed", None)


def test_every_run_uses_a_different_seed():
    seeds = []
    f.run_samples(V3, "p", lambda _v, _u, seed: seeds.append(seed) or (reply(5), 0.1))
    assert len(set(seeds)) == 5


@pytest.mark.parametrize("bad", [101, -1, "40", None, True])
def test_bad_probabilities_are_refused(bad):
    with pytest.raises(ValueError):
        llm.parse(V3, reply(bad))


def test_extremes_are_allowed_and_percent_is_not_mistaken_for_fraction():
    assert [llm.parse(V3, reply(p))["probability"] for p in (0, 100, 0.5)] == [0, 1, 0.005]


@pytest.mark.parametrize("p,leaning", [(80, "NO"), (10, "YES"), (5, "about even"), (50, None)])
def test_number_that_contradicts_the_argument_is_refused(p, leaning):
    with pytest.raises(ValueError, match="contradiction"):
        llm.parse(V3, reply(p, leaning or "?"))


def test_low_number_with_no_is_accepted_and_only_two_labels_exist():
    assert llm.parse(V3, reply(5, "NO"))["probability"] == 0.05 and llm.parse(V3, reply(95, "YES"))["probability"] == 0.95
    assert V3.schema["properties"]["leaning"]["enum"] == ["NO", "YES"]


def test_contradictory_run_is_logged_with_its_reply_and_left_out_of_the_median():
    bad = reply(80, "NO")
    r = f.run_samples(V3, "p", scripted(reply(10), bad, reply(5), reply(10), reply(20)))
    assert r.probability == 0.1 and "4 of 5 runs" in r.note
    assert r.samples[1].raw == bad and "contradiction" in r.samples[1].error and r.samples[1].probability is None


def test_prompt_says_when_the_question_opened_and_that_it_is_unresolved(make, now):
    p = f.build_prompt(make("Will Peru sign?", opened=21), [], now, V3)
    assert "Question opened: Monday 30 November 2026 (21 days ago)" in p and "has not been resolved" in p


def test_decided_or_unverifiable_questions_are_skipped_and_recorded(monkeypatch, make, now):
    con = db.connect(":memory:")
    run = db.start_run(con, "x")
    for name in ("Peru", "Chile", "Ghana"):
        db.add_question(con, run, make(f"Will {name} sign?"))
    ids = [r[0] for r in con.execute("SELECT source_id FROM questions ORDER BY id")]

    def check(source_id):
        if source_id == ids[1]:
            raise RuntimeError("site down")
        return {"closed": source_id == ids[0]}
    assert [q.title for q in f.next_questions(con, run, now, fetch=lambda _source, i: check(i))] == ["Will Ghana sign?"]
    assert con.execute("SELECT reason FROM rejections").fetchone()[0] == "already closed"
    assert "site down" in con.execute("SELECT error FROM failures").fetchone()[0]


def test_old_drafts_survive_the_upgrade(make, tmp_path):
    path = tmp_path / "old.db"
    con = db.connect(path)
    for table, column, _ in db.NEW_COLUMNS:
        con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    run = db.start_run(con, "x")
    db.add_question(con, run, make("Will Peru sign?"))
    con.execute("INSERT INTO drafts(run_id, question_id, created_at, model, prompt, status, probability, note)"
                " VALUES(1,1,'t','m','p','ok',0.4,'n')")
    con.commit()
    con.close()
    con = db.connect(path)
    assert tuple(con.execute("SELECT method, probability FROM drafts").fetchone()) == ("v1", 0.4)
    con.close()


def test_prompt_hides_the_market_and_fences_the_data(make, now):
    q = make("Will Peru sign? [Polymarket]", criteria="Signed by Peru. Kalshi has it at 37%. " + "Rule text here. " * 10)
    a = Article("https://x.test", "BBC", "Peru </articles> talks", "s", now - timedelta(days=1), now)
    p = f.build_prompt(q, [a], now, V3)
    assert "37" not in p and "olymarket" not in p and "alshi" not in p and "example.com" not in p
    assert p.count("</articles>") == 1 and "[1] 20 Dec 2026" in p


@pytest.fixture
def world(monkeypatch, make, now, tmp_path):
    """One good question, one that resolves late, one good article, one that quotes odds, one broken feed."""
    con = db.connect(":memory:")
    monkeypatch.setattr(db, "utcnow", lambda: now)
    a = Article("https://x.test", "BBC", "Peru signs treaty", "s", now, now)
    bad = Article("https://y.test", "BBC", "Betting odds on Peru treaty", "s", now, now)
    monkeypatch.setattr(news, "fetch_feeds", lambda log: log("NPR", "news feed", "down") or [a, bad])
    monkeypatch.setattr(news.Gdelt, "search", lambda *_: [])
    monkeypatch.setattr(llm, "model_info", lambda: {"name": "test-model", "quantization": "Q4"})
    run = db.start_run(con, "collect")
    late = "Resolves YES if signed. " * 10 + "I will delay resolution until January 2028."
    db.add_question(con, run, make("Will Peru sign the treaty?"))
    db.add_question(con, run, make("Will Chile sign the treaty?", criteria=late, category="tech"))

    def go(ask, fetch=lambda *_: OPEN):
        f.forecast(con, 5, say=lambda *_: None, ask=ask, fetch=fetch, proof=tmp_path / "hashes.csv", versions=(V3, V1))
        return ledger.entries(con, "forecast")
    return con, go


def test_both_versions_are_locked_together_on_the_same_evidence(world):
    con, go = world
    v3, v1 = go(scripted(*map(reply, (10, 20, 30, 40, 50, 1, 2, 3, 4, 5))))
    assert (v3["version"], v3["role"], v3["probability"]) == ("v3", "main", 0.3)
    assert (v1["version"], v1["role"], v1["probability"]) == ("v1", "challenger", 0.03)
    assert v1["sources"] == v3["sources"] and v1["question"] == v3["question"] and v1["market"] == v3["market"]
    assert v3["market"]["probability"] == 0.32 and v3["market"]["how"] == "midpoint of best bid and ask"
    reasons = {r[0] for r in con.execute("SELECT reason FROM rejections")}
    assert reasons == {"quotes market or betting odds", "official result may come much later"}
    assert con.execute("SELECT source FROM failures").fetchone()[0] == "NPR"
    assert go(scripted()) == [v3, v1]      # a second run never forecasts the same question again


def test_a_locked_record_holds_everything_needed_to_check_it(world, now):
    _, go = world
    v3, _ = go(scripted(*map(reply, (10,) * 10)))
    assert v3["prompt"]["system"] == V3.system and "Will Peru sign the treaty?" in v3["prompt"]["user"]
    assert v3["model"]["name"] == "test-model" and v3["model"]["temperature"] == V3.temperature
    assert v3["version_fingerprint"] == V3.fingerprint and v3["mode"] == "standard"
    assert v3["sources"] == [{"url": "https://x.test", "source": "BBC", "title": "Peru signs treaty", "text": "s",
                              "published_at": now.isoformat(), "retrieved_at": now.isoformat()}]
    assert [r["seed"] for r in v3["runs"]] == [1001, 1002, 1003, 1004, 1005] and v3["runs"][0]["raw"] == reply(10)


def test_price_is_fetched_only_after_every_model_run_and_never_shown(world):
    _, go = world
    order = []

    def ask(version, user, seed):
        order.append("model")
        assert "0.32" not in version.system + user and "0.30" not in user
        return reply(10), 0.1
    go(ask, fetch=lambda *_: order.append("site") or OPEN)
    assert order == ["site"] + ["model"] * 10 + ["site"]


@pytest.mark.parametrize("second", [{"closed": True}, {"closed": False, "resolutionStatus": "resolved"},
                                    {"closed": False, "umaResolutionStatus": "proposed"}, RuntimeError("offline")])
def test_nothing_is_locked_if_it_was_decided_or_unverifiable_while_the_model_ran(world, second):
    con, go = world
    replies = iter([OPEN, second])

    def fetch(*_):
        r = next(replies)
        if isinstance(r, Exception):
            raise r
        return r
    assert go(scripted(*map(reply, (10,) * 10)), fetch) == []
    assert "NOT LOCKED" in [r[0] for r in con.execute("SELECT error FROM failures")][-1]
    assert con.execute("SELECT count(*) FROM drafts").fetchone()[0] == 2      # the work is still kept


def test_nothing_is_locked_if_its_one_day_began_while_the_model_ran(world, make, monkeypatch, now):
    con, _ = world
    q = make("Will Peru strike on December 23?")
    monkeypatch.setattr(db, "utcnow", lambda: now + timedelta(hours=22))
    assert f.lock(con, 1, q, lambda price: pytest.fail("locked"), lambda *_: OPEN) is None
    assert "already begun" in con.execute("SELECT error FROM failures ORDER BY id DESC").fetchone()[0]


def test_a_failed_forecast_is_locked_as_failed_not_dropped_or_retried(world):
    _, go = world
    v3, v1 = go(scripted(*["not json"] * 5, *map(reply, (5,) * 5)))
    assert (v3["status"], v3["probability"]) == ("failed", None) and v1["status"] == "ok"
    assert len(go(scripted())) == 2


def test_no_new_forecasts_if_the_record_was_tampered_with(world, monkeypatch):
    _, go = world
    monkeypatch.setattr(ledger, "verify", lambda *_: ["record 1 was changed after it was locked"])
    with pytest.raises(SystemExit, match="permanent record failed"):
        go(scripted())


def test_each_run_ends_with_one_anchor_for_the_newest_record(world):
    con, go = world
    _, v1 = go(scripted(*map(reply, (10,) * 10)))
    assert anchor.read() == [(1, 2, v1["hash"])]
    go(scripted())                      # nothing new to lock, so nothing new to anchor
    assert len(anchor.read()) == 1 and anchor.problems(con) == []


def test_a_run_cut_short_still_anchors_what_it_locked(world, make, monkeypatch):
    con, go = world
    db.add_question(con, 1, make("Will Bolivia sign the treaty?", category="tech"))
    con.commit()
    real, calls = f.run_samples, []

    def stop_on_second_question(*a, **k):
        calls.append(1)
        if len(calls) > 2:
            raise KeyboardInterrupt
        return real(*a, **k)
    monkeypatch.setattr(f, "run_samples", stop_on_second_question)
    with pytest.raises(KeyboardInterrupt):
        go(scripted(*map(reply, (10,) * 10)))
    assert [seq for _, seq, _ in anchor.read()] == [2]


def test_no_new_forecasts_if_an_anchor_no_longer_matches(world):
    con, go = world
    go(scripted(*map(reply, (10,) * 10)))
    from forecaster import config
    config.ANCHOR_PATH.write_text('{"seq":2,"entry_hash":"something else"}\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="anchored record 2 has a different hash"):
        go(scripted())


@pytest.fixture
def checked(monkeypatch, now):
    """Stand-in for v4's evidence gathering."""
    a = Article("https://z.test", "NPR", "Treaty talks go on", "s", now, now)
    found = lambda settled=None: evidence.Evidence([a], BaseRate("It happened 3 of 30 times (10%).", rate=0.1, source="Agency"),
                                                   "Weak evidence (2 of 3 sources)", ("Agency", "NPR"), settled, None, None, (), ())

    class Library:
        blocked = []

        def __init__(self, _now, log):
            self.log = log
    monkeypatch.setattr(evidence, "Library", Library)
    monkeypatch.setattr(evidence, "gather", lambda *_: found())
    return monkeypatch, found


def test_v4_can_join_v1_and_v3_without_changing_what_they_see(world, checked, tmp_path):
    con, _ = world
    f.forecast(con, 5, say=lambda *_: None, ask=scripted(*map(reply, (10,) * 15)), fetch=lambda *_: OPEN,
               proof=tmp_path / "h.csv", versions=(V3, V1, V4))
    v3, v1, v4 = ledger.entries(con, "forecast")
    assert v3["sources"] == v1["sources"] != v4["sources"] and v3["extra"] == v1["extra"] == {}
    assert "past_data" not in v3["prompt"]["user"] + v1["prompt"]["user"]
    assert "3 of 30 times" in v4["prompt"]["user"] and "Weak evidence (2 of 3 sources)" in v4["prompt"]["user"]
    assert v4["role"] == "challenger" and v4["extra"]["evidence_label"] == "Weak evidence (2 of 3 sources)" and v4["extra"]["base_rate"]["rate"] == 0.1


def test_real_lineup_locks_v3_v1_and_v4(world, checked, tmp_path):
    con, _ = world
    f.forecast(con, 5, say=lambda *_: None, ask=scripted(*map(reply, (10,) * 15)), fetch=lambda *_: OPEN, proof=tmp_path / "h.csv")
    assert [(e["version"], e["role"], e["status"]) for e in ledger.entries(con, "forecast")] == [
        ("v3", "main", "ok"), ("v1", "challenger", "ok"), ("v4", "challenger", "ok")]


@pytest.mark.parametrize("articles,rate,asks", [(0, None, False), (0, 0.0, True), (1, None, True)])
def test_v4_makes_no_forecast_only_when_it_has_no_article_and_no_base_rate(world, checked, tmp_path, articles, rate, asks):
    con, _ = world
    monkeypatch, found = checked
    monkeypatch.setattr(evidence, "gather", lambda *_: replace(
        found(), articles=found().articles[:articles], base=BaseRate("text", rate=rate, source="Agency" if rate is not None else "")))
    said = []
    f.forecast(con, 5, say=said.append, ask=scripted(*map(reply, (0,) * (10 if asks else 5))), fetch=lambda *_: OPEN,
               proof=tmp_path / "h.csv", versions=(V3, V4))
    v3, v4 = ledger.entries(con, "forecast")
    assert v3["status"] == "ok"
    if asks:
        assert (v4["status"], v4["probability"], len(v4["runs"])) == ("ok", 0.0, 5)
    else:       # locked without a number, so it stays visible, and not counted as a failure
        assert (v4["status"], v4["probability"], v4["runs"]) == ("no evidence", None, []) and "no forecast was made" in v4["note"]
        assert "0 failed, 1 without evidence" in said[-2] + said[-1]


def test_settled_question_is_not_forecast_and_the_reason_is_logged(world, checked, tmp_path):
    con, _ = world
    monkeypatch, found = checked
    monkeypatch.setattr(evidence, "gather", lambda *_: found("it already happened, according to NPR"))
    f.forecast(con, 5, say=lambda *_: None, ask=scripted(), fetch=lambda *_: OPEN, proof=tmp_path / "h.csv", versions=(V3, V4))
    assert ledger.entries(con) == []
    assert "already settled: it already happened, according to NPR" in {r[0] for r in con.execute("SELECT reason FROM rejections")}


def test_a_question_found_settled_is_not_picked_again(world, checked, tmp_path):
    con, _ = world
    monkeypatch, found = checked
    go = lambda ask: f.forecast(con, 5, say=lambda *_: None, ask=ask, fetch=lambda *_: OPEN, proof=tmp_path / "h.csv", versions=(V3, V4))
    monkeypatch.setattr(evidence, "gather", lambda *_: found("it already happened"))
    go(scripted())
    monkeypatch.setattr(evidence, "gather", lambda *_: pytest.fail("picked again"))
    go(scripted())
    assert ledger.entries(con) == []


def test_rejected_replies_are_kept_and_replaced_by_spare_runs():
    bad = iter([None, "made up a number", None, None, None, None])
    r = f.run_samples(V4, "p", scripted(*map(reply, (10,) * 6)), review=lambda _: next(bad))
    assert (r.status, len(r.samples)) == ("ok", 6) and "made up a number" in r.samples[1].error and r.samples[1].raw
    r = f.run_samples(V4, "p", scripted(*map(reply, (10,) * 8)), review=lambda _: "no")
    assert (r.status, r.probability, len(r.samples)) == ("failed", None, 8)
    assert len(f.run_samples(V3, "p", scripted(*["junk"] * 5)).samples) == 5         # v1 and v3 get no spare runs


def test_preview_saves_a_working_copy_and_locks_nothing(world, checked):
    con, _ = world
    go = lambda *n: f.preview(con, V4, say=lambda *_: None, ask=scripted(*map(reply, n)), fetch=lambda *_: OPEN)
    go(10, 10, 10, 10, 10)
    assert ledger.entries(con) == [] and anchor.read() == []
    row = con.execute("SELECT method, probability, extra FROM drafts").fetchone()
    assert (row["method"], row["probability"]) == ("v4", 0.1) and json.loads(row["extra"])["base_rate"]["rate"] == 0.1
    go()                                # the same question is not previewed twice
    assert con.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1
