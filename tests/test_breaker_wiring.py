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
