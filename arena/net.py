"""Small HTTP helpers on the standard library, so the pipeline has no installs."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

USER_AGENT = "arena-paper-trading/0.1"


class NetError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def retryable(status: int | None) -> bool:
    """No reply at all: a network error, a timeout (408), a rate limit (429) or a server error."""
    return status is None or status in (408, 429) or status >= 500


def _shown(url: str) -> str:
    """The URL as error text shows it: no query string and no account ID, because
    error text ends up in the public hand record."""
    return re.sub(r"/accounts/[^/]+/", "/accounts/***/", url.split("?")[0])


@contextmanager
def _as_net_error(url):
    """Turn urllib's errors into NetError, with the URL as _shown writes it."""
    try:
        yield
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        raise NetError(f"HTTP {e.code} from {_shown(url)}", e.code, body) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NetError(f"{type(e).__name__} reaching {_shown(url)}: {e}") from None


def _request(url, data=None, headers=None, timeout=45) -> bytes:
    merged = {"User-Agent": USER_AGENT, **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=merged)
    with _as_net_error(url):
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()


def get(url: str, headers: dict | None = None, timeout: int = 45, tries: int = 3) -> bytes:
    """GET with retries on network errors, 429 and 5xx. Reading data is safe to repeat."""
    for attempt in range(tries):
        try:
            return _request(url, headers=headers, timeout=timeout)
        except NetError as e:
            if not retryable(e.status) or attempt == tries - 1:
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


def read_events(lines, url: str = "", deadline: float | None = None, clock=time.monotonic) -> dict:
    """Read an OpenAI-style server-sent event stream into the shape a plain
    reply has: {"id", "model", "choices": [{"message": {"content"}}], "usage"}.

    A stream counts only if it ends the way the format says it does, with a
    finish_reason or a [DONE] line. One that stops partway, or runs past the
    deadline, raises NetError with no status, so it is treated as no reply."""
    start = clock()
    out, text, finish, done, pieces = {}, [], None, False, 0
    for raw in lines:
        if deadline is not None and clock() - start > deadline:
            raise NetError(f"stream from {_shown(url)} ran past {deadline:.0f} s")
        line = (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw).strip()
        if not line.startswith("data:"):
            continue   # blank lines, keep-alive comments, event names
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            break
        chunk = json.loads(data)
        pieces += 1
        if chunk.get("error"):
            raise NetError(f"provider error: {str(chunk['error'])[:200]}")
        for k in ("id", "model", "provider", "system_fingerprint", "usage"):
            if chunk.get(k):
                out[k] = chunk[k]
        for choice in chunk.get("choices") or []:
            text.append((choice.get("delta") or {}).get("content") or "")
            finish = choice.get("finish_reason") or finish
    if not (done or finish):
        # How far it got, so a pattern in the cut-offs shows up in the hand records.
        raise NetError(f"stream from {_shown(url)} stopped before the reply ended, after "
                       f"{pieces:,} pieces and {clock() - start:.0f} s")
    out["choices"] = [{"message": {"content": "".join(text)}, "finish_reason": finish}]
    return out


def post_stream(url: str, payload: dict, headers: dict | None = None,
                timeout: int = 180, deadline: float | None = None) -> dict:
    """One streamed POST, no retries. timeout is the longest wait for the next
    bytes; deadline caps the whole reply."""
    body = json.dumps(payload).encode()
    merged = {"User-Agent": USER_AGENT, "Content-Type": "application/json",
              "Accept": "text/event-stream", **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=merged)
    with _as_net_error(url):
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return read_events(resp, url, deadline)
