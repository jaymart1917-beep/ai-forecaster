"""v5 evidence: everything v4 has, plus news searched for the question itself and a starting point from similar past questions.

NOT IN USE: v5 is an unfinished experiment (PLAN.md, Phase 3c). Once v5 locks a forecast, any edit here needs a new version.
"""
import copy
import math
from dataclasses import replace

from . import evidence, kinds, past, topics
from .history import BaseRate

HELD_BACK = BaseRate("Past figures: not available for this question.")


class Library:
    """The shared library, with extra articles for one question. The shared one is left as it was, so v4 sees no difference."""

    def __init__(self, shared):
        self.shared, self.log, self.past = shared, shared.log, None

    def candidates(self, q):
        mine = copy.copy(self.shared)
        extra = mine._screen(topics.search(q, self.log))
        known = {a.url for a in mine.pool}
        mine.pool = mine.pool + [a for a in extra if a.url not in known]
        return mine.candidates(q)

    def starting_point(self, q, now):
        if self.past is None:
            self.past = past.load(now, self.log)
        return kinds.starting_point(q, now, self.past)


def gather(q, library, now, log, ask):
    """Official past values come first. Only when there are none do similar questions give the starting point."""
    found = evidence.gather(q, library, now, log, ask)
    if found.base.rate is None and not found.base.decided:
        found = replace(found, base=library.starting_point(q, now) or found.base)
    return found


def shown(found):
    """What the model sees. A rough starting point from similar questions is held back: the model copied it in nearly every run
    instead of thinking for itself. Official past values are about the very thing asked, so those are shown."""
    return replace(found, base=HELD_BACK) if found.base.source == kinds.SOURCE else found


def why_settle(found):
    """Why the model's number is moved towards the starting point, or None if it stands as it is."""
    if found.base.rate is None:
        return None
    if found.base.source == kinds.SOURCE:
        return "The model did not see the starting point"
    return "The evidence was weak" if found.label.startswith("Weak") else None


def settle(median, start, pull):
    """Move a number towards the starting point, on the log-odds scale so 2% and 20% are treated as far apart."""
    odds = lambda p: math.log(min(max(p, 0.01), 0.99) / (1 - min(max(p, 0.01), 0.99)))
    return round(1 / (1 + math.exp(-((1 - pull) * odds(median) + pull * odds(start)))), 4)
