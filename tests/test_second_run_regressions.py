"""Defects found in the 2026-12-03 second run (after the provider fixes).

That run got NVIDIA and OpenRouter answering, but four new problems showed up.
"""

import time
import unittest
from unittest import mock

from pipeline import langfix, retention, scripts


class LangfixMustNotRewriteNativeWordsTests(unittest.TestCase):
    """The log showed: langfix repaired 1: [('आपके', 'Peak', 1.0)]

    "your" in Hindi became the English word "Peak", which then failed the stake gate
    for having no second-person marker -- a rejection caused by the repair step.
    """

    TERMS = ["Peak", "Astrobase", "SpaceX", "Google", "Meta", "GPU"]

    def test_second_person_is_never_rewritten(self):
        for line in ("आपके डेटा खतरे में है.", "आपकी जानकारी बेच दी गई.",
                     "आपको पता होना चाहिए.", "मీ డేటా ప్రమాదంలో ఉంది."):
            out, fixes = langfix.repair_line(line, "hi", self.TERMS)
            self.assertEqual(fixes, [], f"{line} -> {out}")

    def test_short_words_are_left_alone(self):
        # 'pake' and 'Peak' both reduce to the skeleton 'pk'; a 2-consonant skeleton
        # must never be treated as a match.
        self.assertLess(len(langfix._skeleton("pake")), langfix.MIN_SKELETON)
        out, fixes = langfix.repair_line("पानी पीना जरूरी है.", "hi", self.TERMS)
        self.assertEqual(fixes, [])

    def test_a_genuine_transliteration_is_still_repaired(self):
        out, fixes = langfix.repair_line("अस्ट्रोबेस ने लॉन्च किया.", "hi", self.TERMS)
        self.assertEqual(len(fixes), 1)
        self.assertIn("Astrobase", out)


class NumericWordsAreNativeTests(unittest.TestCase):
    """'million' was rejected as untranslated English for correct Hindi writing."""

    def test_number_words_are_allowed(self):
        for line in ("million डॉलर का निवेश हुआ.",
                     "20 million लोगों ने देखा.",
                     "करीब 5 percent की बढ़ोतरी."):
            self.assertEqual(retention.stray_phrases(line), [], line)

    def test_real_english_phrases_are_still_caught(self):
        self.assertTrue(retention.stray_phrases("सरकार ने new policy लागू की."))


class PausedProviderGoesLastTests(unittest.TestCase):
    """Groq was tried first on every story even after a TPD pause was recorded."""

    def _cands(self):
        return [("groq", lambda *a: None, "m"), ("gemini", lambda *a: None, "m"),
                ("nvidia_nim", lambda *a: None, "m")]

    def test_paused_groq_is_moved_to_the_back(self):
        with mock.patch.object(scripts, "_providers", wraps=scripts._providers):
            from pipeline.flowfix import GROQ
            GROQ.dead_until = time.time() + 600
            try:
                order = [n for n, _, _ in scripts._available_first(self._cands())]
            finally:
                GROQ.dead_until = 0.0
        self.assertEqual(order[-1], "groq")

    def test_healthy_groq_stays_first(self):
        from pipeline.flowfix import GROQ
        GROQ.dead_until = 0.0
        order = [n for n, _, _ in scripts._available_first(self._cands())]
        self.assertEqual(order[0], "groq")


class GeminiAliasFirstTests(unittest.TestCase):
    """gemini-2.5-flash and gemini-2.0-flash both 404'd; the alias is tried first so a
    dead key is distinguishable from a retired model name."""

    def test_alias_is_first_even_when_config_names_a_retired_model(self):
        from pipeline.api_resilience import _gemini_model_chain
        chain = _gemini_model_chain("gemini-2.5-flash")
        self.assertEqual(chain[0], "gemini-flash-latest")
        self.assertNotIn("gemini-2.5-flash", chain)


if __name__ == "__main__":
    unittest.main()
