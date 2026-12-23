import pytest

from forecaster.dedupe import is_duplicate

SAME = [
    ("Will the Iranian regime fall before 2027?", "Will Iran's regime fall in 2026?"),
    ("Hantavirus pandemic in 2026?", "Hantavirus pandemic in 2026? [Polymarket]"),
    ("Will Trump acquire Greenland before 2027?", "Will the US acquire part of Greenland in 2026?"),
    ("Will the Fed cut rates by December 31?", "Will the Federal Reserve cut rates before January?"),
    ("Will CPI rise 0.2% in November?", "Will CPI rise 0.3% in November?"),
    # Real pair that slipped through on 21 Dec 2026.
    ("Jensen Huang announced resignation or removal again by December 31, 2026?",
     "Will Jensen Huang cease to be CEO of Nvidia again before the end of 2026?"),
    ("Xi Jinping out before 2027?", "Will Xi Jinping resign by December 31?"),
]
DIFFERENT = [
    ("US strike on Mexico by December 31?", "US strike on Colombia by December 31?"),
    ("Will SpaceX launch Starship in December?", "Will OpenAI release a new model in December?"),
    ("Will Japan raise interest rates?", "Will Mexico raise interest rates?"),
    ("Will Zelenskyy and Putin meet?", "Will Russia capture Lyman?"),
]


@pytest.mark.parametrize("a,b", SAME)
def test_near_duplicates_are_caught_both_ways(make, a, b):
    a, b = make(a), make(b, source="manifold")
    assert is_duplicate(a, b) and is_duplicate(b, a)


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_different_questions_are_kept_both_ways(make, a, b):
    a, b = make(a), make(b, source="manifold")
    assert not is_duplicate(a, b) and not is_duplicate(b, a)


def test_same_parent_event_is_a_duplicate_even_with_different_words(make):
    assert is_duplicate(make("Will Alice win?", event="e1"), make("Will Bob win?", event="e1"))


def test_event_keys_from_different_sources_do_not_collide(make):
    assert not is_duplicate(make("Will Alice win?", event="7"), make("Storm hits Cuba?", event="7", source="manifold"))


def test_same_question_in_a_later_period_is_not_a_duplicate(make):
    assert not is_duplicate(make("Will the Fed cut rates?", days=1), make("Will the Fed cut rates?", days=13))
