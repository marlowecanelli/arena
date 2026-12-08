"""Ask a model for its answer and turn the reply into an allocation.

Every model gets the same single user message: prompt.txt, a divider, then
the packet. No system prompt and no sampling settings, so each provider's
defaults apply, except one: OpenAI-style requests ask for up to
MAX_OUTPUT_TOKENS, because some hosts (Cloudflare) default to a cap too small
for an answer (rule 3). A reply that came back is final, whatever it says.
Only a call that never produced a reply (network error, rate limit, server
error) is tried again, three attempts at most (rule 7).

A player with "stream": true in players.json gets its reply as a stream of
server-sent events. The message and the token cap are the same; only the way
the reply travels changes. Cloudflare cut qwen3.8-27b off with HTTP 408 on all
three practice mornings, Dec 2-4, 2026, and the same message streamed came
back whole in 161 seconds that afternoon. A stream that stops partway is a
network error under rule 7, so partial text never counts as a reply.
"""

from __future__ import annotations

import hashlib
import json
import time

from . import net
from .score import validate

DIVIDER = "\n\n=== PACKET ===\n"
MAX_REASONING_WORDS = 200
ATTEMPTS = 3
RETRY_WAITS = (5, 20)        # quick waits, for practice runs and tests
SPACED_WAITS = (120, 360)    # the morning job's waits (rule 7): free tiers' 503s outlast 20 seconds
MAX_OUTPUT_TOKENS = 16000
REPLY_TIMEOUT = 900          # seconds one call may run. Step 5 Preview streamed a packet-sized
                             # reply in 572 s on NVIDIA on 2026-12-07, too close to the old 600.
                             # GLM-5.3 Flash on NVIDIA's free tier took
                             # 111 s to answer "OK" on 2026-11-29, so 180 s would cut off a full packet.
                             # Models are asked in parallel, so a slow one costs the others nothing.


STREAM_GAP = 180             # seconds a streamed reply may go without sending a byte


def _post(url: str, payload: dict, headers: dict | None = None) -> dict:
    if payload.get("stream"):
        return net.post_stream(url, payload, headers, timeout=STREAM_GAP, deadline=REPLY_TIMEOUT)
    return net.post_json(url, payload, headers, timeout=REPLY_TIMEOUT)

FREE_SUFFIX = ":free"   # OpenRouter's zero-price variants
PROVIDERS = {
    "gemini": {"key": "GEMINI_API_KEY", "style": "gemini",
               "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"},
    "openrouter": {"key": "OPENROUTER_API_KEY", "style": "openai",
                   "url": "https://openrouter.ai/api/v1/chat/completions"},
    "groq": {"key": "GROQ_API_KEY", "style": "openai",
             "url": "https://api.groq.com/openai/v1/chat/completions"},
    # The three below were added November 29, 2026 from the providers' docs as
    # I remember them. None has been called yet: no account exists.
    "cloudflare": {"key": "CLOUDFLARE_API_TOKEN", "style": "openai", "account": "CLOUDFLARE_ACCOUNT_ID",
                   "url": "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"},
    "nvidia": {"key": "NVIDIA_API_KEY", "style": "openai",
               "url": "https://integrate.api.nvidia.com/v1/chat/completions"},
    "cohere": {"key": "COHERE_API_KEY", "style": "openai",
               "url": "https://api.cohere.ai/compatibility/v1/chat/completions"},
}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_message(prompt: str, packet: str) -> str:
    return prompt.rstrip("\n") + DIVIDER + packet


