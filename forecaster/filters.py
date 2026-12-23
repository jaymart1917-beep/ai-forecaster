"""Rules that reject a question. Each returns a plain reason, which is logged, never hidden."""
import re
from datetime import datetime, timedelta, timezone

from .config import MIN_CRITERIA_CHARS, MIN_HOURS_LEFT, WINDOW_DAYS

SPORTS = re.compile(
    r"\b(nfl|nba|nhl|mlb|ufc|fifa|uefa|ncaa|f1|formula 1|grand prix|premier league|la liga|serie a|"
    r"bundesliga|champions league|super bowl|world cup|world series|playoffs?|olympics?|esports?|"
    r"touchdowns?|quarterback|ballon d'or|wimbledon|chess|counter-strike|dota|league of legends)\b", re.I)

PERSONAL = re.compile(r"\b(i|i'm|i'll|i've|me|my|mine|we|our|manifold|manifolders?|metaculus|mana)\b", re.I)

GAMES = re.compile(r"coin ?flip|lottery|\bdice\b|random number|\bbounty\b|free (mana|money)|"
                   r"\bpoll\b|this (market|question)|stock\)?$", re.I)

VAGUE_TITLE = re.compile(
    r"\b(significant(ly)?|substantial(ly)?|major|meaningful(ly)?|widely|essentially|seemingly|basically|"
    r"much|successful(ly)?|better|worse|good|bad|popular|be considered|borne out|bubble|legitimate|win the .* war)\b", re.I)

SUBJECTIVE_CRITERIA = re.compile(
    r"(my|creator'?s?|own|best|sole) (discretion|judge?ment|opinion|subjective)|"
    r"\bI(?:'ll| will| shall)? (decide|judge|use my|determine)|subjective|vibes|"
    r"resolves? (to )?(n/?a|prob|a percentage|based on (a )?poll)", re.I)

CRUDE = re.compile(r"\b(sex|sexual|sexually|affair|nude|naked|porn\w*|slept with|pregnant|dating)\b", re.I)
PERSONAL_HARM = re.compile(r"\b(die|dies|died|dead|death of|killed|assassinat\w*|suicide|prison|jail|arrest\w*)\b", re.I)

_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
ONE_DAY = re.compile(rf"\bon (?:the )?(?:{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?\b|(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?{_MONTH})", re.I)
PRICE_NOISE = re.compile(r"up or down|\bFDV\b|airdrop|all[- ]time high|"
                         r"\b(hit|reach|close|above|below|between|dip to|over|under)\b.{0,25}\$\s?\d", re.I)

MONTHS = "January February March April May June July August September October November December".split()
RULE_DATE = re.compile(rf"\b({'|'.join(MONTHS)})(?: (\d{{1,2}}),?)?,? (20\d\d)\b")
DELAY = re.compile(r"delay (the )?resolution|(resolve|resolution) (may|could|might) be delayed", re.I)

YEAR = re.compile(r"\b(20[2-9]\d)\b")
BEFORE_YEAR = re.compile(r"\b(?:before|by|until)\s+(?:the (?:start|beginning) of\s+)?(20[2-9]\d)\b", re.I)


def reject_reason(q, now):
    """Return why a question is unusable, or None if it passes."""
    if q.closes_at < now + timedelta(hours=MIN_HOURS_LEFT):
        return "closes too soon"
    if q.closes_at > now + timedelta(days=WINDOW_DAYS):
        return "closes after 14 days"
    t = q.title
    if SPORTS.search(t):
        return "sports"
    if GAMES.search(t):
        return "game or poll"
    if re.search(r"(?i)\bsanta\b(?! (?:ana|barbara|catarina|clara|cruz|fe|maria|marta|monica|rosa))", t):
        return "joke question"
    if PERSONAL.search(t):
        return "personal or about the platform"
    if CRUDE.search(t):
        return "crude or about someone's private life"
    if PERSONAL_HARM.search(t):
        return "about a person's death or arrest"
    if PRICE_NOISE.search(t):
        return "price-level bet"
    if VAGUE_TITLE.search(t):
        return "vague wording"
    if len(q.criteria.strip()) < MIN_CRITERIA_CHARS:
        return "resolution rules too thin"
    if SUBJECTIVE_CRITERIA.search(q.criteria):
        return "resolved by opinion"
    if _deadline_already_passed(t, now):
        return "asks about a past period"
    if day_has_begun(q, now):
        return DAY_BEGUN
    if _deadline_past_window(t, q.closes_at):
        return "outcome is beyond the closing date"
    if _may_resolve_late(q):
        return "official result may come much later"
    return None


DAY_BEGUN = "about a single day that has already begun somewhere"


def day_has_begun(q, now):
    """'Will X happen on December 23?' may already be answered once it is 23 December anywhere (first at UTC+14)."""
    for m1, d1, d2, m2 in ONE_DAY.findall(q.title):
        month = ("jan feb mar apr may jun jul aug sep oct nov dec".split().index((m1 or m2).lower()) + 1)
        days = []
        for year in (q.closes_at.year - 1, q.closes_at.year, q.closes_at.year + 1):
            try:
                days.append(datetime(year, month, int(d1 or d2), tzinfo=timezone.utc))
            except ValueError:      # such as 30 February
                continue
        # Titles often leave out the year, so take the one nearest to the closing time.
        if days and min(days, key=lambda d: abs(d - q.closes_at)) - timedelta(hours=14) <= now:
            return True
    return False


def _may_resolve_late(q):
    """Closing soon is not resolving soon: look in the rules for a later date or a stated delay."""
    if DELAY.search(q.criteria):
        return True
    limit = q.closes_at + timedelta(days=7)
    for month, day, year in RULE_DATE.findall(q.criteria):
        try:
            if datetime(int(year), MONTHS.index(month) + 1, int(day or 1), tzinfo=timezone.utc) > limit:
                return True
        except ValueError:
            continue
    return False


def _deadline_already_passed(title, now):
    """Catch leftovers such as 'by the end of 2025' that were never closed."""
    years = [int(y) for y in YEAR.findall(title)]
    return bool(years) and max(years) < now.year


def _deadline_past_window(title, closes_at):
    """Catch 'X by 2030' questions that merely stop trading soon."""
    before = {int(y) for y in BEFORE_YEAR.findall(title)}
    # 'before 2027' is settled on 1 Jan 2027, so allow one year past the closing year.
    if any(y > closes_at.year + 1 for y in before):
        return True
    return any(int(y) > closes_at.year for y in YEAR.findall(title) if int(y) not in before)
