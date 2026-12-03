import unittest

from pipeline import voice


class VoiceTimingTests(unittest.TestCase):
    def test_estimated_word_timings_leave_only_small_edge_margins(self):
        words = voice._estimate_word_times("one two three", 4.0)

        self.assertLessEqual(words[0]["start"], 0.02)
        self.assertGreaterEqual(words[-1]["end"], 3.97)

    def test_beat_gaps_are_brief(self):
        self.assertEqual(voice.GAP_BEFORE["fact"], 0.04)
        self.assertLessEqual(voice.GAP_BEFORE["payoff"], 0.2)

    def test_sarvam_pace_is_fast_enough_for_short_form(self):
        self.assertEqual(voice._sarvam_pace("+14%"), 1.44)
        self.assertEqual(voice._sarvam_pace("+80%"), 1.8)

    def test_config_rate_maps_to_1_5x_pace(self):
        # The channel rate is the only knob that controls how fast the voice reads.
        # +20% must land on 1.5 pace; anything lower is the slow read being reported.
        self.assertEqual(voice._sarvam_pace("+20%"), 1.5)

    def test_prosody_applies_config_rate_to_edge_tts(self):
        rate, _pitch, _vol = voice.prosody("+20%", "+3Hz", "+0%", "curious")
        self.assertEqual(rate, "+20%")


if __name__ == "__main__":
    unittest.main()
