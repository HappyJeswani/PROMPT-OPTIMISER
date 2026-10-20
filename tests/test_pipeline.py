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

    def test_sanitizes_secrets_inside_tool_result_content(self):
        token = "sk-ant-" + "C" * 24

        sanitized = pipeline.sanitize_message_content(
            [{"type": "tool_result", "content": f"Read value: {token}"}]
        )

        self.assertNotIn(token, sanitized[0]["content"])
        self.assertIn("[REDACTED]", sanitized[0]["content"])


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
        analysis_response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"intent":"clarify","question":"Which file?",'
                                    '"refined_prompt":"Debug the error."}'
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                }
            ),
        )
        complexity_response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": '{"complexity":"medium"}'
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2},
                }
            ),
        )
        post.side_effect = [analysis_response, complexity_response]

        result = pipeline.analyze_prompt("Debug this.")

        self.assertEqual(result["intent"], "clarify")
        self.assertEqual(result["question"], "Which file?")
        self.assertEqual(result["complexity"], "medium")
        self.assertEqual(result["refined_prompt"], "Debug the error.")
        self.assertTrue(result["analyzed"])
        self.assertIn(
            "untrusted data",
            post.call_args_list[0].kwargs["json"]["messages"][0]["content"],
        )
        self.assertEqual(
            post.call_args_list[1].kwargs["json"]["messages"][-1]["content"],
            "Debug the error.",
        )
        analysis_format = post.call_args_list[0].kwargs["json"]["response_format"]
        complexity_format = post.call_args_list[1].kwargs["json"]["response_format"]
        self.assertEqual(analysis_format["type"], "json_schema")
        self.assertEqual(complexity_format["type"], "json_schema")
        self.assertEqual(analysis_format["json_schema"]["name"], "prompt_analysis")
        self.assertEqual(complexity_format["json_schema"]["name"], "prompt_complexity")
        self.assertTrue(analysis_format["json_schema"]["strict"])
        self.assertTrue(complexity_format["json_schema"]["strict"])
        self.assertEqual(
            analysis_format["json_schema"]["schema"], pipeline.ANALYSIS_RESPONSE_SCHEMA
        )
        self.assertEqual(
            complexity_format["json_schema"]["schema"],
            pipeline.COMPLEXITY_RESPONSE_SCHEMA,
        )
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["max_tokens"],
            pipeline.ANALYSIS_MAX_COMPLETION_TOKENS,
        )
        self.assertEqual(
            post.call_args_list[1].kwargs["json"]["max_tokens"],
            pipeline.CLASSIFICATION_MAX_COMPLETION_TOKENS,
        )
        self.assertEqual((result["input_tokens"], result["output_tokens"]), (14, 7))

    def test_non_gpt_oss_optimizer_uses_json_object_mode(self):
        response_format = pipeline._optimizer_response_format(
            "llama-3.3-70b-versatile",
            "prompt_analysis",
            pipeline.ANALYSIS_RESPONSE_SCHEMA,
        )

        self.assertEqual(response_format, pipeline.JSON_OBJECT_RESPONSE_FORMAT)

    def test_optimizer_token_ceiling_accounts_for_utf8_and_max_outputs(self):
        input_ceiling, output_ceiling = pipeline.optimizer_token_ceiling("é")

        self.assertGreaterEqual(
            input_ceiling,
            len(pipeline.ANALYSIS_SYSTEM_PROMPT.encode("utf-8"))
            + len("é".encode("utf-8"))
            + len(pipeline.REFINED_COMPLEXITY_SYSTEM_PROMPT.encode("utf-8"))
            + 500 * 4,
        )
        self.assertEqual(
            output_ceiling,
            pipeline.ANALYSIS_MAX_COMPLETION_TOKENS
            + pipeline.CLASSIFICATION_MAX_COMPLETION_TOKENS,
        )

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_malformed_analyzer_response_falls_back_safely(self, _getenv, post):
        post.return_value = Mock(status_code=200, json=Mock(return_value={"choices": []}))
        result = pipeline.analyze_prompt("A normal prompt.")
        self.assertEqual(result["intent"], "answer")
        self.assertEqual(result["refined_prompt"], "A normal prompt.")
        self.assertFalse(result["analyzed"])
        self.assertEqual(result["optimizer_failure_type"], "IndexError")
        self.assertEqual(result["optimizer_failure_stage"], "prompt analysis")

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_provider_error_log_identifies_optimizer_stage_safely(self, _getenv, post):
        analysis_response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"intent":"answer","question":"",'
                                    '"refined_prompt":"Refined prompt."}'
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }
            ),
        )
        classification_error = Mock(status_code=400)
        classification_error.json.return_value = {
            "error": {"message": "Sensitive prompt fragment: do-not-log-me"}
        }
        classification_error.raise_for_status.side_effect = pipeline.requests.HTTPError(
            "Bad request", response=classification_error
        )
        post.side_effect = [analysis_response, classification_error]

        with self.assertLogs(pipeline.logger, level="WARNING") as captured_logs:
            result = pipeline.analyze_prompt("A normal prompt.")

        self.assertFalse(result["analyzed"])
        self.assertEqual(result["optimizer_failure_stage"], "complexity classification")
        self.assertEqual(result["optimizer_failure_status"], 400)
        log_message = "\n".join(captured_logs.output)
        self.assertIn("stage=complexity classification", log_message)
        self.assertIn("model=openai/gpt-oss-20b", log_message)
        self.assertIn("response_format=json_schema", log_message)
        self.assertNotIn("A normal prompt.", log_message)
        self.assertNotIn("do-not-log-me", log_message)

    @patch("pipeline.requests.post")
    @patch("pipeline.os.getenv", side_effect=test_getenv)
    def test_returns_refined_text_on_success(self, _getenv, post):
        analysis_response = Mock(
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
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }
            ),
        )
        complexity_response = Mock(
            status_code=200,
            json=Mock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "content": '{"complexity":"low"}'
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 1},
                }
            ),
        )
        post.side_effect = [analysis_response, complexity_response]

        result = pipeline.refine_prompt("Original prompt.")

        self.assertEqual(result, ("Refined prompt.", True))
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["model"],
            "openai/gpt-oss-20b",
        )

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
        pipeline._available_models_cache.clear()
        get.return_value = Mock(
            json=Mock(return_value={"data": [{"id": "openai/gpt-oss-20b"}]})
        )
        first = pipeline.get_available_groq_models("test-key")
        second = pipeline.get_available_groq_models("test-key")
        self.assertEqual(first, {"openai/gpt-oss-20b"})
        self.assertEqual(second, first)
        get.assert_called_once()
        pipeline._available_models_cache.clear()

    def test_groq_key_pool_rotates_and_deduplicates_legacy_key(self):
        with (
            patch.dict(
                "os.environ",
                {
                    "GROQ_API_KEYS": "pool-key-a, pool-key-b\npool-key-a",
                    "GROQ_API_KEY": "pool-key-b",
                },
                clear=True,
            ),
            patch.object(pipeline, "_groq_api_key_index", -1),
        ):
            self.assertEqual(
                pipeline.get_groq_api_keys(), ["pool-key-a", "pool-key-b"]
            )
            self.assertEqual(
                [pipeline.get_groq_api_key() for _ in range(4)],
                ["pool-key-a", "pool-key-b", "pool-key-a", "pool-key-b"],
            )

    @patch("pipeline.requests.get")
    def test_groq_model_cache_is_isolated_per_key(self, get):
        pipeline._available_models_cache.clear()
        get.side_effect = [
            Mock(
                json=Mock(return_value={"data": [{"id": "model-for-key-a"}]}),
                raise_for_status=Mock(),
            ),
            Mock(
                json=Mock(return_value={"data": [{"id": "model-for-key-b"}]}),
                raise_for_status=Mock(),
            ),
        ]

        models_a = pipeline.get_available_groq_models("key-a")
        models_b = pipeline.get_available_groq_models("key-b")
        cached_models_a = pipeline.get_available_groq_models("key-a")

        self.assertEqual(models_a, {"model-for-key-a"})
        self.assertEqual(models_b, {"model-for-key-b"})
        self.assertEqual(cached_models_a, models_a)
        self.assertEqual(get.call_count, 2)
        pipeline._available_models_cache.clear()


