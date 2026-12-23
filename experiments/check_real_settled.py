"""Does v4's "already happened" check catch real events? Uses Polymarket questions that closed early with YES.

Only the check is tested. No probability is made and nothing is scored, so this is not backtesting.
The questions are picked by a fixed rule: the most recently closed that pass the usual filters, one per event.
Run: .\\.venv\\Scripts\\python.exe experiments\\check_real_settled.py [how many] [--list]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forecaster import db, evidence  # noqa: E402
from forecaster.filters import reject_reason  # noqa: E402
from forecaster.http import get_json  # noqa: E402
from forecaster.sources.polymarket import BASE, parse_market  # noqa: E402


def settled_early(now, n):
    found, events = [], set()
    for offset in range(0, 1000, 100):
        page = get_json(f"{BASE}/markets", dict(closed="true", limit=100, offset=offset, order="closedTime", ascending="false", include_tag="true",
                                                end_date_min=f"{now:%Y-%m-%dT%H:%M:%SZ}", volume_num_min=20000))
        for m in page:
            q, _ = parse_market(m)
            if not q or float(json.loads(m.get("outcomePrices") or "[0]")[0]) != 1 or q.event_key in events or reject_reason(q, now):
                continue
            events.add(q.event_key)
            found.append((q, m.get("closedTime", "")[:16]))
            if len(found) == n:
                return found
        if len(page) < 100:
            break
    return found


def main():
    n = next((int(a) for a in sys.argv[1:] if a.isdigit()), 6)
    now = db.utcnow()
    chosen = settled_early(now, n)
    for q, closed in chosen:
        print(f"{closed} | opened {q.opened_at:%d %b} | {q.title}", flush=True)
    if "--list" in sys.argv:
        return
    library, caught = evidence.Library(now, lambda *r: print("  LOG", *r, flush=True)), 0
    for q, closed in chosen:
        e = evidence.gather(q, library, now, library.log)
        caught += bool(e.settled)
        print(f"\n{'CAUGHT' if e.settled else 'WARNED' if e.warning else 'MISSED'} | {q.title}\n  {e.label}: {', '.join(e.sources)}", flush=True)
        for a in e.articles:
            print(f"    {a.published_at:%d %b} {a.source}: {a.title[:100]}")
        print("  " + "; ".join(f"{'referee ' if v.get('step') else ''}{v['verdict']}"
                               + (f" ({v['not_trusted_because']})" if v["not_trusted_because"] else "") for v in e.votes))
        print("  " + (e.settled or e.warning or e.note or "")[:400], flush=True)
    print(f"\n{caught} of {len(chosen)} caught")


if __name__ == "__main__":
    main()
