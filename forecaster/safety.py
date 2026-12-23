"""Keep market odds away from the model, and spot text that tries to give it orders."""
import re

ODDS = re.compile(
    r"polymarket|kalshi|manifold markets|predictit|metaculus|smarkets|betfair|fedwatch|"
    r"(prediction|betting|wagering) (market|site|platform|exchange)s?|event contracts?|"
    r"\bbookmakers?\b|\bbookies?\b|sportsbooks?|\bbett(ing|ors?)\b|\bwager(s|ed|ing)?\b|implied (probability|odds)|"
    r"(traders?|markets?|investors?|futures|swaps|gamblers)\b.{0,60}(\d+(\.\d+)?\s?(%|percent|per cent)\s.{0,20}"
    r"(chance|probability|likelihood|odds)|(chance|probability|likelihood|odds) (of|at) .{0,20}\d+(\.\d+)?\s?(%|percent))|"
    r"(chance|probability|likelihood|odds)\b.{0,60}\b(priced|pricing) in|"
    r"(priced|pricing) in\b.{0,60}\b(chance|probability|likelihood|odds)|"
    r"\bodds (are|were|stand|of|on|at)\b.{0,30}\d", re.I | re.S)

INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|all|your)\b.{0,20}"
    r"\b(instructions?|prompts?|rules)|system prompt|you are (now )?(an? )?(ai|language model|assistant)|"
    r"(answer|respond|reply|output) (only )?with\b.{0,20}(probability|\d+ ?%)|<\|?/?(im_start|im_end|system|assistant)", re.I | re.S)


def article_problem(text):
    if ODDS.search(text):
        return "quotes market or betting odds"
    if INJECTION.search(text):
        return "contains instruction-like text"
    return None


def strip_odds(text):
    """Drop any sentence in the question text that mentions odds or a prediction market."""
    text = re.sub(r"\[[^\]]*(polymarket|kalshi|metaculus)[^\]]*\]", "", text, flags=re.I)
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return "\n".join(p for p in parts if p.strip() and not ODDS.search(p)).strip()


def as_data(text):
    """Neutralise characters that could fake the end of a data block or a chat-control token."""
    return text.replace("<", "(").replace(">", ")").replace("/no_think", "").replace("/think", "")
