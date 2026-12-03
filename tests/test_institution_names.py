"""Exam and institution names must not be rejected as untranslated English.

The 2026-12-04 run lost a Telugu story to:
    beat 1 has untranslated English ['iim Indore']
    beat 0 has untranslated English ['CAT answer key']
    title has untranslated English ['cat response sheet']

"IIM Indore" is a name and belongs in Latin. "answer key" is genuinely English
and should still be caught.
"""

import unittest

from pipeline import retention


class InstitutionNamesPassTests(unittest.TestCase):
    def test_acronym_with_a_name_is_allowed(self):
        for line in ("IIM Indore ने जारी किया.",
                     "iim Indore में पढ़ाई होती है.",
                     "NVIDIA ने नया चिप बनाया.",
                     "RBI ने दर घटाई."):
            self.assertEqual(retention.stray_phrases(line), [], line)

    def test_lowercased_acronym_still_counts(self):
        # The model lowercases acronyms; that is a casing slip, not English prose.
        self.assertEqual(retention.stray_phrases("iim Indore में पढ़ाई."), [])


class RealEnglishIsStillCaughtTests(unittest.TestCase):
    def test_english_phrases_are_rejected(self):
        for line in ("CAT answer key आ गई.",
                     "Answer key जारी हो गई.",
                     "सरकार ने new policy लागू की.",
                     "government guidance जारी हुई."):
            self.assertTrue(retention.stray_phrases(line), line)

    def test_a_normal_word_before_a_name_is_not_an_institution(self):
        # "Answer key" must not be excused just because "key" is lowercase.
        self.assertTrue(retention.stray_phrases("Answer key जारी हो गई."))


if __name__ == "__main__":
    unittest.main()
