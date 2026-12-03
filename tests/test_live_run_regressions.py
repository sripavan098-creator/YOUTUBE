"""Every string the live run of 2026-12-03 was rejected for.

That run produced zero videos: the gate rejected proper nouns (Astrobase, SpaceX,
Dots, ORA, Plus/Pro, Vincodez) and an English description that titles.harden()
discards anyway. These cases pin the balance: names pass, English phrases fail.
"""

import unittest

from pipeline import retention


class AcceptsProperNounsTests(unittest.TestCase):
    def test_single_brand_names_survive(self):
        for line in (
            "Astrobase स्टार्टअप ने लॉन्च किया.",
            "Meta Dots AI फीचर लाया.",
            "Vincodez कंपनी का नया ऐप आया.",
            "ORA फीचर आज शुरू हुआ.",
            "Meta AI Plus Pro सब्सक्रिप्शन आया.",
        ):
            self.assertEqual(retention.stray_phrases(line), [], line)

    def test_capitalised_technical_phrases_survive(self):
        for line in (
            "SpaceX Falcon रॉकेट लॉन्च हुआ.",
            "NIST Post-Quantum Cryptography मानक अपनाए.",
            "ऐप Galaxy S24 पर चलेगा.",
        ):
            self.assertEqual(retention.stray_phrases(line), [], line)

    def test_the_allowlisted_brands_still_pass(self):
        line = "Flipkart और Amazon दोनों UPI पर छूट दे रहे हैं."
        self.assertEqual(retention.stray_phrases(line), [])


class RejectsRealEnglishTests(unittest.TestCase):
    def test_untranslated_sentence_is_still_caught(self):
        found = retention.stray_phrases(
            "OpenAI U.S. government guidance ని సపోర్ట్ చేసింది.")
        self.assertTrue(found, "the original defect must still be rejected")

    def test_lowercase_english_phrase_is_caught(self):
        self.assertTrue(retention.stray_phrases("सरकार ने new policy लागू की."))

    def test_common_english_words_are_caught_alone(self):
        for line in ("अनुभव listening identity का हिस्सा है.",
                     "यह wrapped वर्ज़न है.",
                     "Source: TechCrunch"):
            self.assertTrue(retention.stray_phrases(line), line)

    def test_capitalised_english_sentence_start_is_still_a_phrase(self):
        # Two capitalised English words in a row are only exempt when they are a
        # known-name shape; a full English clause must not slip through.
        self.assertTrue(retention.stray_phrases(
            "यह खबर government guidance के बारे में है."))


class LiveScriptStillPassesTests(unittest.TestCase):
    def test_a_full_native_script_passes_the_gate(self):
        script = {
            "beats": [
                {"line": "आपका डेटा खतरे में है?", "shot": "person looking at phone",
                 "role": "hook"},
                {"line": "नए नियम आए हैं पूरा देश बदल रहा है.", "shot": "government building",
                 "role": "fact"},
                {"line": "करीब दो हज़ार करोड़ खर्च होंगे.", "shot": "money counting machine",
                 "role": "rehook", "stat": "₹2,000 करोड़"},
                {"line": "क्या आपको यह पता था?", "shot": "crowd walking street",
                 "role": "payoff"},
            ],
            "title": "आपका डेटा खतरे में है",
            "cta_text": "गाइड का लिंक बायो में है",
            "cta_screen": "गाइड का लिंक बायो में है",
        }
        self.assertIsNone(retention.gates(script, "hi"))


if __name__ == "__main__":
    unittest.main()
