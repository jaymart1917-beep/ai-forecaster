"""Polymarket Gamma API, public read-only listing. No account, no orders."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from ..config import FRESH_DAYS, WINDOW_DAYS
from ..http import get_json
from ..models import Question

BASE = "https://gamma-api.polymarket.com"
TAGS = ("economy", "economic-policy", "business", "tech", "ai", "science", "climate-science",
        "geopolitics", "world", "global-elections")
SKIP_TAGS = {"sports", "esports", "games", "crypto", "crypto-prices", "up-or-down", "hit-price", "celebrities",
             "music", "movies", "fdv", "airdrops", "token-launch", "pre-market", "mentions", "tweets-markets",
             "daily-temperature", "chess"}
# First match wins, so a war question tagged "economy" still counts as world news.
CATEGORY_TAGS = (
    ("world", {"geopolitics", "military-action", "global-elections"}),
    ("business", {"ipos", "acquisitions", "earnings"}),
    ("science", {"science", "climate-science", "pandemics", "space"}),
    ("economics", {"fed-rates", "fed", "inflation", "economic-policy", "macro-indicators"}),
    ("business", {"business"}),
    ("tech", {"ai", "tech", "big-tech"}),
    ("economics", {"economy", "finance"}),
    ("world", {"world"}),
)


def parse_time(s):
    if not s:
        return None
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def categorise(slugs):
    return next((name for name, wanted in CATEGORY_TAGS if wanted & slugs), None)


def parse_market(m):
    """Return (Question, None) or (None, reason). Prices in the payload are never read."""
    title = " ".join((m.get("question") or "").split())
    outcomes = m.get("outcomes") or "[]"
    outcomes = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
    if [str(o).lower() for o in outcomes] != ["yes", "no"]:
        return None, "not a yes/no question"
    slugs = {t.get("slug", "").lower() for t in m.get("tags") or []}
    if slugs & SKIP_TAGS:
        return None, "skipped topic: " + sorted(slugs & SKIP_TAGS)[0]
    category = categorise(slugs)
    closes = parse_time(m.get("endDate"))
    if not category or not closes or not title:
        return None, "missing category, date or title"
    event = (m.get("events") or [{}])[0]
    return Question(
        source="polymarket", source_id=str(m["id"]), event_key=str(event.get("id") or m["id"]), title=title,
        criteria=m.get("description") or "", category=category,
        url="https://polymarket.com/event/" + (event.get("slug") or m.get("slug") or ""),
        opened_at=parse_time(m.get("startDate")), closes_at=closes, activity=float(m.get("volumeNum") or 0)), None


def fetch(now, log):
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    window = {"closed": "false", "end_date_min": iso(now), "end_date_max": iso(now + timedelta(days=WINDOW_DAYS)),
              "order": "volumeNum", "ascending": "false", "include_tag": "true", "limit": 100}

    def one_tag(slug):
        try:
            tag_id = get_json(f"{BASE}/tags/slug/{slug}")["id"]
            fresh = {"start_date_min": iso(now - timedelta(days=FRESH_DAYS))}
            wanted = ({"offset": 0}, {"offset": 100}, {"offset": 0, **fresh}, {"offset": 100, **fresh})
            pages = [get_json(f"{BASE}/markets", {**window, "tag_id": tag_id, **w}) for w in wanted]
            return [m for page in pages for m in page]
        except Exception as e:
            log("polymarket", f"tag {slug}", repr(e))
            return []

    with ThreadPoolExecutor(4) as pool:
        raw = {m["id"]: m for batch in pool.map(one_tag, TAGS) for m in batch}
    kept, dropped = [], []
    for m in raw.values():
        q, why = parse_market(m)
        if q:
            kept.append(q)
        else:
            dropped.append(("polymarket", str(m["id"]), m.get("question") or "", why))
    return kept, dropped
