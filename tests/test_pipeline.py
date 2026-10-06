import unittest
from unittest.mock import Mock, patch

import pipeline


def test_getenv(name, default=None):
    if name == "GROQ_API_KEY":
        return "test-provider-key"
    return default


class SecretMaskingTests(unittest.TestCase):
    def test_masks_supported_provider_keys(self):
        cases = (
            ("gsk_" + "A" * 32, "Groq API Key"),
            ("AIzaSy" + "B" * 32, "Gemini API Key"),
            ("sk-ant-" + "C" * 24, "Anthropic API Key"),
            ("user@example.com", "Email Address"),
        )

        for secret, expected_finding in cases:
            with self.subTest(provider=expected_finding):
                masked, findings = pipeline.mask_secrets(f"Credential: {secret}")
                self.assertNotIn(secret, masked)
                self.assertIn("[REDACTED]", masked)
                self.assertIn(expected_finding, findings)

    def test_leaves_ordinary_text_unchanged(self):
        text = "Sort this list by name."
        self.assertEqual(pipeline.mask_secrets(text), (text, []))

    def test_sanitizes_old_history_and_multimodal_text_blocks(self):
        token = "gsk_" + "Q" * 32
        sanitized = pipeline.sanitize_message_content(
            [{"type": "text", "text": f"Old credential {token}"}, {"type": "image"}]
        )
        self.assertNotIn(token, sanitized[0]["text"])
        self.assertIn("[REDACTED]", sanitized[0]["text"])
        self.assertEqual(sanitized[1], {"type": "image"})


class FluffRemovalTests(unittest.TestCase):
    def test_removes_filler_and_reports_removal_count(self):
        cleaned, removals = pipeline.strip_fluff(
            "Hi! Can you please sort this list? Thanks!"
        )
        self.assertEqual(cleaned, "sort this list?")
        self.assertEqual(removals, 3)

    def test_preserves_prompt_without_filler(self):
        text = "Sort this list by its nested key."
        self.assertEqual(pipeline.strip_fluff(text), (text, 0))

    def test_does_not_remove_words_inside_the_request(self):
        text = "Explain the word hello in this programming language."
        self.assertEqual(pipeline.strip_fluff(text), (text, 0))

    def test_recognizes_social_only_messages(self):
        self.assertTrue(pipeline.is_social_only("Good morning!"))
        self.assertFalse(pipeline.is_social_only("How are you today?"))

    def test_recognizes_flirt_only_but_preserves_real_requests(self):
        self.assertTrue(pipeline.is_social_only("You are gorgeous. Are you single?"))
        self.assertFalse(
            pipeline.is_social_only("You are gorgeous. Can you explain this Python error?")
        )


class PromptRefinementTests(unittest.TestCase):
    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_analyzes_intent_complexity_and_refined_prompt(self, _getenv, post):
        response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"intent":"clarify","question":"Which file?",'
                                    '"complexity":"medium","refined_prompt":"Debug the error."}'
                                )
                            }
                        }
                    ]
                }
            ),
        )
        post.return_value = response

        result = pipeline.analyze_prompt("Debug this.")

        self.assertEqual(result["intent"], "clarify")
        self.assertEqual(result["question"], "Which file?")
        self.assertEqual(result["complexity"], "medium")
        self.assertEqual(result["refined_prompt"], "Debug the error.")
        self.assertTrue(result["analyzed"])
        self.assertIn("untrusted data", post.call_args.kwargs["json"]["messages"][0]["content"])

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_malformed_analyzer_response_falls_back_safely(self, _getenv, post):
        post.return_value = Mock(status_code=200, json=Mock(return_value={"choices": []}))
        result = pipeline.analyze_prompt("A normal prompt.")
        self.assertEqual(result["intent"], "answer")
        self.assertEqual(result["refined_prompt"], "A normal prompt.")
        self.assertFalse(result["analyzed"])

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_returns_refined_text_on_success(self, _getenv, post):
        response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"intent":"answer","question":"","complexity":"low",'
                                    '"refined_prompt":"Refined prompt."}'
                                )
                            }
                        }
                    ]
                }
            ),
        )
        post.return_value = response

        result = pipeline.refine_prompt("Original prompt.")

        self.assertEqual(result, ("Refined prompt.", True))
        self.assertEqual(post.call_args.kwargs["json"]["model"], "openai/gpt-oss-20b")

    @patch("pipeline.requests.post", side_effect=pipeline.requests.RequestException)
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_falls_back_to_original_text_when_provider_fails(self, _getenv, _post):
        self.assertEqual(pipeline.refine_prompt("Original prompt."), ("Original prompt.", False))

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", return_value=None)
    def test_skips_provider_when_key_is_not_configured(self, _getenv, post):
        self.assertEqual(pipeline.refine_prompt("Original prompt."), ("Original prompt.", False))
        post.assert_not_called()


class ModelRoutingTests(unittest.TestCase):
    def test_routes_below_complexity_threshold_to_small_model(self):
        text = " ".join(["word"] * (pipeline.WORD_COUNT_THRESHOLD - 1))
        self.assertEqual(
            pipeline.route_model(text),
            {"provider": "groq", "tier": "low", "model": "openai/gpt-oss-20b"},
        )

    def test_routes_at_complexity_threshold_to_large_model(self):
        self.assertEqual(
            pipeline.route_model("task", "high"),
            {"provider": "groq", "tier": "high", "model": "openai/gpt-oss-120b"},
        )

    def test_routes_medium_requests_to_medium_model(self):
        self.assertEqual(
            pipeline.route_model("task", "medium"),
            {"provider": "groq", "tier": "medium", "model": "qwen/qwen3.8-27b"},
        )

    def test_selects_lower_tier_when_preferred_model_is_unavailable(self):
        self.assertEqual(
            pipeline.route_model("task", "high", {"openai/gpt-oss-20b"}),
            {"provider": "groq", "tier": "low", "model": "openai/gpt-oss-20b"},
        )

    def test_errors_if_no_configured_tier_is_available(self):
        with self.assertRaises(ValueError):
            pipeline.route_model("task", "high", {"unavailable-model"})

    @patch("pipeline.requests.get")
    def test_fetches_and_caches_models_visible_to_groq_key(self, get):
        pipeline._available_models_cache = None
        get.return_value = Mock(
            json=Mock(return_value={"data": [{"id": "openai/gpt-oss-20b"}]})
        )
        first = pipeline.get_available_groq_models("test-key")
        second = pipeline.get_available_groq_models("test-key")
        self.assertEqual(first, {"openai/gpt-oss-20b"})
        self.assertEqual(second, first)
        get.assert_called_once()
        pipeline._available_models_cache = None


class AmbiguityGuardrailTests(unittest.TestCase):
    def test_blocks_vague_command_without_target(self):
        result = pipeline.check_ambiguity("Please fix this.")
        self.assertIsNotNone(result)
        self.assertEqual(result["stop_reason"], "guardrail_triggered")
        self.assertEqual(result["usage"]["input_tokens"], 0)

    def test_allows_vague_command_with_file_context(self):
        self.assertIsNone(pipeline.check_ambiguity("Fix this bug in server.py."))

    def test_allows_specific_request(self):
        self.assertIsNone(pipeline.check_ambiguity("Sort this list by its name field."))


if __name__ == "__main__":
    unittest.main()
