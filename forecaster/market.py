"""Market prices and official status. Only the locking and outcome steps use this, never the research or model steps."""
import json
from datetime import datetime, timezone

from .http import get_json

POLYMARKET = "https://gamma-api.polymarket.com/markets/"
MANIFOLD = "https://api.manifold.markets/v0/market/"
MAX_SPREAD = 0.10


def fetch(source, source_id):
    return get_json({"polymarket": POLYMARKET, "manifold": MANIFOLD}[source] + source_id)


def not_open_reason(source, m):
    """Why a question can no longer be forecast, or None if it is still open."""
    if source == "manifold":
        return "already resolved" if m.get("isResolved") else None
    if m.get("closed") or m.get("resolutionStatus") == "resolved":
        return "already closed"
    if m.get("umaResolutionStatus") or json.loads(m.get("umaResolutionStatuses") or "[]"):
        return "an outcome has already been proposed"
    return None


def price(source, m):
    """The market's chance of YES and how it was read, or None if there is no usable price."""
    if source == "manifold":
        p, how = m.get("probability"), "Manifold probability (play money)"
    else:
        bid, ask = m.get("bestBid"), m.get("bestAsk")
        if bid is not None and ask is not None and 0 <= float(ask) - float(bid) <= MAX_SPREAD:
            p, how = (float(bid) + float(ask)) / 2, "midpoint of best bid and ask"
        else:
            p, how = json.loads(m.get("outcomePrices") or "[null]")[0], "listed YES price"
    if p is None or not 0 <= float(p) <= 1:
        return None
    return {"probability": round(float(p), 6), "how": how, "source": source}


def outcome(source, m):
    """The official result, or None while there is no final one. Never inferred from a price that merely looks settled."""
    if source == "manifold":
        if not m.get("isResolved"):
            return None
        raw, when = m.get("resolution"), m.get("resolutionTime")
        result = {"YES": "YES", "NO": "NO", "CANCEL": "CANCELED", "MKT": "SPLIT"}.get(raw)
        when = datetime.fromtimestamp(when / 1000, timezone.utc) if when else None
        evidence = {"resolution": raw, "resolutionTime": m.get("resolutionTime")}
        if raw == "MKT":
            evidence["resolutionProbability"] = m.get("resolutionProbability")
    else:
        if not m.get("closed") or "resolved" not in (m.get("umaResolutionStatus"), m.get("resolutionStatus")):
            return None
        raw = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        result = {(1.0, 0.0): "YES", (0.0, 1.0): "NO", (0.5, 0.5): "SPLIT"}.get(tuple(raw))
        when = _time(m.get("closedTime"))
        evidence = {k: m.get(k) for k in ("outcomePrices", "closedTime", "umaResolutionStatus", "resolutionStatus")}
    if result is None:
        raise ValueError(f"unrecognised final result: {raw!r}")
    return {"result": result, "resolved_at": when and when.isoformat(), "evidence": evidence}


def _time(text):
    if not text:
        return None
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
