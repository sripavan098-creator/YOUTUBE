"""Provider model ids must be real catalogue entries.

pipeline/llm_providers.py previously mapped every internal name to
"nvidia/nemotron-3.5-bolt-e4b", "nvidia/ising-calibration-1.5-31b" and
"poolside/laguna-xs-2.1". None of those exist in the NVIDIA NIM catalogue, so a
paid, working NVIDIA key produced a 404 on every call and the provider was dead
weight in the failover chain.
"""

import unittest

from pipeline import llm_providers


class NvidiaModelIdsTests(unittest.TestCase):
    # Verified at build.nvidia.com. Keep this list to ids that actually resolve.
    REAL_NVIDIA_IDS = {
        "meta/llama-3.3-70b-instruct",
        "meta/llama-3.1-8b-instruct",
        "meta/llama-3.1-70b-instruct",
        "nvidia/llama-3.1-nemotron-70b-instruct",
        "mistralai/mistral-large-2-instruct",
        "qwen/qwen2.5-coder-32b-instruct",
    }

    def test_no_invented_model_names(self):
        for model in llm_providers.NVIDIA_FALLBACK:
            self.assertIn(model, self.REAL_NVIDIA_IDS,
                          f"{model} is not a real NVIDIA NIM model id")

    def test_every_alias_resolves_to_a_real_id(self):
        for alias in llm_providers.NVIDIA_MODELS:
            resolved = llm_providers.get_nvidia_model(alias)
            self.assertIn(resolved, self.REAL_NVIDIA_IDS,
                          f"{alias} -> {resolved} is not a real NVIDIA model")

    def test_unknown_bare_alias_falls_back_to_a_real_id(self):
        # A bare word is an internal alias, so it must resolve to something real.
        self.assertIn(llm_providers.get_nvidia_model("llama-9-unreleased"),
                      self.REAL_NVIDIA_IDS)

    def test_any_namespaced_id_is_preserved(self):
        # NIM serves 100+ ids from many vendors; a namespaced id is the user's choice
        # and must reach the API unchanged so a 404 can report the real name.
        for model in ("deepseek-ai/deepseek-r1", "some/unknown-model"):
            self.assertEqual(llm_providers.get_nvidia_model(model), model)

    def test_a_full_nvidia_id_is_preserved(self):
        full = "deepseek-ai/deepseek-r1"
        self.assertEqual(llm_providers.get_nvidia_model(full), full)


class OtherProviderIdsTests(unittest.TestCase):
    def test_openrouter_default_is_a_namespaced_slug(self):
        self.assertIn("/", llm_providers.DEFAULT_OPENROUTER_MODEL)

    def test_known_openrouter_models_are_passed_through(self):
        # get_openrouter_model keeps any slug it does not recognise.
        self.assertEqual(llm_providers.get_openrouter_model("anthropic/claude-3.5-sonnet"),
                         "anthropic/claude-3.5-sonnet")


if __name__ == "__main__":
    unittest.main()
