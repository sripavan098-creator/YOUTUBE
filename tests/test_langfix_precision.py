"""langfix must only repair genuine transliterations.

The 2026-12-04 run shipped videos containing words that were already correct in
the native script but got rewritten to unrelated English words:

    langfix repaired 5: [('स्टार्टअप', 'Starship', 0.73), ...]
    langfix repaired 6: [('స్టైల్', 'Pastel', 0.86), ...]
    langfix repaired 3: [..., ('होल्डिंग्स', 'Looms', 0.67)]

"startup", "style" and "holdings" are normal Hindi/Telugu loanwords. The repair
step damaged them, and the videos were published with the damage.
"""

import unittest

from pipeline import langfix


class CorrectNativeWordsAreLeftAloneTests(unittest.TestCase):
    CASES = [
        # (written token, lang, the wrong term the fuzzy match used to pick)
        ("स्टार्टअप", "hi", "Starship"),
        ("स्टाइल", "hi", "Pastel"),
        ("होल्डिंग्स", "hi", "Looms"),
        ("స్టైల్", "te", "Pastel"),
    ]

    def test_already_correct_words_are_not_rewritten(self):
        for token, lang, wrong in self.CASES:
            line = f"{token} बात है."
            out, fixes = langfix.repair_line(line, lang, [wrong])
            self.assertEqual(fixes, [], f"{token} was rewritten to {wrong}")
            self.assertIn(token, out)


class GenuineTransliterationsAreStillRepairedTests(unittest.TestCase):
    CASES = [
        ("अस्ट्रोबेस ने लॉन्च किया.", "hi", "Astrobase"),
        ("గ్రీడ్ పెరిగింది.", "te", "Greed"),
        ("మీనాక్షి చెప్పింది.", "te", "Meenakshi"),
    ]

    def test_real_transliteration_is_repaired(self):
        for line, lang, term in self.CASES:
            out, fixes = langfix.repair_line(line, lang, [term])
            self.assertTrue(fixes, f"{line} should have been repaired to {term}")
            self.assertIn(term, out)


class ScoringSeparatesTheTwoTests(unittest.TestCase):
    """The decision rests on skeleton exactness, which is what tells them apart."""

    def test_false_matches_never_reach_the_skeleton_threshold(self):
        for token, lang, wrong in CorrectNativeWordsAreLeftAloneTests.CASES:
            latin = langfix.to_latin(token, lang)
            ratio = langfix._ratio(langfix._skeleton(latin),
                                   langfix._skeleton(wrong))
            self.assertLess(ratio, langfix.SKELETON_EXACT,
                            f"{token}/{wrong} skeleton {ratio:.2f} too close")

    def test_real_matches_clear_it(self):
        for line, lang, term in GenuineTransliterationsAreStillRepairedTests.CASES:
            token = line.split()[0].strip(".,")
            latin = langfix.to_latin(token, lang)
            ratio = langfix._ratio(langfix._skeleton(latin),
                                   langfix._skeleton(term))
            self.assertGreaterEqual(ratio, langfix.SKELETON_EXACT,
                                    f"{token}/{term} skeleton {ratio:.2f} too far")


if __name__ == "__main__":
    unittest.main()
