import pytest

from forecaster import db, ledger, outcomes, scoring
from tests.test_outcomes import forecast


def outcome(source_id, result, at="2026-12-26T00:00:00+00:00"):
    return ("outcome", {"question": {"source": "polymarket", "source_id": source_id}, "result": result, "resolved_at": at})


@pytest.fixture
def con(monkeypatch, now):
    monkeypatch.setattr(db, "utcnow", lambda: now)
    return db.connect(":memory:")


def test_brier_by_hand():
    assert [round(scoring.brier(p, o), 4) for p, o in ((1, 1), (0, 1), (0.5, 0), (0.7, 1), (0.7, 0))] == [0, 1, 0.25, 0.09, 0.49]


def test_report_matches_hand_calculation_and_baselines_use_the_same_questions(con):
    ledger.append(con, [
        ("forecast", forecast("1", probability=0.8, market={"probability": 0.9})),
        ("forecast", forecast("2", probability=0.3, market={"probability": 0.1})),
        ("forecast", forecast("3", probability=0.6)), outcome("1", "YES"), outcome("2", "NO"), outcome("3", "NO")])
    r = scoring.report(scoring.scored(con)[0])["v3"]
    assert r["n"] == 3 and r["market_n"] == 2 and r["always_50"] == 0.25
    assert r["brier"] == pytest.approx((0.04 + 0.09 + 0.36) / 3) and r["always_no"] == pytest.approx(1 / 3)
    assert r["market"] == pytest.approx(0.01) and r["brier_where_priced"] == pytest.approx(0.065)


def test_unscored_forecasts_are_counted_with_a_reason_never_hidden(con):
    ledger.append(con, [("forecast", forecast(str(i))) for i in range(6)]
                  + [("forecast", forecast("6", status="failed", probability=None))]
                  + [("forecast", forecast("7", status="no evidence", probability=None))]
                  + [outcome("0", "CANCELED"), outcome("1", "SPLIT"), outcome("2", "CONDITION_NOT_MET"), outcome("3", "OPINION"),
                     outcome("4", "YES", "2026-12-21T11:59:00+00:00"), outcome("6", "YES"), outcome("7", "YES")])
    rows, skipped = scoring.scored(con)
    assert rows == [] and {why for _, why in skipped} == {
        "canceled", "split", "condition not met", "opinion", "locked after the result was already in",
        "waiting for the official result", "forecast failed",
        "no evidence, so no forecast was made"}


def test_own_questions_never_mix_with_automatic_ones(con):
    ledger.append(con, [("forecast", forecast("1", origin="user", own_prediction=0.6)), ("forecast", forecast("2")),
                        outcome("1", "YES"), outcome("2", "YES")])
    assert [r["question"][1] for r in scoring.scored(con)[0]] == ["2"]
    assert [(r["question"][1], r["own"]) for r in scoring.scored(con, "user")[0]] == [("1", 0.6)]


def test_corrected_result_changes_the_score(con):
    ledger.append(con, [("forecast", forecast("1", probability=1.0)), outcome("1", "YES"), outcome("1", "NO")])
    assert scoring.report(scoring.scored(con)[0])["v3"]["brier"] == 1


def test_versions_are_compared_only_on_shared_questions(con):
    ledger.append(con, [("forecast", forecast("1", probability=0.9)), ("forecast", forecast("1", version="v1", probability=0.6)),
                        ("forecast", forecast("2", probability=0.0)), outcome("1", "YES"), outcome("2", "YES")])
    h = scoring.head_to_head(scoring.scored(con)[0], "v3", "v1")
    assert (h["n"], h["v3_closer"], h["v1_closer"]) == (1, 1, 0) and h["v3"] == pytest.approx(0.01)


def test_label_changes_at_fifty():
    assert [scoring.judge(n) for n in (0, 49, 50)] == ["Too early to judge", "Too early to judge", "Enough to start judging"]


def test_calibration_groups_and_edges():
    rows = [{"p": p, "happened": h} for p, h in ((0.0, 0), (0.05, 1), (0.3, 0), (0.7, 1), (1.0, 1))]
    c = scoring.calibration(rows)
    assert [(b["from"], b["n"]) for b in c] == [(0.0, 2), (0.3, 1), (0.7, 1), (0.9, 1)]
    assert c[0]["said"] == pytest.approx(0.025) and c[0]["happened"] == 0.5


def test_every_result_is_either_scored_or_explained():
    assert set(outcomes.SCORED) | outcomes.UNSCORED == {"YES", "NO", "CANCELED", "SPLIT", "CONDITION_NOT_MET", "OPINION"}


def test_against_market_names_a_leader_but_only_from_priced_questions(con):
    assert scoring.against_market([])["leader"] is None
    ledger.append(con, [
        ("forecast", forecast("1", probability=0.8, market={"probability": 0.6})),
        ("forecast", forecast("2", probability=0.3, market={"probability": 0.1})),
        ("forecast", forecast("3", probability=0.6)), outcome("1", "YES"), outcome("2", "NO"), outcome("3", "NO")])
    m = scoring.against_market(scoring.scored(con)[0])
    assert m["n"] == 2 and not m["enough"] and m["leader"] == "ai" and (m["ai_closer"], m["market_closer"]) == (1, 1)
    assert m["ai"] == pytest.approx(0.065) and m["market"] == pytest.approx(0.085)
    rows = [{"p": 0.5, "market": 0.9, "happened": 1}] * 50
    assert scoring.against_market(rows)["enough"] and scoring.against_market(rows)["leader"] == "market"
    assert scoring.against_market([{"p": 0.5, "market": 0.5, "happened": 1}])["leader"] == "tie"
