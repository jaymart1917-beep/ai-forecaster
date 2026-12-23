"""Finished yes/no questions from the last year, used to count how often each kind of question ends in YES.

Only the wording, dates and official result are kept, never a price. No model sees or answers these questions, so this is not a test
on past events. The file stays in the `data` folder. This reader may be repaired when the site changes. The counting rules are in kinds.py.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import config
from .filters import reject_reason
from .http import get_json
from .sources import polymarket

MONTHS_BACK = 12


def parse(m):
    """One finished question as a small dict, or None if it has no clear result or would never have been picked."""
    q, _ = polymarket.parse_market(m)
    if not q or not q.opened_at or not m.get("closedTime"):
        return None
    result = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]     # 1 and 0 once a question is finished
    if result not in ([1, 0], [0, 1]) or reject_reason(q, q.closes_at - timedelta(days=5)):
        return None
    ended = polymarket.parse_time(re.sub(r"\+00$", "+00:00", m["closedTime"]))
    return {"title": q.title, "event": q.event_key, "opened": q.opened_at.isoformat(), "closes": q.closes_at.isoformat(),
            "ended": ended.isoformat(), "yes": int(result[0])}


def download(now):
    """About 120 small requests, a few at a time. Done once a month."""
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    tags = [get_json(f"{polymarket.BASE}/tags/slug/{t}")["id"] for t in polymarket.TAGS]
    jobs = [(t, now - timedelta(days=30 * (k + 1)), now - timedelta(days=30 * k)) for t in tags for k in range(MONTHS_BACK)]

    def page(job):
        tag, start, end = job
        time.sleep(0.3)
        return get_json(f"{polymarket.BASE}/markets", {"closed": "true", "tag_id": tag, "end_date_min": iso(start), "end_date_max": iso(end),
                                                       "order": "volumeNum", "ascending": "false", "include_tag": "true", "limit": 100})
    with ThreadPoolExecutor(3) as pool:
        raw = {m["id"]: m for found in pool.map(page, jobs) for m in found}
    return [r for r in map(parse, raw.values()) if r]


def load(now, log):
    """The saved list, renewed when it is over a month old. If that fails, the old list is used."""
    path = config.PAST_PATH
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    if saved and now - datetime.fromisoformat(saved["fetched_at"]) < timedelta(days=config.PAST_DAYS):
        return saved
    try:
        rows = download(now)
        if len(rows) < 500:
            raise ValueError(f"only {len(rows)} finished questions were found")
        saved = {"fetched_at": now.isoformat(), "rows": rows}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved), encoding="utf-8")
    except Exception as e:
        log("past questions", "finished questions", repr(e)[:300])
    return saved or {"fetched_at": now.isoformat(), "rows": []}
