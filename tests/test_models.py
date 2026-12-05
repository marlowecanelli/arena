import json
import unittest

from arena import CASH, STAKE, models, net

HAND = ["AAA", "BBB", "CCC", "DDD", "EEE"]
GOOD = {"allocation": {"AAA": 5000, "BBB": 2500, CASH: 2500}, "reasoning": "AAA looks cheap."}


class ParseTests(unittest.TestCase):
    def test_plain_json(self):
        got = models.parse_answer(json.dumps(GOOD), HAND)
        self.assertTrue(got["valid"])
        self.assertEqual(got["allocation"]["AAA"], 5000.0)
        self.assertEqual(got["allocation"]["CCC"], 0.0)
        self.assertEqual(got["reasoning"], "AAA looks cheap.")
        self.assertFalse(got["reasoning_truncated"])

    def test_json_inside_a_code_fence_with_chatter(self):
        text = "Here is my answer:\n```json\n" + json.dumps(GOOD, indent=2) + "\n```\nGood luck!"
        self.assertTrue(models.parse_answer(text, HAND)["valid"])

    def test_last_answer_wins_over_a_draft(self):
        draft = {"allocation": {"AAA": 10000}, "reasoning": "first thought"}
        text = f"<think>maybe {json.dumps(draft)} or {{not json}}</think>\n{json.dumps(GOOD)}"
        self.assertEqual(models.parse_answer(text, HAND)["allocation"]["BBB"], 2500.0)

    def test_wrong_answers_are_all_cash(self):
        bad = [
            "",                                                       # nothing
            "I would put it all in AAA.",                             # no JSON
            json.dumps({"AAA": 10000}),                               # no "allocation" key
            json.dumps({"allocation": {"AAA": 9000}}),                # doesn't add up
            json.dumps({"allocation": {"AAA": "$10,000"}}),           # text amounts
            json.dumps({"allocation": {"ZZZ": 10000}}),               # stock not in the hand
            json.dumps({"allocation": {"aaa": 10000}}),               # wrong case
            json.dumps({"allocation": [10000]}),                      # wrong type
        ]
        for text in bad:
            got = models.parse_answer(text, HAND)
            self.assertFalse(got["valid"], text)
            self.assertEqual(got["allocation"][CASH], STAKE)
            self.assertTrue(got["problem"])

    def test_reasoning_inside_the_allocation_is_moved_out(self):
        # What Llama 4 Scout sent on the afternoon of Dec 4, 2026.
        nested = {"allocation": {"AAA": 5000, "BBB": 2500, CASH: 2500, "reasoning": "AAA looks cheap."}}
        got = models.parse_answer(json.dumps(nested), HAND)
        self.assertTrue(got["valid"])
        self.assertEqual((got["allocation"]["AAA"], got["reasoning"]), (5000.0, "AAA looks cheap."))
        # A reasoning field at the top still wins, and only "reasoning" is moved:
        both = {**nested, "reasoning": "top"}
        self.assertEqual(models.parse_answer(json.dumps(both), HAND)["reasoning"], "top")
        other = {"allocation": {"AAA": 10000, "note": "hi"}}
        self.assertFalse(models.parse_answer(json.dumps(other), HAND)["valid"])
        short = {"allocation": {"AAA": 9000, "reasoning": "x"}}   # still has to add up
        self.assertFalse(models.parse_answer(json.dumps(short), HAND)["valid"])

    def test_long_reasoning_is_cut_but_the_allocation_stands(self):
        answer = {**GOOD, "reasoning": " ".join(f"w{i}" for i in range(250))}
        got = models.parse_answer(json.dumps(answer), HAND)
        self.assertTrue(got["valid"] and got["reasoning_truncated"])
        self.assertEqual(got["reasoning_words"], 250)
        self.assertEqual(len(got["reasoning"].split()), 200)


