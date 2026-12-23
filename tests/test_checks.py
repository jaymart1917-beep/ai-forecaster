import pytest

from forecaster.checks import problem, trend
from forecaster.history import BaseRate

PROMPT = "The rate was 2.8% in May and 3.0% in October. It was in range 13 of 21 times (62%). [1] News"
UP = BaseRate("t", rate=0.62, recent=(("May", 2.8), ("Jun", 2.9), ("Jul", 2.9), ("Oct", 3.0)))
NONE = BaseRate("No base rate found.")


def check(p=0.62, base=UP, articles=1, **text):
    return problem({"status_quo": "s", "case_yes": "y", "case_no": "n", "adjustment": "Nothing moves me from the starting point.", **text, "probability": p},
                   PROMPT, articles, base)


@pytest.mark.parametrize("text", [
    dict(case_yes="It fell from 3.0% to 2.8% in 13 of 21 cases [1]."), dict(case_no="The articles do not say that any case has been reported."),
    dict(status_quo="The November figure has not been released yet."), dict(status_quo="No new case has been reported since the question opened."),
    dict(case_no="The rising trend may continue."), dict(status_quo="If no case has been confirmed by the deadline, it resolves NO.")])
def test_sound_replies_pass(text):
    assert check(**text) is None


@pytest.mark.parametrize("text,why", [
    (dict(case_yes="It was 4.7% last year."), "none of its sources: 4.7"), (dict(case_yes="Article 3 says so."), "does not exist"),
    (dict(case_yes="There is a downward trend."), "official values went up"), (dict(case_yes="A trend of declining rates."), "went up"),
    (dict(status_quo="No confirmed MERS case has been reported outside China."), "silence as proof"),
    (dict(case_no="This is supported by the lack of recent activity from Epoch AI."), "silence as proof")])
def test_unsupported_claims_are_rejected(text, why):
    assert why in check(**text)


def test_leaving_the_starting_point_needs_a_named_article():
    assert "without naming an article" in check(p=0.30)
    assert check(p=0.30, adjustment="Article [1] points to a lower figure.") is None and check(p=0.60) is None
    assert check(p=0.30, base=NONE) is None         # no starting point, nothing to leave


def test_trend_needs_a_clear_direction():
    assert trend(UP.recent) == 1 and trend((("a", 2.4), ("b", 2.5), ("c", 2.4))) == 0 and trend(()) == 0
    assert trend((("a", 3.0), ("b", 2.9), ("c", 2.7))) == -1