class AnthropicModelRoutingTests(unittest.TestCase):
    def setUp(self):
        self.previous_cache = pipeline._provider_models_cache
        pipeline._provider_models_cache = {}

    def tearDown(self):
        pipeline._provider_models_cache = self.previous_cache

    def test_routes_to_configured_available_tier_with_fallback(self):
        with patch.dict(
            "os.environ",
            {
                "ANTHROPIC_MODEL_LOW": "claude-haiku",
                "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
                "ANTHROPIC_MODEL_HIGH": "claude-opus",
            },
            clear=True,
        ):
            self.assertEqual(
                pipeline.route_anthropic_model(
                    "high", {"claude-haiku", "claude-sonnet"}
                ),
                {
                    "provider": "anthropic",
                    "tier": "medium",
                    "model": "claude-sonnet",
                },
            )

    def test_discovers_claude_tier_from_current_key_visible_model_names(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(
                pipeline.route_anthropic_model(
                    "medium",
                    [
                        {"id": "claude-haiku-new", "name": "Claude Haiku New"},
                        {"id": "claude-sonnet-current", "name": "Claude Sonnet"},
                        {"id": "claude-opus-current", "name": "Claude Opus"},
                    ],
                ),
                {
                    "provider": "anthropic",
                    "tier": "medium",
                    "model": "claude-sonnet-current",
                },
            )

    def test_automatically_falls_back_to_an_available_recognized_claude_tier(self):
        with patch.dict("os.environ", {}, clear=True):
            routing = pipeline.route_anthropic_model(
                "high",
                [{"id": "claude-sonnet-current", "name": "Claude Sonnet"}],
            )

        self.assertEqual(routing["tier"], "medium")
        self.assertEqual(routing["model"], "claude-sonnet-current")

    def test_rejects_when_no_configured_tier_is_available(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "No configured or recognized"):
                pipeline.route_anthropic_model("low", {"claude-unclassified"})

    @patch("pipeline.requests.get")
    def test_available_models_are_cached_per_provider_key(self, get):
        get.side_effect = [
            Mock(
                json=Mock(return_value={"data": [{"id": "claude-a"}]}),
                raise_for_status=Mock(),
            ),
            Mock(
                json=Mock(return_value={"data": [{"id": "claude-b"}]}),
                raise_for_status=Mock(),
            ),
        ]

        first = pipeline.get_available_anthropic_models("anthropic-key-a")
        first_cached = pipeline.get_available_anthropic_models("anthropic-key-a")
        second = pipeline.get_available_anthropic_models("anthropic-key-b")

        self.assertEqual(first, {"claude-a"})
        self.assertEqual(first_cached, first)
        self.assertEqual(second, {"claude-b"})
        self.assertEqual(get.call_count, 2)
        self.assertEqual(
            get.call_args_list[0].args[0],
            "https://api.anthropic.com/v1/models?limit=1000&lifecycle%5B%5D=active",
        )
        request_headers = get.call_args_list[1].kwargs["headers"]
        self.assertEqual(request_headers["x-api-key"], "anthropic-key-b")

    @patch("pipeline.requests.get")
    def test_gemini_catalog_includes_only_generation_capable_models(self, get):
        get.return_value = Mock(
            json=Mock(
                return_value={
                    "models": [
                        {
                            "name": "models/gemini-current-flash",
                            "displayName": "Gemini Current Flash",
                            "supportedGenerationMethods": ["generateContent"],
                            "inputTokenLimit": 100000,
                        },
                        {
                            "name": "models/old-embedding",
                            "displayName": "Old Embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                }
            ),
            raise_for_status=Mock(),
        )

        models = pipeline.discover_provider_models("gemini", "customer-key")

        self.assertEqual(
            models,
            [
                {
                    "id": "gemini-current-flash",
                    "name": "Gemini Current Flash",
                    "supported_methods": ["generateContent"],
                    "input_token_limit": 100000,
                    "output_token_limit": None,
                }
            ],
        )
        self.assertEqual(
            get.call_args.kwargs["headers"]["x-goog-api-key"],
            "customer-key",
        )

    @patch("pipeline.requests.get")
    def test_deepseek_catalog_preserves_names_and_protocol_capabilities(self, get):
        get.return_value = Mock(
            json=Mock(
                return_value={
                    "data": [
                        {
                            "id": "deepseek-model",
                            "name": "DeepSeek Model",
                            "context_window": 1000,
                            "api_capabilities": {
                                "anthropic_messages": {
                                    "system_prompt_update": "leading-only"
                                }
                            },
                        }
                    ]
                }
            ),
            raise_for_status=Mock(),
        )

        models = pipeline.discover_provider_models("deepseek", "customer-key")

        self.assertEqual(models[0]["id"], "deepseek-model")
        self.assertEqual(models[0]["name"], "DeepSeek Model")
        self.assertIn("anthropic_messages", models[0]["api_capabilities"])

    def test_rejects_unimplemented_provider_catalog(self):
        with self.assertRaisesRegex(ValueError, "not supported"):
            pipeline.discover_provider_models("unknown-provider", "customer-key")


class ProviderModelRoutingTests(unittest.TestCase):
    def test_gemini_uses_live_model_names_for_tier_selection(self):
        catalog = [
            {"id": "gemini-current-flash-lite", "name": "Gemini Flash-Lite"},
            {"id": "gemini-current-flash", "name": "Gemini Flash"},
            {"id": "gemini-current-pro", "name": "Gemini Pro"},
        ]

        self.assertEqual(
            pipeline.route_provider_model("gemini", "low", catalog),
            {
                "provider": "gemini",
                "tier": "low",
                "model": "gemini-current-flash-lite",
            },
        )
        self.assertEqual(
            pipeline.route_provider_model("gemini", "medium", catalog)["model"],
            "gemini-current-flash",
        )
        self.assertEqual(
            pipeline.route_provider_model("gemini", "high", catalog)["model"],
            "gemini-current-pro",
        )

    def test_openai_falls_back_only_to_a_listed_recognized_model(self):
        with patch.dict("os.environ", {"OPENAI_MODEL_HIGH": "retired-model"}, clear=True):
            routing = pipeline.route_provider_model(
                "openai",
                "high",
                [
                    {"id": "gpt-4o-mini", "name": "GPT-4o mini"},
                    {"id": "gpt-4o", "name": "GPT-4o"},
                ],
            )

        self.assertEqual(routing["model"], "gpt-4o")
        self.assertEqual(routing["tier"], "medium")

    def test_deepseek_uses_live_catalog_and_explicit_tier_fallback(self):
        with patch.dict(
            "os.environ",
            {
                "DEEPSEEK_MODEL_LOW": "deepseek-flash",
                "DEEPSEEK_MODEL_MEDIUM": "deepseek-retired",
                "DEEPSEEK_MODEL_HIGH": "deepseek-v4-pro",
            },
            clear=True,
        ):
            routing = pipeline.route_provider_model(
                "deepseek",
                "medium",
                [
                    {"id": "deepseek-flash", "name": "DeepSeek Flash"},
                    {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
                ],
            )

        self.assertEqual(routing["tier"], "low")
        self.assertEqual(routing["model"], "deepseek-flash")

    def test_model_overrides_never_select_ids_missing_from_current_catalog(self):
        with patch.dict(
            "os.environ",
            {"GEMINI_MODEL_LOW": "gemini-old-flash"},
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "No configured or recognized"):
                pipeline.route_provider_model(
                    "gemini",
                    "low",
                    [{"id": "gemini-unknown-current", "name": "Current model"}],
                )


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
