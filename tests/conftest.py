import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from forecaster import config  # noqa: E402
from forecaster.models import Question  # noqa: E402

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def never_touch_real_records(monkeypatch, tmp_path):
    """Every test gets its own database and proof file, whatever defaults it relies on."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "PROOF_PATH", tmp_path / "proof" / "hashes.csv")
    monkeypatch.setattr(config, "ANCHOR_PATH", tmp_path / "proof" / "anchors.jsonl")
    monkeypatch.setattr(config, "OFFICIAL_CACHE", tmp_path / "official")
    monkeypatch.setattr(config, "PAST_PATH", tmp_path / "past_questions.json")


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def make():
    ids = iter(range(10_000))

    def _make(title, days=5, source="polymarket", event=None, category="world", activity=1.0, criteria=None, opened=10,
              closes_at=None):
        i = str(next(ids))
        return Question(source, i, event or f"event-{i}", title, "Resolves YES if it happens. " * 10 if criteria is None
                        else criteria, category, "https://example.com", NOW - timedelta(days=opened),
                        closes_at or NOW + timedelta(days=days), activity)
    return _make