class CallTests(unittest.TestCase):
    GEMINI = {"id": "g", "kind": "model", "provider": "gemini", "model": "gemini-x"}
    ROUTER = {"id": "o", "kind": "model", "provider": "openrouter", "model": "lab/model:free"}
    ENV = {"GEMINI_API_KEY": "gk", "OPENROUTER_API_KEY": "ok"}

    def test_message_is_prompt_then_packet(self):
        self.assertEqual(models.build_message("PROMPT\n", "PACKET\n"),
                         "PROMPT\n\n=== PACKET ===\nPACKET\n")

    def test_gemini_request_and_version(self):
        seen = {}

        def post(url, payload, headers=None):
            seen.update(url=url, payload=payload, headers=headers)
            return {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True},
                                                          {"text": "ANSWER"}]}}],
                    "modelVersion": "gemini-x-001", "responseId": "r1",
                    "usageMetadata": {"totalTokenCount": 9}}
        got = models.call_model(self.GEMINI, "MSG", self.ENV, post=post)
        self.assertTrue(seen["url"].endswith("/v1beta/models/gemini-x:generateContent"))
        self.assertNotIn("gk", seen["url"])
        self.assertEqual(seen["headers"], {"x-goog-api-key": "gk"})
        # One user message and nothing else: no system prompt, no sampling settings.
        self.assertEqual(seen["payload"], {"contents": [{"role": "user", "parts": [{"text": "MSG"}]}]})
        self.assertEqual((got["status"], got["text"], got["version"], got["response_id"]),
                         ("answered", "ANSWER", "gemini-x-001", "r1"))

    def test_openai_style_request_and_version(self):
        seen = {}

        def post(url, payload, headers=None):
            seen.update(url=url, payload=payload, headers=headers)
            return {"id": "gen-1", "model": "lab/model-20261101", "provider": "SomeHost",
                    "choices": [{"message": {"content": "ANSWER"}}], "usage": {"total_tokens": 9}}
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=post)
        self.assertEqual(seen["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(seen["headers"], {"Authorization": "Bearer ok"})
        self.assertEqual(seen["payload"], {"model": "lab/model:free",
                                           "messages": [{"role": "user", "content": "MSG"}],
                                           "max_tokens": models.MAX_OUTPUT_TOKENS})
        self.assertEqual((got["requested"], got["version"], got["served_by"]),
                         ("lab/model:free", "lab/model-20261101", "SomeHost"))

    def test_cloudflare_url_takes_the_account_id(self):
        seen = {}

        def post(url, payload, headers=None):
            seen["url"] = url
            return {"choices": [{"message": {"content": "ANSWER"}}], "model": "m"}
        flare = {"id": "c", "kind": "model", "provider": "cloudflare", "model": "@cf/lab/m"}
        got = models.call_model(flare, "MSG", {"CLOUDFLARE_API_TOKEN": "t"}, post=post)
        self.assertEqual((got["status"], got["error"]), ("no_answer", "CLOUDFLARE_ACCOUNT_ID is not set"))
        got = models.call_model(flare, "MSG", {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc"},
                                post=post)
        self.assertEqual(got["status"], "answered")
        self.assertEqual(seen["url"], "https://api.cloudflare.com/client/v4/accounts/abc/ai/v1/chat/completions")

    def test_a_streaming_player_asks_for_a_stream_and_nothing_else_changes(self):
        seen = {}

        def post(url, payload, headers=None):
            seen["payload"] = payload
            return {"choices": [{"message": {"content": "ANSWER"}}], "model": "m"}
        got = models.call_model(dict(self.ROUTER, stream=True), "MSG", self.ENV, post=post)
        self.assertEqual(seen["payload"], {"model": "lab/model:free",
                                           "messages": [{"role": "user", "content": "MSG"}],
                                           "max_tokens": models.MAX_OUTPUT_TOKENS, "stream": True})
        self.assertEqual((got["status"], got["text"]), ("answered", "ANSWER"))
        got = models.call_model(dict(self.GEMINI, stream=True), "MSG", self.ENV, post=post)
        self.assertIn("only set up for OpenAI-style", got["error"])

    def test_a_cut_off_stream_is_retried_like_any_network_error(self):
        replies = iter([net.NetError("stream stopped before the reply ended"),
                        {"choices": [{"message": {"content": "ANSWER"}}], "model": "m"}])

        def post(url, payload, headers=None):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply
        got = models.call_model(dict(self.ROUTER, stream=True), "MSG", self.ENV, post=post, sleep=lambda s: None)
        self.assertEqual((got["status"], got["attempts"], got["text"]), ("answered", 2, "ANSWER"))

    def test_a_timeout_is_retried(self):
        replies = iter([net.NetError("HTTP 408", 408),
                        {"choices": [{"message": {"content": "ANSWER"}}], "model": "m"}])

        def post(url, payload, headers=None):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=post, sleep=lambda s: None)
        self.assertEqual((got["status"], got["attempts"]), ("answered", 2))

    def test_the_account_id_stays_out_of_the_error(self):
        def post(url, payload, headers=None):
            raise net.NetError(f"HTTP 408 from {net._shown(url)}", 408, '{"error": "account abc9 busy"}')
        flare = {"id": "c", "kind": "model", "provider": "cloudflare", "model": "@cf/lab/m"}
        got = models.call_model(flare, "MSG", {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "abc9"},
                                post=post, sleep=lambda s: None)
        self.assertEqual((got["status"], got["attempts"]), ("no_answer", 3))
        self.assertNotIn("abc9", got["error"])
        self.assertIn("/accounts/***/", got["error"])

    def test_spaced_waits_and_no_try_after_last_call(self):
        naps, calls = [], []

        def down(url, payload, headers=None):
            calls.append(1)
            raise net.NetError("HTTP 503", 503)
        left = iter([True, False])
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=down, sleep=naps.append,
                                waits=models.SPACED_WAITS, may_retry=lambda: next(left))
        self.assertEqual((got["status"], got["attempts"], len(calls)), ("no_answer", 2, 2))
        self.assertEqual(naps, [120, 360])
        self.assertIn("no time left", got["error"])

    def test_missing_key_sits_out_without_calling(self):
        def post(*a, **k):
            raise AssertionError("must not call")
        got = models.call_model(self.GEMINI, "MSG", {}, post=post)
        self.assertEqual((got["status"], got["error"]), ("no_answer", "GEMINI_API_KEY is not set"))

    def test_paid_openrouter_model_is_never_called(self):
        def post(*a, **k):
            raise AssertionError("must not call")
        paid = dict(self.ROUTER, model="lab/model")
        got = models.call_model(paid, "MSG", self.ENV, post=post)
        self.assertEqual(got["status"], "no_answer")
        self.assertIn("not a free model", got["error"])

    def test_rate_limit_is_retried_then_answered(self):
        calls, naps = [], []

        def post(url, payload, headers=None):
            calls.append(1)
            if len(calls) < 3:
                raise net.NetError("HTTP 429", 429)
            return {"choices": [{"message": {"content": "ANSWER"}}], "model": "m"}
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=post, sleep=naps.append)
        self.assertEqual((got["status"], got["attempts"], naps), ("answered", 3, [5, 20]))
        self.assertEqual(got["failed_tries"], ["HTTP 429", "HTTP 429"])
        self.assertIsNone(got["error"])

    def test_gives_up_after_three_tries_and_never_on_a_bad_request(self):
        def down(url, payload, headers=None):
            raise net.NetError("HTTP 503", 503)
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=down, sleep=lambda s: None)
        self.assertEqual((got["status"], got["attempts"]), ("no_answer", 3))

        def refused(url, payload, headers=None):
            raise net.NetError("HTTP 400", 400, '{"error": {"message": "bad   model\\n id"}}')
        got = models.call_model(self.ROUTER, "MSG", self.ENV, post=refused, sleep=lambda s: None)
        self.assertEqual((got["status"], got["attempts"]), ("no_answer", 1))
        self.assertEqual(got["error"], "HTTP 400 (bad model id)")

    def test_an_empty_reply_is_final(self):
        calls = []

        def post(url, payload, headers=None):
            calls.append(1)
            return {"candidates": [{"finishReason": "SAFETY"}], "modelVersion": "gemini-x-001"}
        got = models.call_model(self.GEMINI, "MSG", self.ENV, post=post)
        self.assertEqual((got["status"], got["text"], len(calls)), ("answered", "", 1))
        self.assertFalse(models.parse_answer(got["text"], HAND)["valid"])


