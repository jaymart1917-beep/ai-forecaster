"""Manifold public API, read-only. Play-money questions written by users, so filtering is strict."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .. import filters
from ..config import FRESH_DAYS, MANIFOLD_DETAIL_LIMIT, MANIFOLD_MIN_BETTORS
from ..http import get_json
from ..models import Question

BASE = "https://api.manifold.markets/v0"
SKIP_GROUPS = ("sports", "football", "nonpredictive", "manifold", "personal", "fun", "gambling", "crypto", "music",
               "movies", "celebrit", "gaming", "chess", "dating", "sex")
CATEGORY_GROUPS = (
    ("science", ("science", "space", "climate", "biology", "physics", "medicine", "health", "pandemic", "math")),
    ("economics", ("econom", "inflation", "federal-reserve", "interest-rates", "recession")),
    ("tech", ("ai", "tech", "openai", "google", "llm", "programming", "robot", "self-driving")),
    ("business", ("business", "finance", "stocks", "companies", "tesla", "apple", "startups", "ipo")),
    ("world", ("world", "geopolit", "war", "ukraine", "russia", "china", "israel", "iran", "europe", "politics",
               "international", "elections")),
)


def _match(group, key):
    """Short keys must be a whole word in the slug, so 'ai' does not match 'taiwan'."""
    return key in group.split("-") if len(key) <= 4 else key in group


def categorise(groups):
    return next((name for name, keys in CATEGORY_GROUPS if any(_match(g, k) for g in groups for k in keys)), None)


def _ms(value):
    return datetime.fromtimestamp(value / 1000, timezone.utc)


def parse_market(m):
    groups = [g.lower() for g in m.get("groupSlugs") or []]
    skip = next((k for k in SKIP_GROUPS for g in groups if _match(g, k)), None)
    if skip:
        return None, f"skipped topic: {skip}"
    category = categorise(groups)
    if not category:
        return None, "no matching category"
    return Question(
        source="manifold", source_id=m["id"], event_key=m["id"], title=" ".join(m["question"].split()),
        criteria=m.get("textDescription") or "", category=category, url=m["url"],
        opened_at=_ms(m["createdTime"]), closes_at=_ms(m["closeTime"]),
        activity=float(m.get("uniqueBettorCount") or 0)), None


def fetch(now, log):
    def page(offset):
        try:
            return get_json(f"{BASE}/search-markets", dict(term="", filter="closing-month", contractType="BINARY",
                                                           sort="liquidity", limit=500, offset=offset))
        except Exception as e:
            log("manifold", f"search offset {offset}", repr(e))
            return []

    with ThreadPoolExecutor(3) as pool:
        raw = {m["id"]: m for batch in pool.map(page, (0, 500, 1000)) for m in batch}

    # The list has no rules text, so screen on the title first and fetch details only for survivors.
    dropped, survivors = [], []
    for m in raw.values():
        drop = lambda why: dropped.append(("manifold", m["id"], m["question"], why))
        if not m.get("closeTime"):
            drop("missing closing date")
            continue
        stub = Question("manifold", m["id"], m["id"], m["question"], "x" * 1000, "world", "", None,
                        _ms(m["closeTime"]), 0)
        why = filters.reject_reason(stub, now)
        if why:
            drop(why)
        elif (m.get("uniqueBettorCount") or 0) < MANIFOLD_MIN_BETTORS:
            drop("too few participants")
        else:
            survivors.append(m)
    fresh_after = (now - timedelta(days=FRESH_DAYS)).timestamp() * 1000
    survivors.sort(key=lambda m: (m["createdTime"] < fresh_after, -m["uniqueBettorCount"]))
    dropped += [("manifold", m["id"], m["question"], "beyond detail limit") for m in survivors[MANIFOLD_DETAIL_LIMIT:]]

    def detail(m):
        try:
            return get_json(f"{BASE}/market/{m['id']}")
        except Exception as e:
            log("manifold", f"market {m['id']}", repr(e))
            return None

    kept = []
    with ThreadPoolExecutor(4) as pool:
        for full in pool.map(detail, survivors[:MANIFOLD_DETAIL_LIMIT]):
            if full is None:
                continue
            q, why = parse_market(full)
            if q:
                kept.append(q)
            else:
                dropped.append(("manifold", full["id"], full["question"], why))
    return kept, dropped
