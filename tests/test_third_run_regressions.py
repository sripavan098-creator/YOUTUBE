"""Defects from the run whose keys_check output is in the 2026-12-03 transcript.

keys_check proved the keys are real: groq OK, nvidia_nim OK, openrouter OK, and
gemini reached gemini-flash-latest and got a 429 (so the key is valid and has a
quota). The pipeline still produced nothing.
"""

import unittest
from unittest import mock

from pipeline import api_resilience, scripts


class GeminiRetiredNamesTests(unittest.TestCase):
    """gemini-2.5-flash 404'd while gemini-flash-latest answered with 429.

    So the key is fine and that dated name does not resolve. A chain led by the
    requested name therefore 404'd four times before reaching a name that worked.
    """

    def test_retired_names_are_never_in_a_chain(self):
        for retired in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"):
            self.assertNotIn(retired, api_resilience._gemini_model_chain(retired))

    def test_a_working_alias_leads(self):
        self.assertEqual(api_resilience._gemini_model_chain("gemini-2.5-flash")[0],
                         "gemini-flash-latest")

    def test_config_no_longer_names_a_retired_model(self):
        import pathlib
        import yaml
        cfg = yaml.safe_load((pathlib.Path(scripts.ROOT) / "config.yaml")
                             .read_text(encoding="utf-8"))
        for field in ("model_fallback", "model_fallback2"):
            value = str(cfg.get(field, ""))
            if value:
                self.assertNotIn(value, api_resilience.GEMINI_RETIRED, field)


class GeminiRetryStormTests(unittest.TestCase):
    """One exhausted key produced twelve requests per call.

    _with_retry retried 429 three times per model name, the flowfix wrapper retried
    four times around that, and there are two keys.
    """

    def test_429_is_not_retried_inside_the_gemini_path(self):
        calls = []

        def fake_post(url, **kw):
            calls.append(url)
            resp = mock.Mock(status_code=429)
            resp.raise_for_status.side_effect = scripts.requests.HTTPError(response=resp)
            return resp

        with mock.patch.object(scripts, "gemini_keys", return_value=["k1"]), \
             mock.patch("pipeline.scripts.requests.post", side_effect=fake_post):
            with self.assertRaises(Exception):
                scripts._gemini("sys", "prompt", "gemini-flash-latest")

        # One request for the first key, one for the second. No per-name retry storm.
        self.assertLessEqual(len(calls), 2, f"{len(calls)} requests: {calls}")

    def test_404_still_walks_the_chain(self):
        seen = []

        def fake_post(url, **kw):
            seen.append(url.split("/models/")[1].split(":")[0])
            if len(seen) == 1:
                resp = mock.Mock(status_code=404)
                resp.raise_for_status.side_effect = scripts.requests.HTTPError(
                    response=resp)
                return resp
            resp = mock.Mock(status_code=200)
            resp.raise_for_status.return_value = None
            resp.json.return_value = {"candidates": [{"content": {"parts": [
                {"text": "ok"}]}}]}
            return resp

        with mock.patch.object(scripts, "gemini_keys", return_value=["k1"]), \
             mock.patch("pipeline.scripts.requests.post", side_effect=fake_post):
            self.assertEqual(scripts._gemini("s", "p", "gemini-flash-latest"), "ok")
        self.assertGreater(len(seen), 1)


class NvidiaEmptyObjectTests(unittest.TestCase):
    """keys_check printed nvidia_nim '{}', i.e. an empty JSON object, as a success."""

    def test_empty_json_object_is_a_failure_not_an_answer(self):
        resp = mock.Mock()
        resp.choices = [mock.Mock(message=mock.Mock(content="{}"))]
        client = mock.Mock()
        client.chat.completions.create.return_value = resp
        with mock.patch.dict("os.environ", {"NVIDIA_API_KEY": "nvapi-x"}), \
             mock.patch("openai.OpenAI", return_value=client):
            with self.assertRaises(Exception):
                api_resilience._call_nvidia_nim("sys", "prompt", "m", 0.5)


class AnglesUsesTheBreakerTests(unittest.TestCase):
    """write_script consulted the breaker; propose_angles did not, so every story
    re-paid a Groq TPD backoff even after 'Groq paused 7m (TPD)' was printed."""

    def test_open_circuit_skips_the_provider(self):
        from pipeline.api_resilience import _cb_failure
        story = {"title": "t", "url": "u", "body": "b"}
        tried = []

        def boom(*a, **k):
            tried.append(1)
            raise AssertionError("provider should have been skipped")

        def groq_ok(*a, **k):
            return ('{"angles": [{"take": "a", "hook_idea": "h", "key_facts": ["f"]},'
                    ' {"take": "b", "hook_idea": "i", "key_facts": ["g"]}]}')

        providers = [("groq", boom, "m"), ("nvidia_nim", groq_ok, "m")]
        for _ in range(api_resilience.CB_THRESHOLD):
            _cb_failure("groq")
        try:
            with mock.patch.object(scripts, "_providers", return_value=providers):
                out = scripts.propose_angles(story, {})
            self.assertEqual(tried, [])
            self.assertTrue(out)
        finally:
            api_resilience._cb_success("groq")


if __name__ == "__main__":
    unittest.main()


class QuotaOpensTheCircuitImmediatelyTests(unittest.TestCase):
    """A daily cap is not a blip.

    CB_THRESHOLD=3 meant a TPD-exhausted provider was retried on three separate
    stories before being skipped, and each retry paid the full backoff.
    """

    def test_quota_error_opens_after_one_failure(self):
        api_resilience._cb_success("probe")
        api_resilience._cb_failure("probe", RuntimeError("429 quota exceeded TPD"))
        self.assertFalse(api_resilience._cb_ok("probe"))
        api_resilience._cb_success("probe")

    def test_a_transient_error_still_needs_the_threshold(self):
        api_resilience._cb_success("probe2")
        api_resilience._cb_failure("probe2", RuntimeError("503 high demand"))
        self.assertTrue(api_resilience._cb_ok("probe2"))
        api_resilience._cb_success("probe2")

    def test_quota_window_is_longer_than_a_blip_window(self):
        self.assertGreater(api_resilience.CB_QUOTA_SECONDS,
                           api_resilience.CB_OPEN_SECONDS)


class CreditExhaustionTests(unittest.TestCase):
    """OpenRouter answered 402 "would exceed your available credits" and the run
    retried it three times, losing the last fallback on that story."""

    def test_402_is_treated_as_permanent(self):
        class _Resp:
            status_code = 402

        class _Err(Exception):
            response = _Resp()

        self.assertTrue(api_resilience._is_quota_error(
            _Err("This request would exceed your available credits")))

    def test_402_opens_the_circuit_at_once(self):
        class _Resp:
            status_code = 402

        class _Err(Exception):
            response = _Resp()

        api_resilience._cb_success("or402")
        api_resilience._cb_failure("or402", _Err("credits"))
        self.assertFalse(api_resilience._cb_ok("or402"))
        api_resilience._cb_success("or402")

    def test_a_server_error_is_still_transient(self):
        class _Resp:
            status_code = 503

        class _Err(Exception):
            response = _Resp()

        self.assertFalse(api_resilience._is_quota_error(_Err("high demand")))
