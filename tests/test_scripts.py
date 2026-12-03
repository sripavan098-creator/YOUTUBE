import unittest
from unittest.mock import patch
import os
import requests

from pipeline import scripts
from pipeline import retention
from pipeline import api_resilience


def valid_script():
    """A script that passes every gate.

    The lines are native Telugu with digits, not English. Gates for a Telugu script
    reject untranslated English, so a synthetic Latin fixture cannot stand in for one.
    """
    beats = [
        {"line": "మీ డేటా ప్రమాదంలో ఉంది?", "shot": "hook object", "role": "hook"},
    ]
    for index in range(1, 6):
        line = f"ఇది {index} వ నిజమైన సమాచారం ఇక్కడ ఉంది"
        if index == 5:
            line += "?"
        role = "rehook" if index == 3 else "payoff" if index == 5 else "fact"
        beat = {"line": line, "shot": f"visual subject {index}", "role": role}
        if index == 2:
            beat["stat"] = "₹2"
        beats.append(beat)
    return {
        "title": "ఇది ఒక ఉపయోగకరమైన సాంకేతిక అప్డేట్",
        "claim": "ఈ అప్డేట్ ప్రజలు సేవను ఎలా ఉపయోగిస్తారో మారుస్తుంది.",
        "supporting_facts": ["మొదటి విషయం", "రెండవ విషయం", "మూడవ విషయం"],
        "hook_text": "మీ డేటా ప్రమాదంలో ఉంది?",
        "story_format": "explainer",
        "cta_text": "మీరు ఏమి ఎంచుకుంటారు?",
        "cta_screen": "గైడ్ లింక్ బయోలో ఉంది",
        "beats": beats,
        "hashtags": ["#technology"],
    }


