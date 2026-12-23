"""Settings in one place. Everything here is a rule that was fixed before results existed."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "forecaster.db"
# Safe to publish, both hold hashes and times only. The anchor file is the one to push to GitHub after each run.
PROOF_PATH = ROOT / "proof" / "hashes.csv"
ANCHOR_PATH = ROOT / "proof" / "anchors.jsonl"

USER_AGENT = "ai-forecaster-research/0.1"
WINDOW_DAYS = 14          # only questions that close within this many days
MIN_HOURS_LEFT = 24       # leave time to research before the answer is known

CATEGORIES = ("economics", "business", "tech", "science", "world")

# Selection caps, so one story or one date cannot dominate a batch.
MAX_PER_ENTITY = 2        # e.g. at most 2 questions naming Iran
MAX_SAME_DATE_SHARE = 0.5 # at most half of a batch closing within a day of each other (relaxed only if short)
FRESH_DAYS = 45           # recently opened questions go first; year-old ones are mostly already settled

MIN_CRITERIA_CHARS = 120  # shorter resolution text is treated as vague
MANIFOLD_MIN_BETTORS = 15
MANIFOLD_DETAIL_LIMIT = 80

# Kalshi is deliberately absent. Its Developer Agreement (v1.1, section 3) limits API use to
# members' own trading and bans storing the data for anything else.
SOURCES = ("polymarket", "manifold")

# --- News ---
FEEDS = {
    "BBC World": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "BBC Business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "BBC Technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "BBC Science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "Guardian World": "https://www.theguardian.com/world/rss",
    "Guardian Business": "https://www.theguardian.com/business/rss",
    "Guardian Technology": "https://www.theguardian.com/technology/rss",
    "Guardian Environment": "https://www.theguardian.com/environment/rss",
    "NPR News": "https://feeds.npr.org/1001/rss.xml",
    "NPR Economy": "https://feeds.npr.org/1017/rss.xml",
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "Deutsche Welle": "https://rss.dw.com/rdf/rss-en-all",
    "CNBC Economy": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
    "CNBC Technology": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910",
    "CNBC Top News": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
    "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "TechCrunch": "https://techcrunch.com/feed/",
    "Electrek": "https://electrek.co/feed/",
    "Carbon Brief": "https://www.carbonbrief.org/feed/",
    "ScienceDaily": "https://www.sciencedaily.com/rss/top.xml",
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "BEA": "https://apps.bea.gov/rss/rss.xml",
    "NASA": "https://www.nasa.gov/news-release/feed/",
    "OpenAI": "https://openai.com/news/rss.xml",
}
OFFICIAL = {"Federal Reserve", "BEA", "NASA", "OpenAI"}  # older notices kept, as they show how often things happen
NEWS_DAYS = 30
OFFICIAL_DAYS = 240
MAX_ARTICLES = 8
SUMMARY_CHARS = 450
OFFICIAL_SUMMARY_CHARS = 900
# US government releases are public domain, so the full page is read, not just the feed summary.
FULL_TEXT = {"Federal Reserve", "BEA", "NASA"}
FULL_TEXT_CHARS = 1800
GDELT_PAUSE = 6           # seconds; GDELT asks for at most one request every 5

# --- Model ---
LLM_URL = "http://localhost:1234/v1"
LLM_MODEL = "qwen/qwen3-8b"
# Prompts and per-version settings live in versions.py.

# --- v4: official past values and checked evidence ---
OFFICIAL_CACHE = ROOT / "data" / "official"
# Extra feeds used by v4 only, so the evidence that v1 and v3 see stays the same.
MORE_FEEDS = {
    "NYT World": "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
    "NYT Business": "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml",
    "NYT Technology": "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml",
    "NYT Science": "https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",
    "CBS World": "https://www.cbsnews.com/latest/rss/world",
    "CBS MoneyWatch": "https://www.cbsnews.com/latest/rss/moneywatch",
    "ABC News": "https://abcnews.go.com/abcnews/internationalheadlines",
    "Sky News": "https://feeds.skynews.com/feeds/rss/world.xml",
    "France 24": "https://www.france24.com/en/rss",
    "Euronews": "https://www.euronews.com/rss?level=theme&name=news",
    "Politico": "https://rss.politico.com/politics-news.xml",
    "The Hill": "https://thehill.com/feed/",
    "PBS NewsHour": "https://www.pbs.org/newshour/feeds/rss/headlines",
    "CBC Business": "https://www.cbc.ca/webfeed/rss/rss-business",
    "Japan Times": "https://www.japantimes.co.jp/feed/",
    "Yonhap": "https://en.yna.co.kr/RSS/news.xml",
    "Mexico News Daily": "https://mexiconewsdaily.com/feed/",
    "Kyiv Independent": "https://kyivindependent.com/news-archive/rss/",
    "UN News": "https://news.un.org/feed/subscribe/en/news/all/rss.xml",
    "WHO": "https://www.who.int/rss-feeds/news-english.xml",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Google AI blog": "https://blog.google/technology/ai/rss/",
    "9to5Google": "https://9to5google.com/feed/",
    "Wired": "https://www.wired.com/feed/rss",
    "Engadget": "https://www.engadget.com/rss.xml",
    "SpaceNews": "https://spacenews.com/feed/",
    "Space.com": "https://www.space.com/feeds/all",
    "Quanta": "https://www.quantamagazine.org/feed/",
}
# --- v5: how similar past questions ended, see past.py ---
PAST_PATH = ROOT / "data" / "past_questions.json"
PAST_DAYS = 30              # download the list again after this many days
MIN_SOURCES = 3             # fewer different publishers than this is labelled "Weak evidence"
MAX_CANDIDATES = 12         # articles shown to the relevance check
CURRENT_EVENTS_DAYS = 14
WIKI_CHARS = 900

# --- Daily run ---
DAILY_HOUR = 9              # local time from which the day's run is due. If the PC is off, it runs once the PC is back on
DAILY_FORECASTS = 5
DAILY_ROUNDS = 3            # how often to look for replacements when a question turns out to be settled
DAILY_TRIES = 3             # give up for the day after this many unexpected errors
LLM_CONTEXT = 8192
LLM_SLOW = 10       # tokens a second. A healthy card writes about 30, one whose memory is stuck at rest about 3
DAILY_LOG = ROOT / "data" / "daily.log"
GAME_FOLDERS = ("\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\roblox\\versions\\", "\\fivem\\", "\\xboxgames\\",
                "\\ea games\\", "\\gog galaxy\\games\\", "\\ubisoft game launcher\\games\\", "\\.minecraft\\", "\\minecraft")
EXTRA_GAMES = ()            # add file names in small letters, such as "mygame.exe", for games that are not noticed
NOT_GAMES = {"epicgameslauncher.exe", "steam.exe", "steamwebhelper.exe", "riotclientservices.exe", "riotclientux.exe", "riot client.exe"}
NOT_GAME_FOLDERS = ("\\wallpaper_engine\\", "\\epic games\\launcher\\", "\\riot games\\riot client\\", "\\steamvr\\")