def sse(*chunks, done=True):
    lines = [b": keep-alive\n", b"\n"]
    for c in chunks:
        lines += [b"data: " + json.dumps(c).encode() + b"\n", b"\n"]
    if done:
        lines.append(b"data: [DONE]\n")
    return lines


class StreamTests(unittest.TestCase):
    URL = "https://api.cloudflare.com/client/v4/accounts/abc/ai/v1/chat/completions"

    def test_chunks_join_into_a_plain_reply(self):
        got = net.read_events(sse(
            {"id": "r1", "model": "@cf/qwen/q", "choices": [{"delta": {"reasoning_content": "hmm"}}]},
            {"choices": [{"delta": {"content": "AN"}}]},
            {"choices": [{"delta": {"content": "SWER"}, "finish_reason": "stop"}], "usage": {"total_tokens": 9}}))
        self.assertEqual(got, {"id": "r1", "model": "@cf/qwen/q", "usage": {"total_tokens": 9},
                               "choices": [{"message": {"content": "ANSWER"}, "finish_reason": "stop"}]})

    def test_done_without_finish_reason_still_ends_the_reply(self):
        got = net.read_events(sse({"choices": [{"delta": {"content": "A"}}]}))
        self.assertEqual(got["choices"][0]["message"]["content"], "A")

    def test_a_stream_that_stops_partway_is_no_reply(self):
        with self.assertRaises(net.NetError) as e:
            net.read_events(sse({"choices": [{"delta": {"content": "A"}}]}, done=False), self.URL)
        self.assertIsNone(e.exception.status)
        self.assertNotIn("abc", str(e.exception))
        self.assertIn("after 1 pieces", str(e.exception))

    def test_a_stream_past_the_deadline_is_no_reply(self):
        ticks = iter([0, 10, 700])
        with self.assertRaises(net.NetError) as e:
            net.read_events(sse({"choices": [{"delta": {"content": "A"}}]}), self.URL,
                            deadline=600, clock=lambda: next(ticks))
        self.assertIn("ran past 600 s", str(e.exception))

    def test_an_error_inside_the_stream_is_a_provider_error(self):
        with self.assertRaises(net.NetError):
            net.read_events(sse({"error": {"message": "overloaded"}}))


if __name__ == "__main__":
    unittest.main()
