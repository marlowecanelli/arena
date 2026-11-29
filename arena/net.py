"""Small HTTP helpers on the standard library, so the pipeline has no installs."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

USER_AGENT = "arena-paper-trading/0.1"


class NetError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def _request(url, data=None, headers=None, timeout=45) -> bytes:
    merged = {"User-Agent": USER_AGENT, **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=merged)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        raise NetError(f"HTTP {e.code} from {url.split('?')[0]}", e.code, body) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NetError(f"{type(e).__name__} reaching {url.split('?')[0]}: {e}") from None


def get(url: str, headers: dict | None = None, timeout: int = 45, tries: int = 3) -> bytes:
    """GET with retries on network errors, 429 and 5xx. Reading data is safe to repeat."""
    for attempt in range(tries):
        try:
            return _request(url, headers=headers, timeout=timeout)
        except NetError as e:
            retryable = e.status is None or e.status == 429 or e.status >= 500
            if not retryable or attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def get_json(url: str, headers: dict | None = None, **kw):
    return json.loads(get(url, headers=headers, **kw))


def get_text(url: str, headers: dict | None = None, **kw) -> str:
    return get(url, headers=headers, **kw).decode("utf-8", "replace")


def post_json(url: str, payload: dict, headers: dict | None = None, timeout: int = 180) -> dict:
    """One POST, no retries. The caller decides whether a retry is allowed."""
    body = json.dumps(payload).encode()
    merged = {"Content-Type": "application/json", **(headers or {})}
    return json.loads(_request(url, data=body, headers=merged, timeout=timeout))
