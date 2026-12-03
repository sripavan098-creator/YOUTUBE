import unittest
from unittest.mock import patch

from pipeline import flowfix, main, retention


class FlowfixTests(unittest.TestCase):
    def test_telugu_normalization_preserves_hook_bounds_and_concrete_unique_shots(self):
        beats = [
            {"line": "మీరు phone update ధర చూడండి ఇప్పుడు?", "shot": "smartphone screen"},
            {"line": "కొత్త update వల్ల ధర మారుతుంది", "shot": "smartphone screen"},
            {"line": "ఇది మూడు నెలల తర్వాత అమలవుతుంది", "shot": "smartphone screen"},
            {"line": "కంపెనీ కొత్త వివరాలు వెల్లడించింది", "shot": "smartphone screen"},
            {"line": "అందుకే మీ ఎంపిక మారవచ్చు", "shot": "smartphone screen"},
            {"line": "మీరు ఏది ఎంచుకుంటారు చెప్పండి?", "shot": "smartphone screen"},
        ]
        script = {"beats": beats}

        flowfix.normalize(script, "te")

        hook_words = len(script["beats"][0]["line"].split())
        self.assertEqual(hook_words, 6)
        self.assertLessEqual(hook_words, flowfix.MAX_HOOK)
        shots = [beat["shot"] for beat in script["beats"]]
        self.assertEqual(len(shots), len(set(shots)))
        for shot in shots:
            self.assertTrue(retention.shot_ok(shot)[0], shot)

    def test_groq_breaker_pauses_until_quota_cooldown_expires(self):
        breaker = flowfix.Breaker()
        with patch("pipeline.flowfix.time.time", return_value=1000):
            breaker.open_for(60, "TPD")
        with patch("pipeline.flowfix.time.time", return_value=1059):
            with self.assertRaisesRegex(RuntimeError, "quota exhausted"):
                breaker.check()
        with patch("pipeline.flowfix.time.time", return_value=1061):
            breaker.check()

    def test_one_run_channel_filter_does_not_change_default(self):
        self.assertIsNone(main._channel_filter_from_args(["--now"]))
        self.assertEqual(main._channel_filter_from_args(["--now", "--only", "te"]), {"te"})
        self.assertEqual(main._channel_filter_from_args(["--now", "--only", "hi"]), {"hi"})
        with self.assertRaises(SystemExit):
            main._channel_filter_from_args(["--now", "--only", "unknown"])

    def test_now_passes_channel_filter_to_batch(self):
        with patch.object(main, "morning") as morning, \
                patch.object(main.sys, "argv", ["pipeline.main", "--now", "--only", "te"]):
            main.main()

        morning.assert_called_once_with(channel_filter={"te"})


if __name__ == "__main__":
    unittest.main()
