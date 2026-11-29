import unittest
from unittest.mock import patch

from pipeline import api_resilience


class LLMFallbackTests(unittest.TestCase):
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
        ), patch.object(api_resilience, "_cb_ok", return_value=True), \
                patch.object(api_resilience, "_cb_success"):
            result = api_resilience.llm(
                "system", "prompt", "groq-model",
                gemini_model="configured-gemini-model",
            )

        self.assertEqual(result, "Gemini response")
        self.assertEqual(received_models, ["configured-gemini-model"])


if __name__ == "__main__":
    unittest.main()