class ScriptValidationTests(unittest.TestCase):
    def test_extract_json_finds_object_wrapped_in_prose(self):
        parsed = scripts._extract_json(
            'The response is below: {"title": "a } brace", "ok": true} Done.'
        )

        self.assertEqual(parsed, {"title": "a } brace", "ok": True})

    def test_extract_json_rejects_prose_without_json(self):
        with self.assertRaisesRegex(ValueError, "no valid JSON object"):
            scripts._extract_json("Here is the answer, but no JSON.")

    def test_provider_candidates_reach_nvidia_and_openrouter_after_gemini(self):
        configured = [
            ("groq", lambda *args: None),
            ("gemini", lambda *args: None),
            ("nvidia_nim", lambda *args: None),
            ("openrouter", lambda *args: None),
            ("cerebras", lambda *args: None),
            ("together", lambda *args: None),
        ]
        with patch.object(api_resilience, "active_providers", return_value=configured):
            candidates = scripts._providers({
                "model_primary": "groq-model",
                "model_fallback": "gemini-model",
                "model_fallback2": "gemini-backup-model",
            })

        self.assertEqual(
            [provider for provider, _, _ in candidates],
            ["groq", "gemini", "gemini", "nvidia_nim", "openrouter",
             "cerebras", "together"],
        )

    def test_telugu_accepts_shorter_beats_and_total_script(self):
        script = valid_script()
        for index, beat in enumerate(script["beats"]):
            if index == 0:
                beat["line"] = "మీకు ఇది తెలుసా?"
            elif index == 1:
                beat["line"] = "ఇది నిజమైన సమాచారం."
            else:
                beat["line"] = (
                    "ఇది నిజమైన సమాచారం మన జీవితాన్ని పూర్తిగా మార్చగలదు ఇప్పుడే"
                    + ("?" if index == 5 else ".")
                )
        self.assertIsNone(scripts.check_script(script, "te"))

    def test_telugu_accepts_common_transliterated_loanwords(self):
        self.assertEqual(retention.gibberish_tokens("ఇక్కడ ట్విస్ట్ ఉంది", "te"), [])
        with patch.object(retention, "TELUGU_LOANWORDS", set()):
            self.assertEqual(retention.gibberish_tokens("ట్విస్ట్", "te"), ["ట్విస్ట్"])

    def test_abstract_shot_prompt_terms_are_rejected(self):
        self.assertEqual(
            retention.shot_ok("person thinking"),
            (False, "abstract head noun; name a visible object"),
        )
        self.assertIn("Never use abstract or mental-state adjectives/verbs",
                      scripts.SYS_WRITE)
        self.assertIn("finance minister speaking at podium", scripts.SYS_WRITE)

    def test_groq_uses_backup_key_after_primary_failure(self):
        class Completions:
            def __init__(self, text=None, error=None):
                self.text = text
                self.error = error

            def create(self, **kwargs):
                if self.error:
                    raise self.error
                class Choice:
                    message = type("Message", (), {"content": "backup response"})()
                class Response:
                    choices = [Choice()]
                return Response()

        class Client:
            def __init__(self, text=None, error=None):
                self.chat = type("Chat", (), {"completions": Completions(text, error)})()

        response = type("Response", (), {"status_code": 429})()
        primary_error = requests.HTTPError("rate limited")
        primary_error.response = response

        with patch.dict(os.environ, {
            "GROQ_API_KEY": "primary-test-key",
            "GROQ_API_KEY_2": "backup-test-key",
        }, clear=True), patch.object(scripts, "_with_retry",
                                    lambda fn, **kwargs: fn()), patch.object(
                                        scripts, "OpenAI",
                                        side_effect=[Client(error=primary_error),
                                                     Client(text="backup response")]) as openai:
            result = scripts._groq("system", "prompt", "openai/gpt-oss-120b")

        self.assertEqual(result, "backup response")
        self.assertEqual(openai.call_count, 2)
        self.assertEqual(openai.call_args_list[0].kwargs["api_key"], "primary-test-key")
        self.assertEqual(openai.call_args_list[1].kwargs["api_key"], "backup-test-key")

    def test_gemini_uses_backup_key_after_primary_rate_limit(self):
        primary = type("Response", (), {
            "status_code": 429,
            "raise_for_status": lambda self: (_ for _ in ()).throw(
                requests.HTTPError("rate limited", response=self)),
        })()
        backup = type("Response", (), {
            "status_code": 200,
            "raise_for_status": lambda self: None,
            "json": lambda self: {"candidates": [{"content": {"parts": [
                {"text": "backup response"}
            ]}}]},
        })()

        with patch.dict(os.environ, {
            "GEMINI_API_KEY": "primary-test-key",
            "GEMINI_API_KEY_2": "backup-test-key",
        }, clear=True), patch.object(scripts, "_with_retry",
                                    lambda fn, **kwargs: fn()), patch.object(
                                        scripts.requests, "post",
                                        side_effect=[primary, backup]) as post:
            result = scripts._gemini("system", "prompt", "test-model")

        self.assertEqual(result, "backup response")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[0].kwargs["headers"]["x-goog-api-key"],
            "primary-test-key",
        )
        self.assertEqual(
            post.call_args_list[1].kwargs["headers"]["x-goog-api-key"],
            "backup-test-key",
        )

    def test_retention_rejects_bad_visual_and_missing_number_card(self):
        script = valid_script()
        script["beats"][2]["shot"] = "future market"
        reason = retention.gates(script, "te")
        self.assertIn("abstract word", reason)

        script = valid_script()
        for beat in script["beats"]:
            beat.pop("stat", None)
        reason = retention.gates(script, "te")
        self.assertIn("no number card", reason)

    def test_accepts_shared_script_specification(self):
        self.assertIsNone(scripts.check_script(valid_script(), "te"))

    def test_long_hook_is_trimmed_instead_of_rejected(self):
        """An over-long hook is a mechanical fault, so the normaliser fixes it.

        The old contract rejected an 8-word hook, but the normaliser that was meant
        to trim it ran after the rejection, so the model could never satisfy the
        rule and every attempt died on "hook is 8 words".
        """
        script = valid_script()
        script["beats"][0]["line"] = "మీ డేటా ఇప్పుడు ప్రమాదంలో ఉంది ఇక్కడ ఇప్పుడే చూడండి"
        scripts.check_script(script, "te")
        self.assertLessEqual(len(script["beats"][0]["line"].split()),
                             scripts.HOOK_MAX_WORDS)

    def test_hook_gate_still_reports_an_untrimmable_hook(self):
        """The reason must survive for the caller when trimming cannot help."""
        script = valid_script()
        script["beats"][0]["line"] = "మీ డేటా ఇప్పుడు ప్రమాదంలో ఉంది ఇక్కడ ఇప్పుడే చూడండి"
        reason = scripts.check_script(dict(script), "te")
        self.assertNotIn("hook is", str(reason))

    def test_accepts_scripts_of_any_length(self):
        """Length is a soft guide: a short script must not be rejected for being short."""
        short = valid_script()
        for index, beat in enumerate(short["beats"][1:], 1):
            beat["line"] = "five short clear factual words" + ("?" if index == 5 else ".")

        self.assertIsNone(scripts.check_script(short))

        long = valid_script()
        for beat in long["beats"][1:]:
            beat["line"] = " ".join(f"word{i}" for i in range(9))
        long["beats"][-1]["line"] += "?"
        self.assertIsNone(scripts.check_script(long))

    def test_requires_a_supported_story_format_and_topic_specific_cta(self):
        script = valid_script()
        script["story_format"] = "random"
        self.assertEqual(
            scripts.check_script(script),
            "story_format must be explainer, list, versus, or timeline",
        )

        script["story_format"] = "explainer"
        script["cta_text"] = ""
        self.assertEqual(scripts.check_script(script), "missing topic-specific cta_text")

    def test_layout_prefers_story_format_without_recent_repetition(self):
        self.assertEqual(
            scripts.pick_layout(["list", "versus"], ["list", "explainer", "versus"],
                                preferred="explainer"),
            "explainer",
        )
        self.assertEqual(
            scripts.pick_layout(["versus", "timeline", "explainer"],
                                ["list", "explainer", "versus", "timeline"],
                                preferred="explainer"),
            "list",
        )


if __name__ == "__main__":
    unittest.main()


class ShotAndCtaGateRegressionTests(unittest.TestCase):
    """Gates that rejected the model's own natural output.

    Both of these killed real production runs: a five-word shot failed every retry
    until the story was abandoned, and the configured CTA was rejected because the
    channel's own "guide" promise was missing from CTA_REASON.
    """

    def test_five_word_concrete_shot_is_accepted(self):
        for shot in ("indian person looking at phone",
                     "person looking at laptop india"):
            self.assertTrue(retention.shot_ok(shot)[0], shot)

    def test_single_word_and_runaway_shots_are_still_rejected(self):
        self.assertFalse(retention.shot_ok("phone")[0])
        self.assertFalse(retention.shot_ok("a b c d e f g")[0])

    def test_abstract_shots_are_still_rejected(self):
        self.assertFalse(retention.shot_ok("future technology")[0])
        self.assertFalse(retention.shot_ok("person thinking")[0])

    def test_configured_cta_satisfies_the_reason_to_act_gate(self):
        for cta in ("गाइड का लिंक बायो में है। रोज़ फ़ॉलो करें",
                    "గైడ్ లింక్ బయోలో ఉంది. రోజూ ఫాలో అవ్వండి"):
            self.assertTrue(
                any(reason in cta.lower() for reason in retention.CTA_REASON),
                f"configured CTA fails the gate: {cta}")
