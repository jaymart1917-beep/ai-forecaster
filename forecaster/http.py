import time

import requests

from .config import USER_AGENT

RETRY_STATUS = {429, 500, 502, 503, 504}


def get_text(url, timeout=20):
    r = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.content


def post_json(url, data, timeout=30):
    r = requests.post(url, json=data, timeout=timeout, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.json()


def get_json(url, params=None, tries=3, timeout=25):
    """GET JSON with short backoff. Raises on final failure so the caller can log it."""
    for attempt in range(tries):
        last = attempt == tries - 1
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        except (requests.ConnectionError, requests.Timeout):
            if last:
                raise
        else:
            if r.status_code not in RETRY_STATUS or last:
                r.raise_for_status()
                return r.json()
        time.sleep(2 ** (attempt + 1))
