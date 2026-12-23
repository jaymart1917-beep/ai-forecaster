import json

import pytest

from forecaster import llm
from forecaster.versions import ACTIVE, MAIN, V1, V3, V4

# If one of these fails you have edited a frozen version. Undo it and add a new version instead.
FROZEN = {"v1": "a6ab806d9762a36af1e5c8095a9964f52212e43ac4cf1f17f796ef47602c399e",
          "v3": "3b104b6e13fdf9c6524d72e02bd679daf6872114b5bc5b5c277c9cb4d668aa6c",
          "v4": "5d72af8c8b25aab51495f9ec2aba6e07b40ca54462cfa8bb20f94ad19d907b6b"}


def test_locked_versions_never_change():
    assert {v.name: v.fingerprint for v in (V1, V3, V4)} == FROZEN


def test_v3_is_main_and_the_others_run_beside_it():
    assert MAIN == "v3" and [v.name for v in ACTIVE] == ["v3", "v1", "v4"]


def test_number_comes_after_the_reasoning():
    for v in (V1, V3):
        assert v.schema["required"][-1] == "probability_percent"


def test_v4_is_never_told_to_stay_on_one_side_of_fifty():
    assert "below 50" not in V4.system and "above 50" not in V4.system and "50" not in V4.system


@pytest.mark.parametrize("leaning,p,ok", [("NO", 58, True), ("YES", 42, True), ("NO", 62, False), ("YES", 38, False)])
def test_v4_only_rejects_clear_contradictions(leaning, p, ok):
    text = json.dumps({"status_quo": "s", "case_yes": "y", "case_no": "n", "adjustment": "a", "leaning": leaning, "probability_percent": p})
    if ok:
        assert llm.parse(V4, text)["probability"] == p / 100
    else:
        with pytest.raises(ValueError, match="contradiction"):
            llm.parse(V4, text)


def test_changing_the_checks_changes_v4_but_not_v1_or_v3(monkeypatch):
    from forecaster import config
    before = V4.fingerprint
    monkeypatch.setattr(config, "MIN_SOURCES", 1)
    assert V4.fingerprint != before and {v.name: v.fingerprint for v in (V1, V3)} == {n: FROZEN[n] for n in ("v1", "v3")}
