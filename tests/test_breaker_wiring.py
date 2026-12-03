"""The circuit breaker must actually be consulted on the script-writing path.

It was only wired into api_resilience.llm(), which write_script never calls, so a
rate-limited provider kept paying its full backoff for every script in the run.
"""

import unittest
from unittest import mock

import yaml

from pipeline import api_resilience, scripts

CFG = yaml.safe_load(open("config.yaml"))
LCFG = CFG["channels"]["te"]


class ScriptPathBreakerTests(unittest.TestCase):
    def setUp(self):
        api_resilience._CB.clear()

    def test_open_circuit_skips_the_provider_without_calling_it(self):
        api_resilience._CB["groq"] = {"failures": 3,
                                      "open_until": float("inf")}
        called = []

        def boom(*a, **k):
            called.append(1)
            raise AssertionError("provider must not be called while open")

        with mock.patch.object(scripts, "_providers", return_value=[("groq", boom, "m")]):
            with self.assertRaises(RuntimeError) as ctx:
                scripts.write_script({"title": "t", "url": "u", "body": "b"}, {"take": "t", "hook_idea": "h", "key_facts": ["f"]}, LCFG, CFG)
        self.assertEqual(called, [])
        self.assertIn("circuit open", str(ctx.exception))

    def test_repeated_failures_open_the_circuit(self):
        def fail(*a, **k):
            raise RuntimeError("429 rate limited")

        with mock.patch.object(scripts, "_providers", return_value=[("groq", fail, "m")]):
            for _ in range(api_resilience.CB_THRESHOLD):
                with self.assertRaises(RuntimeError):
                    scripts.write_script({"title": "t", "url": "u", "body": "b"}, {"take": "t", "hook_idea": "h", "key_facts": ["f"]}, LCFG, CFG)
        self.assertFalse(api_resilience._cb_ok("groq"),
                         "breaker should be open after repeated failures")


if __name__ == "__main__":
    unittest.main()


class ScriptPathGeminiModelFallbackTests(unittest.TestCase):
    """A 404 on one model name must not fail the whole story.

    Every story in the 2026-12-03 run died because config.yaml asks for
    gemini-2.5-flash, the key 404s it, and scripts._gemini had no name fallback --
    only api_resilience._call_gemini did, and the script path never calls that.
    """

    def _resp(self, status, text="{}"):
        r = mock.Mock()
        r.status_code = status
        r.json.return_value = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
        if status >= 400:
            import requests
            r.raise_for_status.side_effect = requests.HTTPError(
                f"{status} Client Error", response=r)
        else:
            r.raise_for_status.return_value = None
        return r

    def test_404_falls_through_to_a_working_model_name(self):
        seen = []

        def fake_post(url, **kw):
            name = url.split("/models/")[1].split(":")[0]
            seen.append(name)
            # 404 whatever leads the chain, so the walk is exercised whatever the
            # alias list currently contains.
            if len(seen) == 1:
                return self._resp(404)
            return self._resp(200, '{"ok": 1}')

        with mock.patch.object(scripts, "gemini_keys", return_value=["k"]), \
             mock.patch("pipeline.scripts.requests.post", side_effect=fake_post):
            out = scripts._gemini("sys", "prompt", "gemini-flash-latest")

        self.assertEqual(out, '{"ok": 1}')
        self.assertEqual(seen[0], "gemini-flash-latest")
        self.assertGreater(len(seen), 1,
                           "should have tried a fallback model name after the 404")
