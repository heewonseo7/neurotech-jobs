"""Tiny HTTP helper with retries. Standard library only."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable

USER_AGENT = "neurotech-jobs-bot/0.1 (+https://github.com/; job list updater)"

# A getter takes a URL and returns parsed JSON, or the raw body when called with
# text=True. Tests swap in a fake one.
Getter = Callable[..., Any]


class FetchError(Exception):
    pass


def get_url(url: str, retries: int = 3, timeout: float = 20.0,
            text: bool = False) -> Any:
    last: Exception | None = None
    for attempt in range(retries):
        accept = "text/html,application/xml" if text else "application/json"
        req = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": accept}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
                return body if text else json.loads(body)
        except urllib.error.HTTPError as e:
            # 404 means the board does not exist, retrying will not help
            if e.code == 404:
                raise FetchError(f"404 Not Found: {url}") from e
            last = e
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"failed after {retries} tries: {url} ({last})")


def url_alive(url: str, timeout: float = 15.0) -> bool | None:
    """True if the page loads, False on 404/410, None if we could not tell."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status < 400
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return False
        return None
    except Exception:
        return None
