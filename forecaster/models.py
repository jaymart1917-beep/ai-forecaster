from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Question:
    """A candidate question. There is intentionally no price or probability field."""
    source: str
    source_id: str
    event_key: str        # questions sharing this come from the same parent event
    title: str
    criteria: str         # resolution rules, treated as untrusted text
    category: str
    url: str
    opened_at: datetime | None
    closes_at: datetime
    activity: float       # volume (Polymarket) or bettor count (Manifold); ranking only
