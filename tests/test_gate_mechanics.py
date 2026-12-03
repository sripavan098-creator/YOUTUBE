"""Gates that reject on things the pipeline can fix itself.

The 2026-12-04 run spent 12 model calls on one story and still failed. Most of the
rejections were mechanical - an over-long hook, a missing hashtag list, a name in
Latin - and the pipeline already knew how to fix them. It just asked the model
again instead.
"""

import unittest
from unittest import mock

from pipeline import flowfix, images, scripts


class HookIsNormalisedBeforeItIsJudgedTests(unittest.TestCase):
    """The wrapper returned early on "hook is" before normalise() ran.

    That made the word limit unsatisfiable: the normaliser existed to trim the
    hook, but the rejection was issued first, so every attempt failed on a rule
    the pipeline could have fixed.
    """

    def setUp(self):
        flowfix.wrap(scripts)

    def test_an_over_long_hook_is_trimmed_not_rejected(self):
        d = {
            "beats": [{"line": " ".join(["word"] * 8), "shot": "a"}]
            + [{"line": " ".join(["word"] * 5), "shot": f"s{i}"} for i in range(4)],
            "hook_text": " ".join(["card"] * 6),
            "title": "T", "claim": "c", "supporting_facts": ["1", "2", "3"],
            "story_format": "explainer", "cta_text": "x", "hashtags": ["#a"],
        }
        reason = scripts.check_script(d, "en")
        self.assertLessEqual(len(d["beats"][0]["line"].split()),
                             scripts.HOOK_MAX_WORDS)
        self.assertNotIn("hook is", str(reason))


class HookCardLimitMatchesItsGateTests(unittest.TestCase):
    """The card allows 5 words but the normaliser trimmed to the spoken limit of 6,
    so the normaliser produced a script that still failed the card gate."""

    def test_card_is_trimmed_to_its_own_limit(self):
        d = {"beats": [{"line": "a b c", "shot": "x"}],
             "hook_text": "one two three four five six seven"}
        flowfix.normalize(d, "en")
        self.assertLessEqual(len(d["hook_text"].split()), 5)

    def test_limits_are_independent(self):
        self.assertEqual(flowfix.MAX_HOOK, scripts.HOOK_MAX_WORDS)
        self.assertEqual(flowfix.MAX_HOOK_CARD, scripts.HOOK_CARD_MAX_WORDS)


class MissingHashtagsAreFilledTests(unittest.TestCase):
    """'nvidia_nim#3: missing hashtags' cost a whole provider attempt."""

    def test_normaliser_supplies_a_default_list(self):
        d = {"beats": [{"line": "a b c", "shot": "x"}], "hook_text": "a b"}
        log = flowfix.normalize(d, "hi")
        self.assertTrue(d["hashtags"])
        self.assertIn("hashtags filled", log)

    def test_an_existing_list_is_left_alone(self):
        d = {"beats": [{"line": "a b c", "shot": "x"}], "hook_text": "a b",
             "hashtags": ["#keep"]}
        flowfix.normalize(d, "hi")
        self.assertEqual(d["hashtags"], ["#keep"])


class RepeatedRejectionStopsRetryingTests(unittest.TestCase):
    """A model that returns the same violation twice will not converge on a third
    attempt, so the next provider is the better bet."""

    def test_same_reason_twice_breaks_out(self):
        calls = []

        def model(*args, **kwargs):
            calls.append(1)
            return '{"beats": [{"line": "x", "shot": "a"}]}'

        lcfg = {"lang": "hi", "brand": "B", "audience": "a",
                "editorial_identity": "e", "style": "s",
                "handle": "@h", "bio_link": "http://x"}
        with mock.patch.object(scripts, "_providers",
                               return_value=[("p", model, "m")]):
            with self.assertRaises(RuntimeError):
                scripts.write_script({"title": "T", "url": "u", "body": "b"},
                                     {"take": "x"}, lcfg, {"channels": {}})
        self.assertLessEqual(len(calls), 2)


class ImageDownloadRetriesOn429Tests(unittest.TestCase):
    """A burst of downloads trips the CDN limit and used to drop the scene to a
    poster. One short wait is enough."""

    def test_429_then_success(self):
        class _Resp:
            def __init__(self, code):
                self.status_code = code

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"http {self.status_code}")

            def iter_content(self, size):
                return [b"data"]

        import pathlib
        import tempfile
        dest = pathlib.Path(tempfile.mkdtemp()) / "x.jpg"
        with mock.patch.object(images.requests, "get",
                               side_effect=[_Resp(429), _Resp(200)]), \
             mock.patch.object(images.time, "sleep"):
            self.assertTrue(images._download("http://x/y.jpg", dest))
        self.assertTrue(dest.exists())


if __name__ == "__main__":
    unittest.main()
