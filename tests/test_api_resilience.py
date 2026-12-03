import os
import unittest
from unittest.mock import patch

from pipeline import api_resilience
from pipeline.llm_providers import (
    DEFAULT_NVIDIA_MODEL,
    DEFAULT_OPENROUTER_MODEL,
    get_nvidia_model,
    get_openrouter_model,
)
from pipeline.providers import openrouter


class LLMFallbackTests(unittest.TestCase):
    def test_openrouter_generate_uses_shared_client(self):
        with patch.object(
            api_resilience, "_call_openrouter", return_value="OpenRouter working"
        ) as call:
            result = openrouter.generate(
                "system",
                "prompt",
                model="configured-model",
                temperature=0.2,
                max_tokens=8,
            )

        self.assertEqual(result, "OpenRouter working")
        call.assert_called_once_with(
            "system", "prompt", "configured-model", 0.2, max_tokens=8
        )

    def test_nvidia_model_aliases_and_full_ids(self):
        self.assertEqual(
            get_nvidia_model("nemotron-3.5-lightning"),
            DEFAULT_NVIDIA_MODEL,
        )
        self.assertEqual(
            get_nvidia_model("nvidia/custom-model"),
            "nvidia/custom-model",
        )
        self.assertEqual(get_nvidia_model(""), DEFAULT_NVIDIA_MODEL)

    def test_openrouter_model_alias_and_default_are_active_slugs(self):
        self.assertEqual(
            get_openrouter_model("openai/gpt-oss-120b"), DEFAULT_OPENROUTER_MODEL
        )
        self.assertEqual(get_openrouter_model("unknown-model"), DEFAULT_OPENROUTER_MODEL)

    def test_nvidia_uses_configured_model_alias(self):
        class Completions:
            def create(self, **kwargs):
                self.kwargs = kwargs
                choice = type("Choice", (), {
                    "message": type("Message", (), {"content": "response"})()
                })()
                return type("Response", (), {"choices": [choice]})()

        completions = Completions()
        client = type("Client", (), {
            "chat": type("Chat", (), {"completions": completions})()
        })()
        with patch.dict(os.environ, {
            "NVIDIA_API_KEY": "test-key",
            "NVIDIA_MODEL": "nemotron-3.5-lightning",
        }), patch("openai.OpenAI", return_value=client):
            result = api_resilience._call_nvidia_nim(
                "system", "prompt", "unused-model", 0.5
            )

        self.assertEqual(result, "response")
        self.assertEqual(completions.kwargs["model"], DEFAULT_NVIDIA_MODEL)
        self.assertEqual(
            completions.kwargs["response_format"], {"type": "json_object"}
        )

    def test_openrouter_uses_configured_model(self):
        class Completions:
            def create(self, **kwargs):
                self.kwargs = kwargs
                choice = type("Choice", (), {
                    "message": type("Message", (), {"content": "response"})()
                })()
                return type("Response", (), {"choices": [choice]})()

        completions = Completions()
        client = type("Client", (), {
            "chat": type("Chat", (), {"completions": completions})()
        })()
        with patch.dict(os.environ, {
            "OPENROUTER_API_KEY": "test-key",
            "OPENROUTER_MODEL": "openai/gpt-oss-120b",
        }), patch("openai.OpenAI", return_value=client):
            result = api_resilience._call_openrouter(
                "system", "prompt", "groq-model", 0.5
            )

        self.assertEqual(result, "response")
        self.assertEqual(
            completions.kwargs["model"], DEFAULT_OPENROUTER_MODEL
        )

    def test_unconfigured_optional_providers_are_skipped_and_ollama_is_opt_in(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(
            api_resilience.requests, "get"
        ) as request:
            active = [name for name, _ in api_resilience.active_providers()]

        self.assertEqual(active, [])
        request.assert_not_called()

    def test_ollama_is_included_only_when_enabled_and_healthy(self):
        with patch.dict(os.environ, {
            "OLLAMA_ENABLED": "1",
            "OLLAMA_BASE_URL": "http://localhost:11434",
        }, clear=True), patch.object(
            api_resilience.requests, "get",
            return_value=type("Response", (), {"status_code": 200})(),
        ) as request:
            active = [name for name, _ in api_resilience.active_providers()]

        self.assertEqual(active, ["ollama"])
        request.assert_called_once_with("http://localhost:11434/api/tags", timeout=1)

    def test_ollama_is_skipped_when_health_check_fails(self):
        with patch.dict(os.environ, {"OLLAMA_ENABLED": "1"}, clear=True), patch.object(
            api_resilience.requests, "get",
            side_effect=api_resilience.requests.ConnectionError("offline"),
        ) as request:
            active = [name for name, _ in api_resilience.active_providers()]

        self.assertEqual(active, [])
        request.assert_called_once()

    def test_nvidia_and_openrouter_follow_groq_and_gemini(self):
        expected_order = ["groq", "gemini", "nvidia_nim", "openrouter"]
        actual_order = [name for name, _ in api_resilience.PROVIDERS][:4]
        self.assertEqual(actual_order, expected_order)

        calls = []

        def fail(name):
            def provider(system, prompt, model, temp):
                calls.append(name)
                raise RuntimeError(f"{name} unavailable")
            return provider

        def openrouter(system, prompt, model, temp):
            calls.append("openrouter")
            return "fallback response"

        providers = [
            ("groq", fail("groq")),
            ("gemini", fail("gemini")),
            ("nvidia_nim", fail("nvidia_nim")),
            ("openrouter", openrouter),
        ]
        with patch.object(api_resilience, "PROVIDERS", providers), \
                patch.object(api_resilience, "active_providers", return_value=providers), \
                patch.object(api_resilience, "_cb_ok", return_value=True), \
                patch.object(api_resilience, "_cb_failure"), \
                patch.object(api_resilience, "_cb_success"):
            result = api_resilience.llm("system", "prompt", "groq-model")

        self.assertEqual(result, "fallback response")
        self.assertEqual(calls, expected_order)

    def test_resilient_chain_uses_configured_gemini_model(self):
        received_models = []

        def gemini(system, prompt, model, temp):
            received_models.append(model)
            return "Gemini response"

        with patch.object(
            api_resilience, "PROVIDERS", [("gemini", gemini)]
        ), patch.object(api_resilience, "active_providers",
                        return_value=[("gemini", gemini)]), \
                patch.object(api_resilience, "_cb_ok", return_value=True), \
                patch.object(api_resilience, "_cb_success"):
            result = api_resilience.llm(
                "system", "prompt", "groq-model",
                gemini_model="configured-gemini-model",
            )

        self.assertEqual(result, "Gemini response")
        self.assertEqual(received_models, ["configured-gemini-model"])


if __name__ == "__main__":
    unittest.main()


class GeminiModelFallbackTests(unittest.TestCase):
    """A 404 means "this key cannot see that model name", not "the key is dead".

    Production hit 404 on gemini-2.5-flash and the whole provider was abandoned,
    which dropped the script chain onto one overloaded Groq key.
    """

    def _response(self, status, text="ok"):
        class _Resp:
            status_code = status

            def raise_for_status(self):
                if status >= 400:
                    raise api_resilience.requests.HTTPError(response=self)

            def json(self):
                return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

        return _Resp()

    def test_404_walks_to_the_next_model_name(self):
        seen = []

        def fake_post(url, **kwargs):
            name = url.split("/models/")[1].split(":")[0]
            seen.append(name)
            # 404 whatever leads the chain, so this keeps testing the walk itself
            # rather than which alias happens to be first today.
            return self._response(404 if len(seen) == 1 else 200, "hello")

        with patch.object(api_resilience, "requests") as req, \
             patch("pipeline.provider_keys.gemini_keys", return_value=["k1"]):
            req.post.side_effect = fake_post
            req.HTTPError = __import__("requests").HTTPError
            out = api_resilience._call_gemini("sys", "prompt", "gemini-2.5-flash", 0.5)

        self.assertEqual(out, "hello")
        self.assertEqual(seen[0], "gemini-flash-latest")
        self.assertGreater(len(seen), 1, "did not try another model name")

    def test_retired_name_is_dropped_so_a_working_alias_leads(self):
        # gemini-2.5-flash 404s for a key that has quota, so a chain led by it wastes
        # four requests before reaching a name that answers.
        chain = api_resilience._gemini_model_chain("gemini-2.5-flash")
        self.assertNotIn("gemini-2.5-flash", chain)
        self.assertEqual(chain[0], "gemini-flash-latest")
        self.assertEqual(len(chain), len(set(chain)))

    def test_an_unknown_name_is_still_tried_first(self):
        chain = api_resilience._gemini_model_chain("gemini-9-experimental")
        self.assertEqual(chain[0], "gemini-9-experimental")

    def test_all_names_404_raises_instead_of_hanging(self):
        with patch.object(api_resilience, "requests") as req, \
             patch("pipeline.provider_keys.gemini_keys", return_value=["k1"]):
            req.post.return_value = self._response(404)
            req.HTTPError = __import__("requests").HTTPError
            with self.assertRaises(RuntimeError):
                api_resilience._call_gemini("sys", "prompt", "gemini-2.5-flash", 0.5)