def _send(provider: dict, model: str, key: str, message: str, post, url: str, stream: bool = False) -> dict:
    """One request. Returns the reply text and what the provider says it ran."""
    if provider["style"] == "gemini":
        body = post(url.format(model=model),
                    {"contents": [{"role": "user", "parts": [{"text": message}]}]},
                    headers={"x-goog-api-key": key})
        if "error" in body:
            raise net.NetError(f"provider error: {str(body['error'])[:200]}")
        parts = ((body.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return {"text": text, "version": body.get("modelVersion"), "served_by": "Google",
                "response_id": body.get("responseId"), "usage": body.get("usageMetadata")}
    payload = {"model": model, "messages": [{"role": "user", "content": message}],
               "max_tokens": MAX_OUTPUT_TOKENS}
    if stream:
        payload["stream"] = True
    body = post(url, payload, headers={"Authorization": f"Bearer {key}"})
    if "choices" not in body:
        raise net.NetError(f"provider error: {str(body.get('error', body))[:200]}")
    text = (body["choices"][0].get("message") or {}).get("content") or ""
    return {"text": text, "version": body.get("model"),
            "served_by": body.get("provider") or body.get("system_fingerprint"),
            "response_id": body.get("id"), "usage": body.get("usage")}


def _why(body: str) -> str:
    """The provider's own explanation, shortened, so a 429 for a daily limit
    can be told apart from a 429 for a busy server."""
    try:
        err = json.loads(body).get("error")
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        msg = None
    return f" ({' '.join(str(msg).split())[:160]})" if msg else ""


def call_model(player: dict, message: str, env: dict, post=_post, sleep=time.sleep,
               waits=RETRY_WAITS, may_retry=lambda: True) -> dict:
    """Returns a record with status "answered" or "no_answer". Never raises for
    a provider problem: a player that can't be reached sits the hand out.

    waits are the pauses before the second and third tries. may_retry is
    asked after each pause; when it says no (past the 9:25 last call), the
    model gets no more tries."""
    record = {"provider": player.get("provider"), "requested": player.get("model"),
              "version": None, "served_by": None, "response_id": None, "usage": None,
              "attempts": 0, "failed_tries": [], "status": "no_answer", "error": None, "text": ""}
    provider = PROVIDERS.get(player.get("provider"))
    if not provider:
        record["error"] = f"unknown provider {player.get('provider')!r}"
        return record
    key = env.get(provider["key"])
    if not key:
        record["error"] = f"{provider['key']} is not set"
        return record
    url = provider["url"]
    if "account" in provider:
        account = env.get(provider["account"])
        if not account:
            record["error"] = f"{provider['account']} is not set"
            return record
        url = url.replace("{account}", account)
    if player.get("stream") and provider["style"] != "openai":
        record["error"] = f"streaming is only set up for OpenAI-style providers, not {player.get('provider')}"
        return record
    if player.get("provider") == "openrouter" and not str(player.get("model", "")).endswith(FREE_SUFFIX):
        # The $0 rule. OpenRouter charges for every model id without this suffix.
        record["error"] = f"{player.get('model')} is not a free model; the $0 rule blocks it"
        return record
    for attempt in range(ATTEMPTS):
        record["attempts"] = attempt + 1
        try:
            reply = _send(provider, player["model"], key, message, post, url, bool(player.get("stream")))
        except net.NetError as e:
            record["error"] = str(e) + _why(e.body)
            if provider.get("account") and env.get(provider["account"]):
                record["error"] = record["error"].replace(env[provider["account"]], "***")
            record["failed_tries"].append(record["error"])
            if not net.retryable(e.status) or attempt == ATTEMPTS - 1:
                return record
            sleep(waits[min(attempt, len(waits) - 1)])
            if not may_retry():
                record["error"] += "; no time left for another try"
                return record
            continue
        except (ValueError, KeyError, TypeError, IndexError) as e:  # reply wasn't the documented shape
            record["error"] = f"unreadable reply: {type(e).__name__}: {e}"
            return record
        record.update(status="answered", error=None, text=reply["text"],
                      version=reply["version"], served_by=reply["served_by"],
                      response_id=reply["response_id"], usage=reply["usage"])
        return record
    return record


def _find_answer(text: str):
    """The last JSON object in the text that has an "allocation" key."""
    decoder, found, i = json.JSONDecoder(), None, 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return found
        try:
            obj, end = decoder.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict) and "allocation" in obj:
            found = obj
        i = end


def parse_answer(text: str, hand: list[str]) -> dict:
    """Read a reply into an allocation that arena.score.validate has checked.

    The JSON may sit inside other text or a code fence, and reasoning put
    inside the allocation object is moved out of it. Anything else wrong
    (no JSON, wrong keys, bad sum) makes the answer all cash, as rule 6 says.
    Reasoning past 200 words is cut at 200 and flagged; the allocation stands.
    """
    answer = _find_answer(text or "")
    if answer is None:
        alloc, ok = validate(None, hand)
        return {"allocation": alloc, "valid": False, "problem": "no JSON answer found",
                "reasoning": "", "reasoning_words": 0, "reasoning_truncated": False}
    allocation, reasoning = answer["allocation"], answer.get("reasoning")
    if isinstance(allocation, dict) and isinstance(allocation.get("reasoning"), str):
        # Llama 4 Scout once put its reasoning inside the allocation (Dec 4,
        # 2026). The amounts were all there, so the answer is read, not voided.
        allocation = {k: v for k, v in allocation.items() if k != "reasoning"}
        if not isinstance(reasoning, str):
            reasoning = answer["allocation"]["reasoning"]
    alloc, ok = validate(allocation, hand)
    reasoning = reasoning if isinstance(reasoning, str) else ""
    words = reasoning.split()
    truncated = len(words) > MAX_REASONING_WORDS
    if truncated:
        reasoning = " ".join(words[:MAX_REASONING_WORDS])
    return {"allocation": alloc, "valid": ok,
            "problem": None if ok else "allocation failed validation",
            "reasoning": reasoning, "reasoning_words": len(words), "reasoning_truncated": truncated}

