from datetime import timedelta

import pytest

from forecaster import db, ledger, market, outcomes

PM = {"closed": True, "umaResolutionStatus": "resolved", "outcomePrices": '["1", "0"]', "closedTime": "2026-12-26 05:00:00+00"}


def forecast(source_id="1", source="polymarket", version="v3", **more):
    return {"origin": "auto", "version": version, "role": "main", "status": "ok", "probability": 0.3, "own_prediction": None,
            "market": None, "question": {"source": source, "source_id": source_id, "title": f"Q{source_id}", "url": "u"}, **more}


@pytest.fixture
def con(monkeypatch, now):
    monkeypatch.setattr(db, "utcnow", lambda: now)
    c = db.connect(":memory:")
    ledger.append(c, [("forecast", forecast()), ("forecast", forecast(version="v1"))])
    return c


@pytest.mark.parametrize("change,result", [
    ({}, "YES"), ({"outcomePrices": '["0", "1"]'}, "NO"), ({"outcomePrices": '["0.5", "0.5"]'}, "SPLIT"),
    ({"umaResolutionStatus": None, "resolutionStatus": "resolved"}, "YES")])
def test_polymarket_results_in_both_formats(change, result):
    assert market.outcome("polymarket", {**PM, **change})["result"] == result


@pytest.mark.parametrize("change", [{"closed": False}, {"umaResolutionStatus": None}, {"umaResolutionStatus": "proposed"},
                                    {"umaResolutionStatus": "disputed"}])
def test_nothing_is_recorded_until_the_result_is_final(change):
    assert market.outcome("polymarket", {**PM, **change}) is None


def test_price_near_certain_is_not_a_result():
    assert market.outcome("polymarket", {"closed": False, "outcomePrices": '["0.999", "0.001"]'}) is None
    with pytest.raises(ValueError, match="unrecognised"):
        market.outcome("polymarket", {**PM, "outcomePrices": '["0.97", "0.03"]'})


@pytest.mark.parametrize("raw,result", [("YES", "YES"), ("NO", "NO"), ("CANCEL", "CANCELED"), ("MKT", "SPLIT")])
def test_manifold_results(raw, result):
    m = {"isResolved": True, "resolution": raw, "resolutionTime": 1797910922644}
    assert market.outcome("manifold", m)["result"] == result
    assert market.outcome("manifold", {"isResolved": False}) is None


def test_one_lookup_covers_every_version_and_is_recorded_once(con, tmp_path):
    calls, proof = [], tmp_path / "h.csv"
    fetch = lambda *k: calls.append(k) or PM
    fresh, fixed, waiting = outcomes.check(con, fetch, proof)
    assert len(calls) == 1 and fresh[0][1] == "YES" and not fixed and not waiting
    assert outcomes.check(con, fetch, proof) == ([], [], []) and len(ledger.entries(con, "outcome")) == 1
    assert ledger.verify(con, proof) == []


def test_unresolved_and_failed_lookups_keep_waiting_and_failures_are_logged(con, tmp_path):
    assert len(outcomes.check(con, lambda *_: {"closed": False}, tmp_path / "h.csv")[2]) == 1

    def down(*_):
        raise RuntimeError("site down")
    assert len(outcomes.check(con, down, tmp_path / "h.csv")[2]) == 1
    assert "site down" in con.execute("SELECT error FROM failures").fetchone()[0] and not ledger.entries(con, "outcome")


def test_correction_is_added_and_the_first_result_stays(con, tmp_path):
    proof = tmp_path / "h.csv"
    outcomes.check(con, lambda *_: PM, proof)
    _, fixed, _ = outcomes.check(con, lambda *_: {**PM, "outcomePrices": '["0", "1"]'}, proof)
    first, second = ledger.entries(con, "outcome")
    assert (first["result"], second["result"], second["replaces"]) == ("YES", "NO", first["seq"]) and len(fixed) == 1
    assert outcomes.latest(con)[("polymarket", "1")]["result"] == "NO"


def test_failed_recheck_does_not_undo_a_known_result(con, tmp_path):
    outcomes.check(con, lambda *_: PM, tmp_path / "h.csv")
    assert outcomes.check(con, lambda *_: {"closed": False}, tmp_path / "h.csv") == ([], [], [])
    assert outcomes.latest(con)[("polymarket", "1")]["result"] == "YES"


def test_old_results_stop_being_rechecked(con, tmp_path, monkeypatch, now):
    outcomes.check(con, lambda *_: PM, tmp_path / "h.csv")
    monkeypatch.setattr(db, "utcnow", lambda: now + timedelta(days=31))
    calls = []
    outcomes.check(con, lambda *k: calls.append(k) or PM, tmp_path / "h.csv")
    assert not calls


@pytest.mark.parametrize("m,expected", [
    ({"bestBid": 0.30, "bestAsk": 0.34, "outcomePrices": '["0.9", "0.1"]'}, 0.32),
    ({"bestBid": 0.01, "bestAsk": 0.99, "outcomePrices": '["0.4", "0.6"]'}, 0.4), ({"outcomePrices": '["0.4", "0.6"]'}, 0.4),
    ({}, None)])
def test_market_price_choice(m, expected):
    p = market.price("polymarket", m)
    assert (p and p["probability"]) == expected
