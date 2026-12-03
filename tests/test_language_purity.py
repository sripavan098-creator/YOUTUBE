"""Gates for scripts that read as machine-translated.

Both defects below shipped in real videos: a Telugu script containing
"OpenAI U.S. government guidance" verbatim, and beats split mid-clause into
fragments like "ఇది చాలా ముఖ్యమైన విషయం కానీ" ("this is a very important thing but").
"""

import unittest

from pipeline import flowfix
from pipeline import retention


class UntranslatedEnglishTests(unittest.TestCase):
    def test_flags_english_inside_a_telugu_line(self):
        stray = retention.latin_runs(
            "OpenAI U.S. government guidance ని సపోర్ట్ చేసింది.")
        self.assertEqual(stray, ["U.S", "government", "guidance"])

    def test_flags_english_inside_a_hindi_line(self):
        self.assertEqual(
            retention.latin_runs("Flipkart अभी भी डिस्काउंट पर ग्राहकों को लुभा रहा."),
            [],
            "a bare brand name is legitimate and must not be flagged",
        )
        self.assertEqual(
            retention.latin_runs("सरकार ने new policy लागू की."),
            ["new", "policy"],
        )

    def test_brand_names_and_acronyms_are_allowed(self):
        for line in ("మీ UPI డేటా ప్రమాదంలో ఉంది.",
                     "Flipkart మరియు Amazon రెండూ.",
                     "NIST ప్రమాణాలు వాడాలి.",
                     "5G నెట్‌వర్క్ అందుబాటులో ఉంది."):
            self.assertEqual(retention.latin_runs(line), [], line)

    def test_gate_rejects_a_script_with_untranslated_english(self):
        script = {
            "beats": [
                {"line": "మీ డేటా ప్రమాదంలో ఉంది?", "shot": "phone screen",
                 "role": "hook"},
                {"line": "OpenAI government guidance ని సపోర్ట్ చేసింది.",
                 "shot": "office building", "role": "fact"},
                {"line": "ఇది మార్చి నెలలో జరిగింది.", "shot": "calendar page",
                 "role": "fact"},
                {"line": "మీరు ఏమి అనుకుంటున్నారు?", "shot": "person thinking",
                 "role": "payoff"},
            ],
            "cta_screen": "గైడ్ లింక్ బయోలో ఉంది",
        }
        reason = retention.gates(script, "te")
        self.assertIn("untranslated English", reason)

    def test_english_scripts_are_not_subject_to_the_rule(self):
        script = {
            "beats": [{"line": "Your data is at risk?", "shot": "phone screen",
                       "role": "hook"}],
            "cta_screen": "link in bio",
        }
        reason = retention.gates(script, "en")
        self.assertNotIn("untranslated", reason or "")


class ClauseBoundarySplitTests(unittest.TestCase):
    def _split(self, line, lang):
        d = {"beats": [{"line": line, "shot": "phone screen", "role": "fact"}],
             "hook_text": "మీ డేటా ప్రమాదంలో ఉంది?" if lang == "te" else "आपका डेटा खतरे में?"}
        flowfix.normalize(d, lang)
        return [b["line"] for b in d["beats"]]

    def test_telugu_never_leaves_a_conjunction_dangling(self):
        parts = self._split(
            "ఇది చాలా ముఖ్యమైన విషయం కానీ ఇంకా ఆలస్యం అవుతోంది చాలా మందికి తెలియదు",
            "te")
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertNotIn(part.split()[-1], {"కానీ", "మరియు", "ఇంకా", "అయితే"},
                             f"fragment ends on a dangling conjunction: {part!r}")

    def test_hindi_never_leaves_a_conjunction_dangling(self):
        parts = self._split(
            "आपके पैसे डिस्काउंट खा रहे हैं और कीमतें जल्द बढ़ेंगी बहुत जल्दी",
            "hi")
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertNotIn(part.split()[-1], {"और", "लेकिन", "पर", "फिर"},
                             f"fragment ends on a dangling conjunction: {part!r}")

    def test_split_prefers_a_sentence_boundary(self):
        parts = self._split(
            "మొదటి వాక్యం ఇక్కడ ఉంది. రెండవ వాక్యం కూడా ఇక్కడ ఉంది చాలా పొడవుగా",
            "te")
        self.assertTrue(parts[0].endswith("."), parts[0])

    def test_every_fragment_stays_within_the_word_cap(self):
        parts = self._split(
            "ఇది చాలా ముఖ్యమైన విషయం కానీ ఇంకా ఆలస్యం అవుతోంది చాలా మందికి తెలియదు",
            "te")
        for part in parts:
            self.assertLessEqual(len(part.split()), flowfix.MAX_WORDS, part)


if __name__ == "__main__":
    unittest.main()


class MetadataLanguageTests(unittest.TestCase):
    """The title and description are read before the video is played.

    They were never checked, so an English title could sit on a Telugu video.
    """

    def _script(self):
        return {
            "beats": [
                {"line": "మీ డేటా ప్రమాదంలో ఉంది?", "shot": "phone screen",
                 "role": "hook"},
                {"line": "ఇది నిజమైన సమాచారం ఇక్కడ ఉంది.", "shot": "office building",
                 "role": "fact"},
                {"line": "మార్చి నెలలో ఇది జరిగింది.", "shot": "calendar page",
                 "role": "rehook", "stat": "₹3,000 కోట్లు"},
                {"line": "మీరు ఏమి అనుకుంటున్నారు?", "shot": "crowd walking",
                 "role": "payoff"},
            ],
            "title": "మీ డేటా ప్రమాదంలో ఉంది",
            "description": "ఈ వార్త ముఖ్యం.",
            "cta_text": "మీరు ఏమి అనుకుంటున్నారు?",
            "cta_screen": "గైడ్ లింక్ బయోలో ఉంది",
        }

    def test_english_title_is_rejected(self):
        script = self._script()
        script["title"] = "UPI data danger explained"
        self.assertIn("title has untranslated English",
                      retention.gates(script, "te"))

    def test_description_is_not_gated_because_harden_rebuilds_it(self):
        # titles.harden() overwrites description from the beats, so rejecting it
        # here only burns a retry and cannot change what ships.
        script = self._script()
        script["description"] = "NIST Post-Quantum Cryptography standards."
        self.assertIsNone(retention.gates(script, "te"))

    def test_urls_hashtags_and_handles_are_allowed_in_metadata(self):
        script = self._script()
        script["description"] = (
            "గైడ్ చూడండి https://example.com/guide #technology @channel")
        self.assertIsNone(retention.gates(script, "te"))

    def test_native_metadata_passes(self):
        self.assertIsNone(retention.gates(self._script(), "te"))
