import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import hmac
import json
from unittest.mock import patch

from fastapi.testclient import TestClient
import requests
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from models import (
    Base,
    GatewayAPIKey,
    GatewayChargeEstimate,
    GatewayRateLimitBucket,
    GatewayOptimizerBypassEvent,
    GatewayUsageEvent,
    GatewayWallet,
    GatewayWalletReservation,
    GatewayWalletTransaction,
    FirebaseAccount,
    GatewayFeedback,
    GatewayAccountWallet,
    GatewayEnterpriseEntitlement,
    GatewayEnterprisePlanPurchase,
    GatewayPaddleTopUp,
    GroqOptimizerMonthlyBudget,
    User,
    hash_api_key,
)


class FakeUpstreamResponse:
    status_code = 200
    headers = {}

    @staticmethod
    def json():
        return {
            "id": "test-completion",
            "choices": [{"message": {"content": "Sorted."}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }


class FakeAnthropicUpstreamResponse:
    status_code = 200
    headers = {}

    @staticmethod
    def json():
        return {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku",
            "content": [{"type": "text", "text": "Tests catch regressions."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 20},
        }


class FakeAsyncClient:
    captured_request = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, url, headers, json):
        type(self).captured_request = {
            "url": url,
            "headers": headers,
            "payload": json,
        }
        return FakeUpstreamResponse()


class FakeAnthropicAsyncClient(FakeAsyncClient):
    async def post(self, url, headers, json):
        type(self).captured_request = {
            "url": url,
            "headers": headers,
            "payload": json,
        }
        return FakeAnthropicUpstreamResponse()


class FakeAnthropicStreamingResponse:
    status_code = 200
    headers = {}
    text = ""

    async def aread(self):
        return b""

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":80}}}\n\n'
        )
        yield (
            b'event: message_delta\n'
            b'data: {"type":"message_delta","usage":{"output_tokens":9}}\n\n'
            b'event: message_stop\n'
            b'data: {"type":"message_stop"}\n\n'
        )


class FakeAnthropicStreamingIncompleteResponse:
    status_code = 200
    headers = {}

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":80}}}\n\n'
        )


class FakeAnthropicStreamingErrorResponse:
    status_code = 200
    headers = {}

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'event: error\n'
            b'data: {"type":"error","error":{"type":"permission_error","message":"403 Blocked"}}\n\n'
        )


class FakeAnthropicStreamingInterruptedResponse:
    status_code = 200
    headers = {}

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'event: message_start\n'
            b'data: {"type":"message_start"}\n\n'
        )
        raise main.httpx.ReadError("connection reset")


class FakeStreamingHTTPErrorResponse:
    status_code = 429
    headers = {
        "content-type": "application/json",
        "retry-after": "11",
        "request-id": "upstream-request-123",
        "set-cookie": "must-not-be-forwarded",
    }
    content = b'{"error":{"message":"Sensitive provider error details"}}'

    async def aread(self):
        return self.content

    async def aclose(self):
        return None


class FakeAnthropicStreamingClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def aclose(self):
        return None

    def build_request(self, method, url, headers, json):
        return {"method": method, "url": url, "headers": headers, "payload": json}

    async def send(self, _request, stream=False):
        return FakeAnthropicStreamingResponse()


class FakeAnthropicTextStreamingResponse:
    status_code = 200
    headers = {"content-type": "text/event-stream"}

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":80}}}\n\n'
        )
        yield (
            b'event: content_block_start\n'
            b'data: {"type":"content_block_start","index":0,'
            b'"content_block":{"type":"text","text":""}}\n\n'
        )
        yield (
            b'event: content_block_delta\n'
            b'data: {"type":"content_block_delta","index":0,'
            b'"delta":{"type":"text_delta","text":"Answer."}}\n\n'
        )
        yield (
            b'event: content_block_stop\n'
            b'data: {"type":"content_block_stop","index":0}\n\n'
        )
        yield (
            b'event: message_delta\n'
            b'data: {"type":"message_delta","usage":{"output_tokens":9}}\n\n'
        )
        yield b'event: message_stop\ndata: {"type":"message_stop"}\n\n'


class FakeAnthropicTextStreamingClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeAnthropicTextStreamingResponse()


class FakeOpenAIStreamingResponse:
    status_code = 200
    headers = {"content-type": "text/event-stream"}

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        yield (
            b'data: {"id":"stream-test","object":"chat.completion.chunk",'
            b'"created":1,"model":"gemini-test","choices":[{"index":0,'
            b'"delta":{"role":"assistant"},"finish_reason":null}]}\n\n'
        )
        yield (
            b'data: {"id":"stream-test","object":"chat.completion.chunk",'
            b'"created":1,"model":"gemini-test","choices":[{"index":0,'
            b'"delta":{"content":"Answer."},"finish_reason":null}]}\n\n'
        )
        yield (
            b'data: {"id":"stream-test","object":"chat.completion.chunk",'
            b'"created":1,"model":"gemini-test","choices":[],'
            b'"usage":{"prompt_tokens":30,"completion_tokens":4}}\n\n'
        )
        yield b"data: [DONE]\n\n"


class FakeOpenAIStreamingClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeOpenAIStreamingResponse()


class FakeAnthropicStreamingErrorClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeAnthropicStreamingErrorResponse()


class FakeAnthropicStreamingIncompleteClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeAnthropicStreamingIncompleteResponse()


class FakeAnthropicStreamingInterruptedClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeAnthropicStreamingInterruptedResponse()


class FakeStreamingHTTPErrorClient(FakeAnthropicStreamingClient):
    async def send(self, _request, stream=False):
        return FakeStreamingHTTPErrorResponse()


class RequestTelemetryTests(unittest.TestCase):
    def test_request_id_and_body_free_request_log(self):
        client = TestClient(main.app)
        private_prompt = "private-meeting-prompt-marker"

        with self.assertLogs(main.logger, level="INFO") as captured:
            response = client.post(
                "/v1/messages",
                json={
                    "messages": [
                        {"role": "user", "content": private_prompt}
                    ]
                },
            )

        self.assertEqual(response.status_code, 401, response.text)
        request_id = response.headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        log_output = "\n".join(captured.output)
        self.assertIn(request_id, log_output)
        self.assertIn("status_code=401", log_output)
        self.assertIn("duration_ms=", log_output)
        self.assertNotIn(private_prompt, log_output)


class GatewayIntegrationTests(unittest.TestCase):
    def setUp(self):
        FakeAsyncClient.captured_request = None
        main.app.dependency_overrides[main.verify_api_key] = lambda: {
            "client_id": 1,
            "key_name": "test",
        }
        self.client = TestClient(main.app)
        self.record_usage_patch = patch.object(main, "record_usage")
        self.record_usage_mock = self.record_usage_patch.start()
        self.addCleanup(self.record_usage_patch.stop)
        self.optimizer_bypass_patch = patch.object(main, "record_optimizer_bypass")
        self.optimizer_bypass_mock = self.optimizer_bypass_patch.start()
        self.addCleanup(self.optimizer_bypass_patch.stop)
        self.wallet_reserve_patch = patch.object(
            main, "reserve_wallet_charge", return_value="test-reservation"
        )
        self.wallet_reserve_mock = self.wallet_reserve_patch.start()
        self.addCleanup(self.wallet_reserve_patch.stop)
        self.funded_patch = patch.object(
            main, "account_has_spendable_balance", return_value=True
        )
        self.funded_patch.start()
        self.addCleanup(self.funded_patch.stop)
        self.optimizer_reserve_patch = patch.object(
            main,
            "reserve_optimizer_budget",
            return_value=(
                datetime(2026, 1, 1),
                100,
                Decimal("1"),
                Decimal("2"),
            ),
        )
        self.optimizer_reserve_patch.start()
        self.addCleanup(self.optimizer_reserve_patch.stop)
        self.optimizer_settle_patch = patch.object(
            main, "settle_optimizer_budget"
        )
        self.optimizer_settle_patch.start()
        self.addCleanup(self.optimizer_settle_patch.stop)
        self.addCleanup(main.app.dependency_overrides.clear)

    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Sort this list. Credential: [REDACTED]",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "get_available_groq_models",
        return_value={"openai/gpt-oss-20b", "openai/gpt-oss-120b"},
    )
    @patch.object(main, "get_groq_api_key", return_value="test-provider-key")
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_post_runs_pipeline_and_sends_sanitized_prompt_upstream(
        self, _groq_api_key, _available_models, _analysis
    ):
        secret = "gsk_" + "Z" * 32
        response = self.client.post(
            "/v1/messages",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": f"Hi! Sort this list. Credential: {secret}",
                    }
                ]
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], "test-completion")
        self.assertEqual(response.headers["x-gateway-billing-status"], "charged")
        self.assertEqual(
            response.headers["x-gateway-optimizer-input-tokens"], "4"
        )
        self.assertEqual(
            response.headers["x-gateway-optimizer-output-tokens"], "2"
        )
        sent = FakeAsyncClient.captured_request
        self.assertIsNotNone(sent)
        self.assertEqual(sent["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent["headers"]["Authorization"], "Bearer test-provider-key")
        self.assertEqual(sent["payload"]["model"], "openai/gpt-oss-20b")
        self.assertEqual(sent["payload"]["max_tokens"], 8192)
        sent_text = sent["payload"]["messages"][-1]["content"]
        self.assertNotIn(secret, sent_text)
        self.assertIn("[REDACTED]", sent_text)
        self.assertFalse(sent_text.startswith("Hi"))
        self.record_usage_mock.assert_called_once_with(
            1,
            "completed",
            200,
            "openai/gpt-oss-20b",
            "low",
            104,
            22,
            provider_input_tokens=100,
            provider_output_tokens=20,
            wallet_reservation_id="test-reservation",
        )

    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Please answer.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "get_available_groq_models",
        return_value={"openai/gpt-oss-20b"},
    )
    @patch.object(main, "get_groq_api_key", return_value="test-provider-key")
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_insufficient_wallet_blocks_final_provider_call(
        self, _groq_api_key, _available_models, _analysis
    ):
        self.wallet_reserve_mock.return_value = None
        response = self.client.post(
            "/v1/messages",
            json={"messages": [{"role": "user", "content": "Please answer."}]},
        )

        self.assertEqual(response.status_code, 402)
        self.assertIn("Insufficient prepaid", response.json()["detail"])
        self.assertIsNone(FakeAsyncClient.captured_request)

    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "clarify",
            "question": "What should I fix?",
            "complexity": "low",
            "refined_prompt": "Please fix this.",
            "analyzed": True,
        },
    )
    @patch.object(main, "get_groq_api_key", return_value="test-provider-key")
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_ambiguity_guardrail_stops_before_upstream_call(
        self, _groq_api_key, _analysis
    ):
        response = self.client.post(
            "/v1/messages",
            json={"messages": [{"role": "user", "content": "Please fix this."}]},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["stop_reason"], "guardrail_triggered")
        self.assertIsNone(FakeAsyncClient.captured_request)

    @patch.object(main, "analyze_prompt")
    def test_social_only_message_does_not_call_llm_or_final_provider(self, analyze):
        response = self.client.post(
            "/v1/messages",
            json={"messages": [{"role": "user", "content": "Good morning!"}]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["model"], "gateway")
        analyze.assert_not_called()
        self.assertIsNone(FakeAsyncClient.captured_request)

    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Please answer.",
            "analyzed": False,
        },
    )
    def test_messages_request_falls_back_when_prompt_analysis_fails(self, _analysis):
        with (
            patch.object(
                main,
                "discover_provider_models",
                return_value={"claude-test"},
            ),
            patch.object(
                main,
                "route_anthropic_model",
                return_value={
                    "provider": "anthropic",
                    "model": "claude-test",
                    "tier": "low",
                },
            ),
            patch.object(main.httpx, "AsyncClient", FakeAnthropicAsyncClient),
        ):
            response = self.client.post(
                "/v1/messages",
                headers={
                    "x-provider": "anthropic",
                    "x-provider-api-key": "test-provider-key",
                },
                json={"messages": [{"role": "user", "content": "Please answer."}]},
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-gateway-optimizer-status"], "bypassed")
        self.assertIn(
            main.OPTIMIZER_BYPASS_NOTICE,
            response.json()["content"][0]["text"],
        )
        self.assertEqual(
            FakeAnthropicAsyncClient.captured_request["payload"]["messages"][0][
                "content"
            ],
            "Please answer.",
        )
        self.optimizer_bypass_mock.assert_called_once()

    def test_optimizer_budget_configuration_failure_uses_fallback(self):
        with (
            patch.object(
                main,
                "reserve_optimizer_budget",
                side_effect=main.OptimizerBudgetConfigurationError("invalid"),
            ),
            patch.object(
                main, "discover_provider_models", return_value={"gemini-test"}
            ),
            patch.object(
                main,
                "route_provider_model",
                return_value={"model": "gemini-test", "tier": "low"},
            ),
            patch.object(main.httpx, "AsyncClient", FakeAsyncClient),
            patch.object(main, "analyze_prompt") as analyze,
        ):
            response = self.client.post(
                "/v1/chat/completions",
                headers={
                    "x-provider": "gemini",
                    "x-provider-api-key": "test-provider-key",
                },
                json={
                    "messages": [{"role": "user", "content": "Please answer."}]
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-gateway-optimizer-status"], "bypassed")
        self.assertEqual(
            self.optimizer_bypass_mock.call_args.args[1][
                "optimizer_failure_type"
            ],
            "OptimizerBudgetConfigurationError",
        )
        analyze.assert_not_called()

    def test_optimizer_bypass_does_not_change_structured_or_tool_outputs(self):
        openai_json = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": '{"ok":true}'},
                }
            ]
        }
        main._add_openai_optimizer_notice(openai_json)
        self.assertEqual(
            openai_json["choices"][0]["message"]["content"],
            '{"ok":true}',
        )
        self.assertFalse(
            main._openai_notice_allowed(
                {"response_format": {"type": "json_object"}}
            )
        )

        openai_tool = {
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{"id": "call-1"}],
                    },
                }
            ]
        }
        main._add_openai_optimizer_notice(openai_tool)
        self.assertIsNone(openai_tool["choices"][0]["message"]["content"])

        anthropic_json = {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '{"ok":true}'}],
        }
        main._add_anthropic_optimizer_notice(anthropic_json)
        self.assertEqual(anthropic_json["content"][0]["text"], '{"ok":true}')
        self.assertFalse(
            main._anthropic_notice_allowed(
                {"output_config": {"format": {"type": "json"}}}
            )
        )
        self.assertFalse(
            main._anthropic_notice_allowed({"tools": [{"name": "search"}]})
        )
        anthropic_tool = {
            "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "id": "tool-1", "name": "search"}],
        }
        main._add_anthropic_optimizer_notice(anthropic_tool)
        self.assertEqual(
            anthropic_tool["content"][0]["type"],
            "tool_use",
        )

    def test_openai_compatible_stream_shows_bypass_notice_for_plain_text(self):
        fallback = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Please answer.",
            "analyzed": False,
            "optimizer_failure_type": "HTTPError",
            "optimizer_failure_stage": "prompt analysis",
            "optimizer_failure_status": 503,
        }
        with (
            patch.object(main, "analyze_prompt", return_value=fallback),
            patch.object(
                main, "discover_provider_models", return_value={"gemini-test"}
            ),
            patch.object(
                main,
                "route_provider_model",
                return_value={"model": "gemini-test", "tier": "low"},
            ),
            patch.object(main.httpx, "AsyncClient", FakeOpenAIStreamingClient),
        ):
            response = self.client.post(
                "/v1/chat/completions",
                headers={
                    "x-provider": "gemini",
                    "x-provider-api-key": "test-provider-key",
                },
                json={
                    "messages": [{"role": "user", "content": "Please answer."}],
                    "stream": True,
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-gateway-optimizer-status"], "bypassed")
        self.assertIn(main.OPTIMIZER_BYPASS_NOTICE, response.text)
        self.assertIn("Answer.", response.text)

    def test_anthropic_stream_adds_bypass_notice_as_separate_text_block(self):
        fallback = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Please answer.",
            "analyzed": False,
            "optimizer_failure_type": "HTTPError",
            "optimizer_failure_stage": "complexity classification",
            "optimizer_failure_status": 400,
        }
        with (
            patch.object(main, "analyze_prompt", return_value=fallback),
            patch.object(
                main, "discover_provider_models", return_value={"claude-test"}
            ),
            patch.object(
                main,
                "route_anthropic_model",
                return_value={
                    "provider": "anthropic",
                    "model": "claude-test",
                    "tier": "low",
                },
            ),
            patch.object(main.httpx, "AsyncClient", FakeAnthropicTextStreamingClient),
        ):
            response = self.client.post(
                "/v1/messages",
                headers={
                    "x-provider": "anthropic",
                    "x-provider-api-key": "test-provider-key",
                },
                json={
                    "messages": [{"role": "user", "content": "Please answer."}],
                    "stream": True,
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-gateway-optimizer-status"], "bypassed")
        events = [
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        warning_event = next(
            event
            for event in events
            if event.get("type") == "content_block_delta"
            and main.OPTIMIZER_BYPASS_NOTICE in event.get("delta", {}).get("text", "")
        )
        self.assertEqual(warning_event["index"], 1)
        self.assertIn("Answer.", response.text)

    def test_rejects_request_without_messages(self):
        response = self.client.post("/v1/messages", json={"messages": []})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "No messages provided")

    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "medium",
            "refined_prompt": "Explain the current feature.",
            "analyzed": True,
            "input_tokens": 12,
            "output_tokens": 5,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "gemini-3.8-flash", "name": "Gemini Flash"},
            {"id": "gemini-3.8-flash-lite", "name": "Gemini Flash-Lite"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_gemini_openai_compatible_request_refines_then_routes_to_live_model(
        self, discover, analyze
    ):
        discover.side_effect = lambda provider, _key: (
            analyze.assert_called_once(),
            [
                {"id": "gemini-3.8-flash", "name": "Gemini Flash"},
                {"id": "gemini-3.8-flash-lite", "name": "Gemini Flash-Lite"},
            ],
        )[1]
        response = self.client.post(
            "/v1/chat/completions",
            headers={
                "x-provider": "gemini",
                "x-provider-api-key": "customer-gemini-key",
            },
            json={
                "model": "retired-model-id",
                "messages": [
                    {"role": "user", "content": "Explain the current feature."}
                ],
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        sent = FakeAsyncClient.captured_request
        self.assertEqual(
            sent["url"],
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(
            sent["headers"]["Authorization"],
            "Bearer customer-gemini-key",
        )
        self.assertEqual(sent["payload"]["model"], "gemini-3.8-flash")
        self.assertNotEqual(sent["payload"]["model"], "retired-model-id")
        self.assertEqual(
            sent["payload"]["messages"][-1]["content"],
            "Explain the current feature.",
        )
        discover.assert_called_once_with("gemini", "customer-gemini-key")
        analyze.assert_called_once_with("Explain the current feature.")
        self.record_usage_mock.assert_called_once_with(
            1,
            "completed",
            200,
            "gemini/gemini-3.8-flash",
            "medium",
            112,
            25,
            provider_input_tokens=100,
            provider_output_tokens=20,
            wallet_reservation_id="test-reservation",
        )

    def test_openai_compatible_providers_use_their_own_live_catalog_and_endpoint(self):
        providers = (
            (
                "openai",
                "gpt-4o-mini",
                "https://api.openai.com/v1/chat/completions",
            ),
            (
                "deepseek",
                "deepseek-flash",
                "https://api.deepseek.com/chat/completions",
            ),
            (
                "groq",
                "openai/gpt-oss-20b",
                "https://api.groq.com/openai/v1/chat/completions",
            ),
        )
        analysis = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Give a short answer.",
            "analyzed": True,
            "input_tokens": 1,
            "output_tokens": 1,
        }

        for provider, model_id, expected_endpoint in providers:
            with self.subTest(provider=provider):
                FakeAsyncClient.captured_request = None
                with (
                    patch.object(main, "analyze_prompt", return_value=analysis),
                    patch.object(
                        main,
                        "discover_provider_models",
                        return_value=[{"id": model_id, "name": model_id}],
                    ) as discover,
                    patch.object(main.httpx, "AsyncClient", FakeAsyncClient),
                ):
                    response = self.client.post(
                        "/v1/chat/completions",
                        headers={
                            "x-provider": provider,
                            "x-provider-api-key": f"customer-{provider}-key",
                        },
                        json={
                            "model": "client-selected-stale-model",
                            "messages": [
                                {"role": "user", "content": "Give a short answer."}
                            ],
                        },
                    )

                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(FakeAsyncClient.captured_request["url"], expected_endpoint)
                self.assertEqual(
                    FakeAsyncClient.captured_request["payload"]["model"],
                    model_id,
                )
                discover.assert_called_once_with(
                    provider, f"customer-{provider}-key"
                )

    def test_openai_compatible_stream_preserves_upstream_error_status_and_retry_headers(self):
        analysis = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Give a short answer.",
            "analyzed": True,
            "input_tokens": 1,
            "output_tokens": 1,
        }
        with (
            patch.object(main, "analyze_prompt", return_value=analysis),
            patch.object(
                main,
                "discover_provider_models",
                return_value=[{"id": "gpt-4o-mini", "name": "gpt-4o-mini"}],
            ),
            patch.object(
                main.httpx, "AsyncClient", FakeStreamingHTTPErrorClient
            ),
        ):
            response = self.client.post(
                "/v1/chat/completions",
                headers={
                    "x-provider": "openai",
                    "x-provider-api-key": "customer-openai-key",
                },
                json={
                    "stream": True,
                    "messages": [
                        {"role": "user", "content": "Give a short answer."}
                    ],
                },
            )

        self.assertEqual(response.status_code, 429, response.text)
        self.assertEqual(response.headers["retry-after"], "11")
        self.assertEqual(response.headers["request-id"], "upstream-request-123")
        self.assertNotIn("set-cookie", response.headers)
        self.assertIn("Sensitive provider error details", response.text)
        self.assertEqual(
            self.record_usage_mock.call_args.args[1:3], ("failed", 429)
        )
        self.assertEqual(
            self.record_usage_mock.call_args.kwargs["wallet_reservation_id"],
            "test-reservation",
        )

    def test_openai_compatible_endpoint_rejects_anthropic_provider(self):
        response = self.client.post(
            "/v1/chat/completions",
            headers={
                "x-provider": "anthropic",
                "x-provider-api-key": "customer-anthropic-key",
            },
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("/v1/messages", response.json()["detail"])

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicAsyncClient)
    def test_anthropic_byok_preserves_native_messages_protocol(
        self, _available_models, _analysis
    ):
        response = self.client.post(
            "/v1/messages",
            headers={
                "x-provider": "anthropic",
                "x-provider-api-key": "customer-anthropic-key",
            },
            json={
                "model": "claude-user-requested-model",
                "max_tokens": 333,
                "system": "Use concise language.",
                "messages": [
                    {"role": "user", "content": "Explain why tests are useful."}
                ],
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["type"], "message")
        sent = FakeAnthropicAsyncClient.captured_request
        self.assertEqual(sent["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(sent["headers"]["x-api-key"], "customer-anthropic-key")
        self.assertNotIn("Authorization", sent["headers"])
        self.assertEqual(sent["payload"]["model"], "claude-haiku")
        self.assertEqual(sent["payload"]["max_tokens"], 333)
        self.assertIn("Use concise language.", sent["payload"]["system"])
        self.assertEqual(sent["payload"]["messages"][0]["role"], "user")
        self.assertFalse(
            any(message.get("role") == "system" for message in sent["payload"]["messages"])
        )
        self.record_usage_mock.assert_called_once_with(
            1,
            "completed",
            200,
            "claude-haiku",
            "low",
            104,
            22,
            provider_input_tokens=100,
            provider_output_tokens=20,
            wallet_reservation_id="test-reservation",
        )

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Read the file and report its first package.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicAsyncClient)
    def test_anthropic_tool_result_continuation_reaches_upstream(
        self, _available_models, analyze
    ):
        tool_result_secret = "sk-ant-" + "C" * 24
        response = self.client.post(
            "/v1/messages",
            headers={
                "x-provider": "anthropic",
                "x-provider-api-key": "customer-anthropic-key",
            },
            json={
                "model": "claude-user-requested-model",
                "max_tokens": 333,
                "tools": [
                    {
                        "name": "Read",
                        "description": "Read a file.",
                        "input_schema": {"type": "object"},
                    }
                ],
                "messages": [
                    {
                        "role": "user",
                        "content": "Read lines 1-3 of requirements.txt and identify the first package.",
                    },
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "toolu_read_1",
                                "name": "Read",
                                "input": {"file_path": "requirements.txt"},
                            }
                        ],
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "toolu_read_1",
                                "content": f"1: package {tool_result_secret}",
                            }
                        ],
                    },
                ],
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        analyze.assert_called_once_with(
            "Read lines 1-3 of requirements.txt and identify the first package."
        )
        sent = FakeAnthropicAsyncClient.captured_request["payload"]
        self.assertEqual(
            sent["messages"][0]["content"],
            "Read the file and report its first package.",
        )
        self.assertEqual(
            sent["messages"][1]["content"][0]["type"],
            "tool_use",
        )
        tool_result = sent["messages"][2]["content"][0]
        self.assertEqual(tool_result["type"], "tool_result")
        self.assertIn("[REDACTED]", tool_result["content"])
        self.assertNotIn(tool_result_secret, tool_result["content"])
        self.assertEqual(sent["tools"][0]["name"], "Read")

    def test_rejects_unimplemented_byok_provider_explicitly(self):
        response = self.client.post(
            "/v1/messages",
            headers={
                "x-provider": "gemini",
                "x-provider-api-key": "customer-gemini-key",
            },
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("anthropic only", response.json()["detail"])
        self.assertIsNone(FakeAsyncClient.captured_request)

    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "gemini-flash-current", "name": "Gemini Flash Current"}
        ],
    )
    def test_model_catalog_requires_gateway_auth_and_returns_discovered_models(
        self, discover
    ):
        response = self.client.get(
            "/v1/models?provider=gemini",
            headers={"x-provider-api-key": "customer-gemini-key"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["provider"], "gemini")
        self.assertEqual(
            response.json()["data"],
            [
                {
                    "id": "gemini-flash-current",
                    "name": "Gemini Flash Current",
                    "object": "model",
                }
            ],
        )
        self.assertNotIn("customer-gemini-key", response.text)
        discover.assert_called_once_with("gemini", "customer-gemini-key")

    def test_model_catalog_requires_provider_key(self):
        response = self.client.get("/v1/models?provider=anthropic")

        self.assertEqual(response.status_code, 400)
        self.assertIn("x-provider-api-key", response.json()["detail"])

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicStreamingClient)
    def test_anthropic_stream_records_provider_reported_usage(
        self, _available_models, _analysis
    ):
        response = self.client.post(
            "/v1/messages",
            headers={
                "x-provider": "anthropic",
                "x-provider-api-key": "customer-anthropic-key",
            },
            json={
                "stream": True,
                "model": "claude-user-requested-model",
                "max_tokens": 333,
                "messages": [
                    {"role": "user", "content": "Explain why tests are useful."}
                ],
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertIn('"input_tokens":80', response.text)
        self.record_usage_mock.assert_called_once_with(
            1,
            "completed",
            200,
            "claude-haiku",
            "low",
            84,
            11,
            provider_input_tokens=80,
            provider_output_tokens=9,
            wallet_reservation_id="test-reservation",
        )

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicStreamingErrorClient)
    def test_anthropic_stream_logs_error_event_and_marks_request_failed(
        self, _available_models, _analysis
    ):
        with self.assertLogs(main.logger, level="WARNING") as captured_logs:
            response = self.client.post(
                "/v1/messages",
                headers={
                    "x-provider": "anthropic",
                    "x-provider-api-key": "customer-anthropic-key",
                },
                json={
                    "stream": True,
                    "model": "claude-user-requested-model",
                    "max_tokens": 333,
                    "messages": [
                        {"role": "user", "content": "Explain why tests are useful."}
                    ],
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("403 Blocked", response.text)
        log_message = "\n".join(captured_logs.output)
        self.assertIn(
            "Upstream anthropic streaming error event (type=permission_error)",
            log_message,
        )
        self.assertNotIn("403 Blocked", log_message)
        self.assertEqual(self.record_usage_mock.call_args.args[1:3], ("failed", 502))

    def test_anthropic_stream_preserves_upstream_error_status_and_retry_headers(self):
        analysis = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        }
        with (
            patch.dict(
                "os.environ",
                {
                    "ANTHROPIC_MODEL_LOW": "claude-haiku",
                    "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
                    "ANTHROPIC_MODEL_HIGH": "claude-opus",
                },
                clear=True,
            ),
            patch.object(main, "analyze_prompt", return_value=analysis),
            patch.object(
                main,
                "discover_provider_models",
                return_value=[
                    {"id": "claude-haiku", "name": "Claude Haiku"},
                    {"id": "claude-sonnet", "name": "Claude Sonnet"},
                    {"id": "claude-opus", "name": "Claude Opus"},
                ],
            ),
            patch.object(
                main.httpx, "AsyncClient", FakeStreamingHTTPErrorClient
            ),
        ):
            with self.assertLogs(main.logger, level="WARNING") as captured_logs:
                response = self.client.post(
                    "/v1/messages",
                    headers={
                        "x-provider": "anthropic",
                        "x-provider-api-key": "customer-anthropic-key",
                    },
                    json={
                        "stream": True,
                        "messages": [
                            {
                                "role": "user",
                                "content": "Explain why tests are useful.",
                            }
                        ],
                    },
                )

        self.assertEqual(response.status_code, 429, response.text)
        self.assertEqual(response.headers["retry-after"], "11")
        self.assertEqual(response.headers["request-id"], "upstream-request-123")
        self.assertNotIn("set-cookie", response.headers)
        self.assertIn("Sensitive provider error details", response.text)
        self.assertNotIn(
            "Sensitive provider error details", "\n".join(captured_logs.output)
        )
        self.assertEqual(
            self.record_usage_mock.call_args.args[1:3], ("failed", 429)
        )

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicStreamingIncompleteClient)
    def test_anthropic_stream_without_message_stop_is_marked_failed(
        self, _available_models, _analysis
    ):
        with self.assertLogs(main.logger, level="WARNING") as captured_logs:
            response = self.client.post(
                "/v1/messages",
                headers={
                    "x-provider": "anthropic",
                    "x-provider-api-key": "customer-anthropic-key",
                },
                json={
                    "stream": True,
                    "model": "claude-user-requested-model",
                    "max_tokens": 333,
                    "messages": [
                        {"role": "user", "content": "Explain why tests are useful."}
                    ],
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(
            "Upstream anthropic streaming ended before message_stop",
            "\n".join(captured_logs.output),
        )
        self.assertEqual(self.record_usage_mock.call_args.args[1:3], ("failed", 502))

    @patch.dict(
        "os.environ",
        {
            "ANTHROPIC_MODEL_LOW": "claude-haiku",
            "ANTHROPIC_MODEL_MEDIUM": "claude-sonnet",
            "ANTHROPIC_MODEL_HIGH": "claude-opus",
        },
        clear=True,
    )
    @patch.object(
        main,
        "analyze_prompt",
        return_value={
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Explain why tests are useful.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        },
    )
    @patch.object(
        main,
        "discover_provider_models",
        return_value=[
            {"id": "claude-haiku", "name": "Claude Haiku"},
            {"id": "claude-sonnet", "name": "Claude Sonnet"},
            {"id": "claude-opus", "name": "Claude Opus"},
        ],
    )
    @patch.object(main.httpx, "AsyncClient", FakeAnthropicStreamingInterruptedClient)
    def test_anthropic_stream_logs_transport_error_and_marks_request_failed(
        self, _available_models, _analysis
    ):
        with self.assertLogs(main.logger, level="WARNING") as captured_logs:
            response = self.client.post(
                "/v1/messages",
                headers={
                    "x-provider": "anthropic",
                    "x-provider-api-key": "customer-anthropic-key",
                },
                json={
                    "stream": True,
                    "model": "claude-user-requested-model",
                    "max_tokens": 333,
                    "messages": [
                        {"role": "user", "content": "Explain why tests are useful."}
                    ],
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("event: error", response.text)
        self.assertIn(
            "Upstream anthropic streaming transport failed (ReadError)",
            "\n".join(captured_logs.output),
        )
        self.assertEqual(self.record_usage_mock.call_args.args[1:3], ("failed", 502))


class AnalyticsEndpointTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        session = self.session_factory()
        user = User(email="analytics-test@example.invalid")
        session.add(user)
        session.flush()
        self.user_id = user.id
        api_key = GatewayAPIKey(
            user_id=user.id,
            hashed_key=hash_api_key("analytics-test-key"),
            label="Analytics test",
            token_balance=100,
            is_active=True,
        )
        session.add(api_key)
        session.flush()
        self.api_key_id = api_key.id
        today = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                GatewayUsageEvent(
                    api_key_id=self.api_key_id,
                    created_at=today,
                    outcome="completed",
                    model="openai/gpt-oss-20b",
                    complexity="low",
                    input_tokens=104,
                    output_tokens=22,
                    status_code=200,
                ),
                GatewayUsageEvent(
                    api_key_id=self.api_key_id,
                    created_at=today,
                    outcome="clarification",
                    model=None,
                    complexity="medium",
                    input_tokens=8,
                    output_tokens=1,
                    status_code=200,
                ),
                GatewayUsageEvent(
                    api_key_id=self.api_key_id,
                    created_at=today,
                    outcome="failed",
                    model="openai/gpt-oss-20b",
                    complexity="low",
                    input_tokens=None,
                    output_tokens=None,
                    status_code=502,
                ),
            ]
        )
        session.commit()
        session.close()
        self.session_patch = patch.object(main, "SessionLocal", self.session_factory)
        self.session_patch.start()
        main.app.dependency_overrides[main.verify_api_key] = lambda: {
            "client_id": self.api_key_id,
            "key_name": "Analytics test",
        }
        self.client = TestClient(main.app)
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(self.session_patch.stop)
        self.addCleanup(self.engine.dispose)

    def test_analytics_counts_only_stored_usage_for_the_authenticated_key(self):
        response = self.client.get("/analytics?days=7")

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(
            data["summary"],
            {
                "requests": 3,
                "successful_requests": 2,
                "clarifications": 1,
                "social_messages": 0,
                "failed_requests": 1,
                "input_tokens": 112,
                "output_tokens": 23,
                "total_tokens": 135,
                "token_usage_reported_requests": 2,
                "requests_without_token_usage": 1,
                "estimated_gateway_fee_usd": "0",
                "estimated_gateway_fee_requests": 0,
                "requests_without_fee_estimate": 3,
                "charged_gateway_fee_usd": "0",
                "charged_gateway_fee_requests": 0,
            },
        )
        self.assertEqual(sum(day["requests"] for day in data["daily"]), 3)
        self.assertEqual(
            data["daily"][-1]["estimated_gateway_fee_usd"], "0"
        )
        self.assertEqual(data["models"], [{"model": "openai/gpt-oss-20b", "requests": 2}])

    def test_unfunded_account_cannot_spend_server_optimizer_budget(self):
        with patch.object(main, "analyze_prompt") as analyze, patch.object(
            main, "reserve_optimizer_budget"
        ) as reserve:
            for path, provider in (
                ("/v1/chat/completions", "groq"),
                ("/v1/messages", "anthropic"),
            ):
                response = self.client.post(
                    path,
                    headers={
                        "x-provider": provider,
                        "x-provider-api-key": "test-provider-key",
                    },
                    json={
                        "messages": [
                            {"role": "user", "content": "Summarize this text."}
                        ]
                    },
                )
                self.assertEqual(response.status_code, 402, response.text)
                self.assertIn("prepaid credit", response.json()["detail"])
        analyze.assert_not_called()
        reserve.assert_not_called()

    def test_account_spendable_balance_reflects_wallet_and_reservations(self):
        self.assertFalse(main.account_has_spendable_balance(self.api_key_id))
        session = self.session_factory()
        wallet = session.query(GatewayAccountWallet).filter_by(
            user_id=self.user_id
        ).one()
        wallet.balance_nanos = 1_000_000
        wallet.reserved_nanos = 1_000_000
        session.commit()
        self.assertFalse(main.account_has_spendable_balance(self.api_key_id))
        wallet.reserved_nanos = 0
        session.commit()
        session.close()
        self.assertTrue(main.account_has_spendable_balance(self.api_key_id))

    def test_analytics_rejects_unsupported_period(self):
        response = self.client.get("/analytics?days=14")
        self.assertEqual(response.status_code, 400)

    def test_gateway_key_can_authenticate_with_bearer_token(self):
        main.app.dependency_overrides.pop(main.verify_api_key)

        response = self.client.get(
            "/me",
            headers={"Authorization": "Bearer analytics-test-key"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["client_id"], self.api_key_id)

    def test_rate_limit_counter_is_atomic_and_separated_by_key_and_window(self):
        window_start = datetime(2026, 10, 9, 12, 34, 0)

        first_count, retry_after = main.consume_rate_limit(
            self.api_key_id,
            now=window_start + timedelta(seconds=3),
            limit=2,
        )
        second_count, _ = main.consume_rate_limit(
            self.api_key_id,
            now=window_start + timedelta(seconds=4),
            limit=2,
        )
        denied_count, _ = main.consume_rate_limit(
            self.api_key_id,
            now=window_start + timedelta(seconds=5),
            limit=2,
        )
        next_window_count, _ = main.consume_rate_limit(
            self.api_key_id,
            now=window_start + timedelta(minutes=1),
            limit=2,
        )

        self.assertEqual((first_count, second_count, denied_count), (1, 2, None))
        self.assertEqual(retry_after, 57)
        self.assertEqual(next_window_count, 1)
        session = self.session_factory()
        buckets = (
            session.query(GatewayRateLimitBucket)
            .filter(GatewayRateLimitBucket.api_key_id == self.api_key_id)
            .all()
        )
        self.assertEqual([bucket.request_count for bucket in buckets], [2, 1])
        session.close()

    def test_monthly_optimizer_budget_reserves_then_settles_actual_usage(self):
        prompt = "Explain this."
        input_ceiling, output_ceiling = main.optimizer_token_ceiling(prompt)
        one_reservation = (
            Decimal(input_ceiling) + Decimal(output_ceiling) * 2
        ) / Decimal(1_000_000)
        settings = {
            "GROQ_OPTIMIZER_MONTHLY_BUDGET_USD": str(one_reservation * Decimal("1.5")),
            "GROQ_OPTIMIZER_INPUT_USD_PER_MILLION_TOKENS": "1",
            "GROQ_OPTIMIZER_OUTPUT_USD_PER_MILLION_TOKENS": "2",
        }
        period = datetime(2026, 10, 1)
        with patch.dict(main.os.environ, settings):
            first = main.reserve_optimizer_budget(prompt, now=period)
            second = main.reserve_optimizer_budget(prompt, now=period)

            self.assertIsNotNone(first)
            self.assertIsNone(second)
            month_start, reservation_nanos, input_price, output_price = first
            main.settle_optimizer_budget(
                reservation_nanos,
                1000,
                100,
                month_start,
                input_price,
                output_price,
            )

            next_request = main.reserve_optimizer_budget(prompt, now=period)
            next_month = main.reserve_optimizer_budget(
                prompt, now=datetime(2026, 11, 1)
            )

        self.assertIsNotNone(next_request)
        self.assertIsNotNone(next_month)
        session = self.session_factory()
        current_month = (
            session.query(GroqOptimizerMonthlyBudget)
            .filter(GroqOptimizerMonthlyBudget.month_start == period)
            .one()
        )
        self.assertEqual(current_month.spent_nanos, 1_200_000)
        self.assertEqual(
            current_month.reserved_nanos,
            next_request[1],
        )
        session.close()

    def test_monthly_optimizer_budget_reservations_are_atomic_under_concurrency(self):
        prompt = "Explain this."
        input_ceiling, output_ceiling = main.optimizer_token_ceiling(prompt)
        one_reservation = (
            Decimal(input_ceiling) + Decimal(output_ceiling) * 2
        ) / Decimal(1_000_000)
        settings = {
            "GROQ_OPTIMIZER_MONTHLY_BUDGET_USD": str(one_reservation * Decimal("2.5")),
            "GROQ_OPTIMIZER_INPUT_USD_PER_MILLION_TOKENS": "1",
            "GROQ_OPTIMIZER_OUTPUT_USD_PER_MILLION_TOKENS": "2",
        }

        with TemporaryDirectory() as directory:
            engine = create_engine(
                URL.create(
                    "sqlite",
                    database=str(Path(directory) / "optimizer-budget.db"),
                ),
                connect_args={"check_same_thread": False},
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(bind=engine)
            with (
                patch.object(main, "SessionLocal", session_factory),
                patch.dict(main.os.environ, settings),
                ThreadPoolExecutor(max_workers=8) as executor,
            ):
                results = list(
                    executor.map(
                        lambda _: main.reserve_optimizer_budget(
                            prompt, now=datetime(2026, 10, 1)
                        ),
                        range(8),
                    )
                )

            self.assertEqual(sum(result is not None for result in results), 2)
            session = session_factory()
            row = session.query(GroqOptimizerMonthlyBudget).one()
            self.assertEqual(row.spent_nanos, 0)
            reservation_nanos = next(result[1] for result in results if result)
            self.assertEqual(row.reserved_nanos, reservation_nanos * 2)
            session.close()
            engine.dispose()

    def test_chat_request_falls_back_when_monthly_optimizer_budget_is_exhausted(self):
        FakeAsyncClient.captured_request = None
        with (
            patch.object(main, "reserve_optimizer_budget", return_value=None),
            patch.object(main, "account_has_spendable_balance", return_value=True),
            patch.object(
                main, "discover_provider_models", return_value={"gemini-test"}
            ),
            patch.object(
                main,
                "route_provider_model",
                return_value={"model": "gemini-test", "tier": "low"},
            ),
            patch.object(main.httpx, "AsyncClient", FakeAsyncClient),
            patch.object(main, "reserve_wallet_charge", return_value="test-reservation"),
            patch.object(main, "record_usage"),
            patch.object(main, "analyze_prompt") as analyze,
        ):
            response = self.client.post(
                "/v1/chat/completions",
                headers={
                    "x-provider": "gemini",
                    "x-provider-api-key": "test-provider-key",
                },
                json={
                    "messages": [
                        {"role": "user", "content": "Summarize this text."}
                    ]
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers["x-gateway-optimizer-status"],
            "bypassed",
        )
        self.assertIn(
            main.OPTIMIZER_BYPASS_NOTICE,
            response.json()["choices"][0]["message"]["content"],
        )
        user_message = next(
            message
            for message in FakeAsyncClient.captured_request["payload"]["messages"]
            if message["role"] == "user"
        )
        self.assertEqual(user_message["content"], "Summarize this text.")
        with self.session_factory() as session:
            bypass = session.query(GatewayOptimizerBypassEvent).one()
            self.assertEqual(bypass.failure_type, "OptimizerMonthlyBudgetExceeded")
            self.assertEqual(bypass.status_code, 429)
        analyze.assert_not_called()

    def test_google_genai_generate_content_uses_the_gemini_gateway(self):
        FakeAsyncClient.captured_request = None
        analysis = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Sort this list.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        }
        with (
            patch.object(main, "analyze_prompt", return_value=analysis),
            patch.object(
                main, "discover_provider_models", return_value={"gemini-test"}
            ) as discover_models,
            patch.object(
                main,
                "route_provider_model",
                return_value={"model": "gemini-test", "tier": "low"},
            ),
            patch.object(main.httpx, "AsyncClient", FakeAsyncClient),
            patch.object(
                main, "account_has_spendable_balance", return_value=True
            ),
            patch.object(
                main, "reserve_wallet_charge", return_value="test-reservation"
            ),
            patch.object(
                main,
                "reserve_optimizer_budget",
                return_value=(
                    datetime(2026, 1, 1),
                    100,
                    Decimal("1"),
                    Decimal("2"),
                ),
            ),
            patch.object(main, "settle_optimizer_budget"),
            patch.object(main, "record_usage"),
            patch.object(main, "record_optimizer_bypass"),
        ):
            response = self.client.post(
                "/v1/projects/client-project/locations/us-central1/"
                "publishers/google/models/gemini-2.5-flash:generateContent",
                headers={
                    "x-api-key": "test-relay-key",
                    "x-goog-api-key": "test-provider-key",
                },
                json={
                    "systemInstruction": {
                        "parts": [{"text": "Be concise."}]
                    },
                    "contents": [
                        {
                            "role": "user",
                            "parts": [{"text": "Sort "}, {"text": "this list."}],
                        }
                    ],
                    "generationConfig": {
                        "temperature": 0.1,
                        "topP": 0.9,
                        "maxOutputTokens": 100,
                        "stopSequences": ["END"],
                        "candidateCount": 1,
                    },
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json()["candidates"][0]["content"]["parts"][0]["text"],
            "Sorted.",
        )
        self.assertEqual(
            response.json()["usageMetadata"],
            {
                "promptTokenCount": 100,
                "candidatesTokenCount": 20,
                "totalTokenCount": 120,
            },
        )
        discover_models.assert_called_once_with("gemini", "test-provider-key")
        sent = FakeAsyncClient.captured_request
        self.assertEqual(sent["payload"]["model"], "gemini-test")
        self.assertEqual(sent["payload"]["temperature"], 0.1)
        self.assertEqual(sent["payload"]["top_p"], 0.9)
        self.assertEqual(sent["payload"]["max_tokens"], 100)
        self.assertEqual(sent["payload"]["stop"], ["END"])
        self.assertIn("Be concise.", sent["payload"]["messages"][0]["content"])
        self.assertEqual(
            sent["payload"]["messages"][-1]["content"], "Sort this list."
        )

    def test_google_genai_demo_key_can_use_the_callers_gemini_key(self):
        main.app.dependency_overrides[main.verify_api_key] = lambda: {
            "client_id": 1,
            "key_name": "demo",
            "is_demo": True,
        }
        analysis = {
            "intent": "answer",
            "question": "",
            "complexity": "low",
            "refined_prompt": "Sort this list.",
            "analyzed": True,
            "input_tokens": 4,
            "output_tokens": 2,
        }
        with (
            patch.object(main, "analyze_prompt", return_value=analysis),
            patch.object(
                main, "discover_provider_models", return_value={"gemini-test"}
            ) as discover_models,
            patch.object(
                main,
                "route_provider_model",
                return_value={"model": "gemini-test", "tier": "low"},
            ),
            patch.object(main, "account_has_spendable_balance", return_value=True),
            patch.object(
                main, "reserve_wallet_charge", return_value="test-reservation"
            ),
            patch.object(
                main,
                "reserve_optimizer_budget",
                return_value=(
                    datetime(2026, 1, 1),
                    100,
                    Decimal("1"),
                    Decimal("2"),
                ),
            ),
            patch.object(main, "settle_optimizer_budget"),
            patch.object(main, "record_usage"),
            patch.object(main, "record_optimizer_bypass"),
            patch.object(main.httpx, "AsyncClient", FakeAsyncClient),
        ):
            response = self.client.post(
                "/v1beta/models/gemini-2.5-flash:generateContent",
                headers={
                    "x-api-key": "demo-relay-key",
                    "x-goog-api-key": "caller-gemini-key",
                },
                json={
                    "contents": [
                        {"role": "user", "parts": [{"text": "Sort this list."}]}
                    ]
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        discover_models.assert_called_once_with("gemini", "caller-gemini-key")
        self.assertEqual(
            FakeAsyncClient.captured_request["url"],
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(
            response.json()["candidates"][0]["content"]["parts"][0]["text"],
            "Sorted.",
        )

    def test_google_genai_rejects_unsupported_parts_with_google_error_shape(self):
        FakeAsyncClient.captured_request = None
        response = self.client.post(
            "/v1beta/models/gemini-test:generateContent",
            headers={
                "x-api-key": "test-relay-key",
                "x-provider-api-key": "test-provider-key",
            },
            json={
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {
                                "inlineData": {
                                    "mimeType": "image/png",
                                    "data": "not-forwarded",
                                }
                            }
                        ],
                    }
                ]
            },
        )

        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["error"]["status"], "INVALID_ARGUMENT")
        self.assertIn("text parts only", response.json()["error"]["message"])
        self.assertIsNone(FakeAsyncClient.captured_request)

        config_response = self.client.post(
            "/v1beta/models/gemini-test:generateContent",
            headers={
                "x-api-key": "test-relay-key",
                "x-provider-api-key": "test-provider-key",
            },
            json={
                "contents": [{"role": "user", "parts": [{"text": "Hi"}]}],
                "generationConfig": {"topK": 20},
            },
        )
        self.assertEqual(config_response.status_code, 400, config_response.text)
        self.assertIn("topK", config_response.json()["error"]["message"])
        self.assertIsNone(FakeAsyncClient.captured_request)

    def test_google_genai_stream_translates_openai_sse_frames(self):
        async def upstream_events():
            yield (
                b'data: {"model":"gemini-test","choices":[{"index":0,'
                b'"delta":{"content":"Hello"},"finish_reason":null}]}\n\n'
            )
            yield (
                b'data: {"choices":[{"index":0,"delta":{},'
                b'"finish_reason":"stop"}],"usage":{"prompt_tokens":3,'
                b'"completion_tokens":2,"total_tokens":5}}\n\n'
            )
            yield b"data: [DONE]\n\n"

        async def fake_chat_endpoint(request, auth):
            self.assertEqual(request.headers["x-provider"], "gemini")
            self.assertEqual(
                request.headers["x-provider-api-key"], "test-provider-key"
            )
            self.assertTrue((await request.json())["stream"])
            return main.StreamingResponse(
                upstream_events(),
                media_type="text/event-stream",
                headers={"X-Gateway-Billing-Status": "charged"},
            )

        with patch.object(
            main, "openai_compatible_chat_endpoint", side_effect=fake_chat_endpoint
        ):
            response = self.client.post(
                "/v1beta/models/gemini-test:streamGenerateContent",
                headers={
                    "x-api-key": "test-relay-key",
                    "x-provider-api-key": "test-provider-key",
                },
                json={"contents": [{"role": "user", "parts": [{"text": "Hi"}]}]},
            )

        events = [
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            events[0]["candidates"][0]["content"]["parts"][0]["text"], "Hello"
        )
        self.assertEqual(events[1]["candidates"][0]["finishReason"], "STOP")
        self.assertEqual(
            events[1]["usageMetadata"],
            {
                "promptTokenCount": 3,
                "candidatesTokenCount": 2,
                "totalTokenCount": 5,
            },
        )
        self.assertEqual(response.headers["x-gateway-billing-status"], "charged")

    def test_optimizer_budget_fails_closed_without_prices_or_monthly_cap(self):
        with patch.dict(main.os.environ, {}, clear=False):
            for name in (
                "GROQ_OPTIMIZER_MONTHLY_BUDGET_USD",
                "GROQ_OPTIMIZER_INPUT_USD_PER_MILLION_TOKENS",
                "GROQ_OPTIMIZER_OUTPUT_USD_PER_MILLION_TOKENS",
            ):
                main.os.environ.pop(name, None)
            with self.assertRaises(main.OptimizerBudgetConfigurationError):
                main.reserve_optimizer_budget(
                    "Explain this.", now=datetime(2026, 10, 1)
                )

    @patch.object(main, "consume_rate_limit", return_value=(None, 23))
    def test_authentication_returns_429_when_key_exceeds_rate_limit(self, consume):
        main.app.dependency_overrides.pop(main.verify_api_key)

        response = self.client.get(
            "/me",
            headers={"x-api-key": "analytics-test-key"},
        )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["retry-after"], "23")
        self.assertEqual(response.headers["x-ratelimit-remaining"], "0")
        consume.assert_called_once_with(self.api_key_id)

    def test_usage_writer_persists_reported_counts(self):
        main.record_usage(
            self.api_key_id,
            "completed",
            200,
            "openai/gpt-oss-20b",
            "low",
            33,
            9,
            provider_input_tokens=None,
            provider_output_tokens=None,
            wallet_reservation_id=None,
        )
        session = self.session_factory()
        event = (
            session.query(GatewayUsageEvent)
            .filter(GatewayUsageEvent.api_key_id == self.api_key_id)
            .order_by(GatewayUsageEvent.id.desc())
            .first()
        )
        self.assertIsNotNone(event)
        self.assertEqual((event.input_tokens, event.output_tokens), (33, 9))
        session.close()

    def test_usage_writer_estimates_gateway_fee_from_final_provider_tokens_only(self):
        with patch.dict(
            main.os.environ,
            {
                "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
            },
        ):
            main.record_usage(
                self.api_key_id,
                "completed",
                200,
                "anthropic/claude-sonnet",
                "medium",
                1000,
                200,
                provider_input_tokens=800,
                provider_output_tokens=100,
                wallet_reservation_id=None,
            )
            analytics = self.client.get("/analytics?days=7")

        self.assertEqual(analytics.status_code, 200, analytics.text)
        summary = analytics.json()["summary"]
        self.assertEqual(summary["estimated_gateway_fee_usd"], "0.0005")
        self.assertEqual(summary["estimated_gateway_fee_requests"], 1)
        self.assertEqual(summary["requests_without_fee_estimate"], 3)
        recent = analytics.json()["recent"][0]
        self.assertEqual(recent["estimated_gateway_fee_usd"], "0.0005")

        session = self.session_factory()
        estimate = session.query(GatewayChargeEstimate).one()
        self.assertEqual((estimate.input_tokens, estimate.output_tokens), (800, 100))
        self.assertEqual(estimate.estimated_fee_nanos, 500_000)
        self.assertFalse(estimate.is_billable)
        session.close()

    def test_usage_writer_does_not_estimate_a_fee_for_failed_upstream_requests(self):
        with patch.dict(
            main.os.environ,
            {
                "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
            },
        ):
            main.record_usage(
                self.api_key_id,
                "failed",
                502,
                "anthropic/claude-sonnet",
                "medium",
                800,
                100,
                provider_input_tokens=800,
                provider_output_tokens=100,
                wallet_reservation_id=None,
            )

        session = self.session_factory()
        self.assertEqual(session.query(GatewayChargeEstimate).count(), 0)
        session.close()

    def test_wallet_reservation_blocks_spending_past_available_balance(self):
        session = self.session_factory()
        session.add(
            GatewayAccountWallet(user_id=self.user_id, balance_nanos=4_000_000)
        )
        session.commit()
        session.close()
        with (
            patch.object(main, "SessionLocal", self.session_factory),
            patch.dict(
                main.os.environ,
                {
                    "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                    "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
                },
            ),
        ):
            reservation = main.reserve_wallet_charge(
                self.api_key_id, {}, 1, "provider/model"
            )
            second_reservation = main.reserve_wallet_charge(
                self.api_key_id, {}, 1, "provider/model"
            )

        self.assertIsNotNone(reservation)
        self.assertIsNone(second_reservation)
        session = self.session_factory()
        wallet = session.query(GatewayAccountWallet).one()
        self.assertEqual(wallet.balance_nanos, 4_000_000)
        self.assertEqual(wallet.reserved_nanos, 2_050_000)
        session.close()

    def test_account_wallet_is_shared_across_api_keys(self):
        session = self.session_factory()
        second_key = GatewayAPIKey(
            user_id=self.user_id,
            hashed_key=hash_api_key("analytics-second-key"),
            label="Second key",
            token_balance=0,
            is_active=True,
        )
        session.add(second_key)
        session.add(
            GatewayAccountWallet(user_id=self.user_id, balance_nanos=3_000_000)
        )
        session.commit()
        second_key_id = second_key.id
        session.close()

        with (
            patch.object(main, "SessionLocal", self.session_factory),
            patch.dict(
                main.os.environ,
                {
                    "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                    "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
                },
            ),
        ):
            first_reservation = main.reserve_wallet_charge(
                self.api_key_id, {}, 1, "provider/model"
            )
            second_reservation = main.reserve_wallet_charge(
                second_key_id, {}, 1, "provider/model"
            )

        self.assertIsNotNone(first_reservation)
        self.assertIsNone(second_reservation)
        with self.session_factory() as session:
            wallet = session.query(GatewayAccountWallet).one()
            self.assertEqual(wallet.balance_nanos, 3_000_000)
            self.assertEqual(wallet.reserved_nanos, 2_050_000)

    def test_existing_per_key_wallets_migrate_to_account_wallet_once(self):
        with self.session_factory() as session:
            session.add(
                GatewayWallet(
                    api_key_id=self.api_key_id,
                    balance_nanos=4_000_000,
                    reserved_nanos=1_000_000,
                )
            )
            session.commit()

        with patch.object(main, "SessionLocal", self.session_factory):
            for _ in range(2):
                session = self.session_factory()
                wallet = main._get_or_create_account_wallet(session, self.user_id)
                balance_nanos = wallet.balance_nanos
                reserved_nanos = wallet.reserved_nanos
                session.commit()
                session.close()
                self.assertEqual(balance_nanos, 4_000_000)
                self.assertEqual(reserved_nanos, 1_000_000)

        with self.session_factory() as session:
            self.assertEqual(session.query(GatewayAccountWallet).count(), 1)
            legacy_wallet = session.query(GatewayWallet).one()
            self.assertEqual(legacy_wallet.balance_nanos, 4_000_000)

    def test_concurrent_wallet_reservations_cannot_overspend(self):
        with TemporaryDirectory() as directory:
            engine = create_engine(
                URL.create("sqlite", database=str(Path(directory) / "wallet.db")),
                connect_args={"check_same_thread": False, "timeout": 10},
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(bind=engine)
            session = session_factory()
            user = User(email="wallet-concurrency@example.invalid")
            session.add(user)
            session.flush()
            api_key = GatewayAPIKey(
                user_id=user.id,
                hashed_key=hash_api_key("wallet-concurrency-key"),
                label="Wallet concurrency",
                token_balance=0,
                is_active=True,
            )
            session.add(api_key)
            session.flush()
            api_key_id = api_key.id
            session.add(
                GatewayAccountWallet(user_id=user.id, balance_nanos=3_000_000)
            )
            session.commit()
            session.close()

            with (
                patch.object(main, "SessionLocal", session_factory),
                patch.dict(
                    main.os.environ,
                    {
                        "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                        "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
                    },
                ),
                ThreadPoolExecutor(max_workers=2) as executor,
            ):
                reservations = list(
                    executor.map(
                        lambda _: main.reserve_wallet_charge(
                            api_key_id, {}, 1, "provider/model"
                        ),
                        range(2),
                    )
                )

            self.assertEqual(sum(item is not None for item in reservations), 1)
            session = session_factory()
            wallet = session.query(GatewayAccountWallet).one()
            self.assertEqual(wallet.reserved_nanos, 2_050_000)
            self.assertGreaterEqual(
                wallet.balance_nanos - wallet.reserved_nanos, 0
            )
            session.close()
            engine.dispose()

    def test_wallet_settlement_charges_final_provider_usage_and_releases_remainder(self):
        session = self.session_factory()
        session.add(
            GatewayAccountWallet(
                user_id=self.user_id,
                balance_nanos=5_000_000,
                reserved_nanos=2_000_000,
            )
        )
        session.add(
            GatewayWalletReservation(
                id="settle-test",
                api_key_id=self.api_key_id,
                state="pending",
                reserved_nanos=2_000_000,
                input_price_usd_per_million=Decimal("0.50"),
                output_price_usd_per_million=Decimal("1.00"),
                model="provider/model",
            )
        )
        session.commit()
        session.close()

        main.record_usage(
            self.api_key_id,
            "completed",
            200,
            "provider/model",
            "medium",
            1100,
            220,
            provider_input_tokens=1000,
            provider_output_tokens=200,
            wallet_reservation_id="settle-test",
        )

        session = self.session_factory()
        wallet = session.query(GatewayAccountWallet).one()
        reservation = session.query(GatewayWalletReservation).one()
        transaction = session.query(GatewayWalletTransaction).one()
        charge = session.query(GatewayChargeEstimate).one()
        self.assertEqual(wallet.balance_nanos, 4_300_000)
        self.assertEqual(wallet.reserved_nanos, 0)
        self.assertEqual(reservation.state, "settled")
        self.assertEqual(transaction.amount_nanos, -700_000)
        self.assertEqual(transaction.balance_after_nanos, 4_300_000)
        self.assertTrue(charge.is_billable)
        self.assertEqual((charge.input_tokens, charge.output_tokens), (1000, 200))
        session.close()
        analytics = self.client.get("/analytics?days=7")
        self.assertEqual(analytics.status_code, 200, analytics.text)
        self.assertEqual(
            analytics.json()["summary"]["charged_gateway_fee_usd"], "0.0007"
        )
        self.assertEqual(
            analytics.json()["summary"]["requests_without_fee_estimate"], 3
        )
        self.assertEqual(
            analytics.json()["recent"][0]["charged_gateway_fee_usd"], "0.0007"
        )

    def test_failed_upstream_request_releases_wallet_reservation_without_charge(self):
        session = self.session_factory()
        session.add(
            GatewayAccountWallet(
                user_id=self.user_id,
                balance_nanos=5_000_000,
                reserved_nanos=2_000_000,
            )
        )
        session.add(
            GatewayWalletReservation(
                id="failed-test",
                api_key_id=self.api_key_id,
                state="pending",
                reserved_nanos=2_000_000,
                input_price_usd_per_million=Decimal("0.50"),
                output_price_usd_per_million=Decimal("1.00"),
            )
        )
        session.commit()
        session.close()

        main.record_usage(
            self.api_key_id,
            "failed",
            502,
            model=None,
            complexity=None,
            input_tokens=None,
            output_tokens=None,
            provider_input_tokens=None,
            provider_output_tokens=None,
            wallet_reservation_id="failed-test",
        )

        session = self.session_factory()
        wallet = session.query(GatewayAccountWallet).one()
        reservation = session.query(GatewayWalletReservation).one()
        self.assertEqual(wallet.balance_nanos, 5_000_000)
        self.assertEqual(wallet.reserved_nanos, 0)
        self.assertEqual(reservation.state, "released")
        self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)
        session.close()

    def test_success_without_reported_usage_keeps_funds_reserved_for_reconciliation(self):
        session = self.session_factory()
        session.add(
            GatewayAccountWallet(
                user_id=self.user_id,
                balance_nanos=5_000_000,
                reserved_nanos=2_000_000,
            )
        )
        session.add(
            GatewayWalletReservation(
                id="missing-usage-test",
                api_key_id=self.api_key_id,
                state="pending",
                reserved_nanos=2_000_000,
                input_price_usd_per_million=Decimal("0.50"),
                output_price_usd_per_million=Decimal("1.00"),
            )
        )
        session.commit()
        session.close()

        main.record_usage(
            self.api_key_id,
            "completed",
            200,
            "provider/model",
            complexity=None,
            input_tokens=None,
            output_tokens=None,
            provider_input_tokens=None,
            provider_output_tokens=None,
            wallet_reservation_id="missing-usage-test",
        )

        session = self.session_factory()
        wallet = session.query(GatewayAccountWallet).one()
        reservation = session.query(GatewayWalletReservation).one()
        self.assertEqual(wallet.reserved_nanos, 2_000_000)
        self.assertEqual(reservation.state, "pending_usage")
        self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)
        session.close()

    def test_wallet_endpoint_reports_zero_balance_and_no_topups(self):
        response = self.client.get("/wallet")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["balance_usd"], "0")
        self.assertEqual(response.json()["available_usd"], "0")
        self.assertFalse(response.json()["top_ups_enabled"])

    def test_account_endpoint_requires_verified_firebase_identity(self):
        missing_token = self.client.get("/account")
        self.assertEqual(missing_token.status_code, 401)

        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "unverified-user",
                "email": "unverified@example.invalid",
                "email_verified": False,
            },
        ):
            unverified = self.client.get(
                "/account", headers={"Authorization": "Bearer firebase-test-token"}
            )

        self.assertEqual(unverified.status_code, 403)
        self.assertIn("Verify your email", unverified.json()["detail"])

    def test_verified_firebase_account_lists_only_safe_key_metadata(self):
        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "verified-user",
                "email": "analytics-test@example.invalid",
                "email_verified": True,
            },
        ):
            response = self.client.get(
                "/account", headers={"Authorization": "Bearer firebase-test-token"}
            )

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["email"], "analytics-test@example.invalid")
        self.assertEqual(payload["api_keys"][0]["id"], self.api_key_id)
        self.assertNotIn("hashed_key", payload["api_keys"][0])
        self.assertNotIn("api_key", payload["api_keys"][0])
        session = self.session_factory()
        self.assertEqual(session.query(FirebaseAccount).one().firebase_uid, "verified-user")
        session.close()

    def test_account_can_create_one_time_key_and_zero_balance_wallet(self):
        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "new-account-user",
                "email": "new-account@example.invalid",
                "email_verified": True,
            },
        ):
            response = self.client.post(
                "/account/keys",
                headers={"Authorization": "Bearer firebase-test-token"},
                json={"label": "Germany demo"},
            )
            account_response = self.client.get(
                "/account", headers={"Authorization": "Bearer firebase-test-token"}
            )

        self.assertEqual(response.status_code, 201, response.text)
        payload = response.json()
        self.assertTrue(payload["api_key"].startswith("gw_"))
        self.assertEqual(payload["warning"], "Copy this key now. It cannot be shown again.")
        self.assertEqual(payload["account_balance_usd"], "0")
        self.assertEqual(account_response.status_code, 200)
        self.assertNotIn("api_key", account_response.json()["api_keys"][0])

        session = self.session_factory()
        key = session.query(GatewayAPIKey).filter(
            GatewayAPIKey.label == "Germany demo"
        ).one()
        wallet = session.query(GatewayAccountWallet).filter(
            GatewayAccountWallet.user_id == key.user_id
        ).one()
        self.assertEqual(key.token_balance, 0)
        self.assertEqual(key.hashed_key, hash_api_key(payload["api_key"]))
        self.assertNotEqual(key.hashed_key, payload["api_key"])
        self.assertEqual(wallet.balance_nanos, 0)
        self.assertEqual(wallet.reserved_nanos, 0)
        session.close()

    def test_account_api_key_limit_fails_closed(self):
        session = self.session_factory()
        user = User(email="key-limit@example.invalid")
        session.add(user)
        session.flush()
        session.add_all(
            [
                GatewayAPIKey(
                    user_id=user.id,
                    hashed_key=hash_api_key(f"existing-key-{index}"),
                    token_balance=0,
                    is_active=True,
                    label=f"Existing {index}",
                )
                for index in range(10)
            ]
        )
        session.commit()
        session.close()

        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "key-limit-user",
                "email": "key-limit@example.invalid",
                "email_verified": True,
            },
        ):
            response = self.client.post(
                "/account/keys",
                headers={"Authorization": "Bearer firebase-test-token"},
                json={"label": "Too many"},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("at most 10 active", response.json()["detail"])

        with self.session_factory() as session:
            owner = (
                session.query(User)
                .filter_by(email="key-limit@example.invalid")
                .one()
            )
            session.add(
                GatewayEnterpriseEntitlement(
                    user_id=owner.id,
                    max_active_keys=200,
                )
            )
            session.commit()
        main.app.dependency_overrides[main.verify_firebase_user] = lambda: {
            "firebase_uid": "key-limit-user",
            "email": "key-limit@example.invalid",
        }
        try:
            upgraded_response = self.client.post(
                "/account/keys",
                json={"label": "Enterprise key"},
            )
        finally:
            main.app.dependency_overrides.pop(main.verify_firebase_user, None)
        self.assertEqual(upgraded_response.status_code, 201, upgraded_response.text)

    def test_account_can_revoke_only_its_own_api_key(self):
        session = self.session_factory()
        user = User(email="other-account@example.invalid")
        session.add(user)
        session.flush()
        other_key = GatewayAPIKey(
            user_id=user.id,
            hashed_key=hash_api_key("other-account-key"),
            token_balance=0,
            is_active=True,
            label="Other user's key",
        )
        session.add(other_key)
        session.commit()
        other_key_id = other_key.id
        session.close()

        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "verified-owner",
                "email": "analytics-test@example.invalid",
                "email_verified": True,
            },
        ):
            forbidden = self.client.delete(
                f"/account/keys/{other_key_id}",
                headers={"Authorization": "Bearer firebase-test-token"},
            )
            revoked = self.client.delete(
                f"/account/keys/{self.api_key_id}",
                headers={"Authorization": "Bearer firebase-test-token"},
            )

        self.assertEqual(forbidden.status_code, 404)
        self.assertEqual(revoked.status_code, 204)
        session = self.session_factory()
        self.assertTrue(
            session.query(GatewayAPIKey)
            .filter(GatewayAPIKey.id == other_key_id)
            .one()
            .is_active
        )
        self.assertFalse(
            session.query(GatewayAPIKey)
            .filter(GatewayAPIKey.id == self.api_key_id)
            .one()
            .is_active
        )
        session.close()

    def test_account_analytics_and_wallet_aggregate_only_owned_api_keys(self):
        session = self.session_factory()
        owned_user = (
            session.query(User)
            .join(GatewayAPIKey)
            .filter(GatewayAPIKey.id == self.api_key_id)
            .one()
        )
        second_owned_key = GatewayAPIKey(
            user_id=owned_user.id,
            hashed_key=hash_api_key("second-owned-key"),
            token_balance=0,
            is_active=True,
            label="Second key",
        )
        other_user = User(email="analytics-other@example.invalid")
        session.add_all([second_owned_key, other_user])
        session.flush()
        other_key = GatewayAPIKey(
            user_id=other_user.id,
            hashed_key=hash_api_key("analytics-other-key"),
            token_balance=0,
            is_active=True,
            label="Other key",
        )
        session.add(other_key)
        session.flush()
        today = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                GatewayUsageEvent(
                    api_key_id=second_owned_key.id,
                    created_at=today,
                    outcome="completed",
                    model="provider/owned",
                    complexity="low",
                    input_tokens=10,
                    output_tokens=5,
                    status_code=200,
                ),
                GatewayUsageEvent(
                    api_key_id=other_key.id,
                    created_at=today,
                    outcome="completed",
                    model="provider/other",
                    complexity="low",
                    input_tokens=900,
                    output_tokens=900,
                    status_code=200,
                ),
            ]
        )
        session.add_all(
            [
                GatewayWallet(
                    api_key_id=self.api_key_id,
                    balance_nanos=4_000_000,
                    reserved_nanos=1_000_000,
                ),
                GatewayWallet(
                    api_key_id=second_owned_key.id,
                    balance_nanos=2_000_000,
                    reserved_nanos=500_000,
                ),
                GatewayWallet(
                    api_key_id=other_key.id,
                    balance_nanos=100_000_000,
                    reserved_nanos=0,
                ),
            ]
        )
        session.commit()
        session.close()

        with patch.object(
            main,
            "verify_firebase_id_token",
            return_value={
                "uid": "analytics-owner",
                "email": "analytics-test@example.invalid",
                "email_verified": True,
            },
        ):
            analytics = self.client.get(
                "/account/analytics?days=7",
                headers={"Authorization": "Bearer firebase-test-token"},
            )
            wallet = self.client.get(
                "/account/wallet",
                headers={"Authorization": "Bearer firebase-test-token"},
            )

        self.assertEqual(analytics.status_code, 200, analytics.text)
        self.assertEqual(analytics.json()["summary"]["requests"], 4)
        self.assertEqual(analytics.json()["summary"]["input_tokens"], 122)
        self.assertEqual(
            analytics.json()["models"],
            [
                {"model": "openai/gpt-oss-20b", "requests": 2},
                {"model": "provider/owned", "requests": 1},
            ],
        )
        self.assertEqual(wallet.status_code, 200, wallet.text)
        self.assertEqual(wallet.json()["balance_usd"], "0.006")
        self.assertEqual(wallet.json()["reserved_usd"], "0.0015")
        self.assertEqual(wallet.json()["available_usd"], "0.0045")

    def test_frontend_origin_can_call_analytics_from_browser(self):
        response = self.client.options(
            "/analytics?days=7",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": (
                    "authorization,x-api-key,x-provider,x-provider-api-key"
                ),
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:3000",
        )
        self.assertIn(
            "x-provider-api-key",
            response.headers["access-control-allow-headers"],
        )
        actual_response = self.client.get(
            "/",
            headers={"Origin": "http://localhost:3000"},
        )
        exposed_headers = actual_response.headers[
            "access-control-expose-headers"
        ].lower()
        self.assertIn("x-gateway-optimizer-status", exposed_headers)
        self.assertIn("x-gateway-notice", exposed_headers)


class AccountBillingEndpointTests(unittest.TestCase):
    paddle_config = (
        "sandbox",
        "https://sandbox-api.paddle.com",
        "pdl_sdbx_apikey_test",
        "pri_test_credit",
        "pdl_ntfset_test_secret",
    )

    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.user = User(email="billing-test@example.invalid")
        self.firebase_uid = "firebase-billing-test"
        self.gateway_key_id = None
        with self.session_factory() as session:
            session.add(self.user)
            session.flush()
            session.add(
                FirebaseAccount(user_id=self.user.id, firebase_uid=self.firebase_uid)
            )
            gateway_key = GatewayAPIKey(
                user_id=self.user.id,
                hashed_key=hash_api_key("billing-test-key"),
                label="Billing test key",
                token_balance=0,
                is_active=True,
            )
            session.add(gateway_key)
            session.flush()
            self.gateway_key_id = gateway_key.id
            session.add(
                GatewayAccountWallet(
                    user_id=self.user.id,
                    balance_nanos=0,
                    reserved_nanos=0,
                )
            )
            session.commit()
        self.session_patch = patch.object(main, "SessionLocal", self.session_factory)
        self.session_patch.start()
        main.app.dependency_overrides[main.verify_firebase_user] = lambda: {
            "firebase_uid": self.firebase_uid,
            "email": "billing-test@example.invalid",
        }
        self.client = TestClient(main.app)
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(self.session_patch.stop)
        self.addCleanup(self.engine.dispose)

    def _post_completed_webhook(self, event):
        raw_body = json.dumps(event, separators=(",", ":")).encode()
        timestamp = 1_800_000_000
        digest = hmac.new(
            self.paddle_config[4].encode(),
            str(timestamp).encode() + b":" + raw_body,
            hashlib.sha256,
        ).hexdigest()
        with (
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
            patch.object(main.time, "time", return_value=timestamp),
        ):
            return self.client.post(
                "/webhooks/paddle",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "Paddle-Signature": f"ts={timestamp};h1={digest}",
                },
            )

    def _pending_top_up(self, amount_usd=5, transaction_id="txn_test_top_up"):
        with self.session_factory() as session:
            session.add(
                GatewayPaddleTopUp(
                    paddle_transaction_id=transaction_id,
                    user_id=self.user.id,
                    api_key_id=self.gateway_key_id,
                    amount_nanos=amount_usd * main.NANOS_PER_USD,
                    status="pending",
                )
            )
            session.commit()
        return transaction_id

    def _completion_event(self, amount_usd=5, transaction_id="txn_test_top_up"):
        return {
            "event_id": "evt_test_top_up",
            "event_type": "transaction.completed",
            "data": {
                "id": transaction_id,
                "status": "completed",
                "currency_code": "USD",
                "details": {
                    "totals": {
                        "subtotal": str(amount_usd * 100),
                        "discount": "0",
                    }
                },
                "custom_data": {
                    "gateway_user_id": str(self.user.id),
                    "gateway_api_key_id": str(self.gateway_key_id),
                    "credit_amount_usd": str(amount_usd),
                },
                "items": [
                    {
                        "price_id": "pri_test_credit",
                        "quantity": amount_usd,
                        "totals": {
                            "subtotal": str(amount_usd * 100),
                            "discount": "0",
                        },
                    }
                ],
            },
        }

    def _pending_plan_purchase(
        self,
        key_limit=200,
        amount_usd=100,
        transaction_id="txn_test_top_up",
    ):
        self._pending_top_up(amount_usd, transaction_id)
        with self.session_factory() as session:
            session.add(
                GatewayEnterprisePlanPurchase(
                    paddle_transaction_id=transaction_id,
                    user_id=self.user.id,
                    api_key_id=self.gateway_key_id,
                    amount_nanos=amount_usd * main.NANOS_PER_USD,
                    max_active_keys=key_limit,
                    status="pending",
                )
            )
            session.commit(            )

    def test_billing_endpoint_serializes_records_with_expiring_sessions(self):
        self._pending_top_up()
        expiring_session_factory = sessionmaker(bind=self.engine)
        with (
            patch.object(main, "SessionLocal", expiring_session_factory),
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
        ):
            response = self.client.get("/account/billing")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json()["keys"],
            [
                {
                    "id": self.gateway_key_id,
                    "label": "Billing test key",
                    "is_active": True,
                }
            ],
        )
        top_up = response.json()["top_ups"][0]
        self.assertEqual(top_up["key_id"], self.gateway_key_id)
        self.assertEqual(top_up["key_label"], "Billing test key")
        self.assertEqual(top_up["amount_usd"], "5")
        self.assertEqual(top_up["status"], "pending")
        self.assertIsNone(top_up["completed_at"])

    def test_creates_owner_scoped_checkout_and_persists_pending_top_up(self):
        with (
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
            patch.object(
                main,
                "_create_paddle_transaction",
                return_value={
                    "id": "txn_test_checkout",
                    "checkout_url": "https://sandbox-checkout.paddle.com/test",
                },
            ) as create_transaction,
        ):
            response = self.client.post(
                "/account/billing/checkout",
                json={"api_key_id": self.gateway_key_id, "amount_usd": 25},
            )

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["amount_usd"], "25")
        self.assertEqual(
            response.json()["checkout_url"],
            "https://sandbox-checkout.paddle.com/test",
        )
        create_transaction.assert_called_once()
        self.assertEqual(
            create_transaction.call_args.args[-3:],
            (self.gateway_key_id, 25, None),
        )
        with self.session_factory() as session:
            top_up = session.query(GatewayPaddleTopUp).one()
            self.assertEqual(top_up.user_id, self.user.id)
            self.assertEqual(top_up.amount_nanos, 25 * main.NANOS_PER_USD)
            self.assertEqual(top_up.status, "pending")

    def test_paddle_checkout_accepts_https_default_payment_link_domain(self):
        paddle_response = requests.Response()
        paddle_response.status_code = 201
        paddle_response._content = json.dumps(
            {
                "data": {
                    "id": "txn_test_checkout",
                    "checkout": {
                        "url": "https://relay.example/pay?_ptxn=txn_test_checkout"
                    },
                }
            }
        ).encode()

        with patch("main.requests.post", return_value=paddle_response):
            result = main._create_paddle_transaction(
                self.paddle_config[1],
                self.paddle_config[2],
                self.paddle_config[3],
                self.user,
                self.gateway_key_id,
                5,
            )

        self.assertEqual(result["id"], "txn_test_checkout")
        self.assertEqual(
            result["checkout_url"],
            "https://relay.example/pay?_ptxn=txn_test_checkout",
        )

    def test_enterprise_checkout_marks_paid_key_limit_in_paddle_metadata(self):
        paddle_response = requests.Response()
        paddle_response.status_code = 201
        paddle_response._content = json.dumps(
            {
                "data": {
                    "id": "txn_enterprise_checkout",
                    "checkout": {
                        "url": "https://relay.example/pay?_ptxn=txn_enterprise_checkout"
                    },
                }
            }
        ).encode()

        with patch("main.requests.post", return_value=paddle_response) as post:
            main._create_paddle_transaction(
                self.paddle_config[1],
                self.paddle_config[2],
                self.paddle_config[3],
                self.user,
                self.gateway_key_id,
                100,
                200,
            )

        self.assertEqual(
            post.call_args.kwargs["json"]["custom_data"]["enterprise_key_limit"],
            "200",
        )

    def test_rejects_top_up_amount_outside_allowed_range(self):
        with patch.object(
            main, "_paddle_configuration", return_value=self.paddle_config
        ):
            response = self.client.post(
                "/account/billing/checkout",
                json={"api_key_id": self.gateway_key_id, "amount_usd": 4},
            )
        self.assertEqual(response.status_code, 422)

    def test_enterprise_checkout_persists_pending_plan_only_for_matching_price(self):
        with (
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
            patch.object(
                main,
                "_create_paddle_transaction",
                return_value={
                    "id": "txn_enterprise_200",
                    "checkout_url": "https://sandbox-checkout.paddle.com/enterprise",
                },
            ) as create_transaction,
        ):
            response = self.client.post(
                "/account/billing/checkout",
                json={
                    "api_key_id": self.gateway_key_id,
                    "amount_usd": 100,
                    "enterprise_key_limit": 200,
                },
            )

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(
            create_transaction.call_args.args[-3:],
            (self.gateway_key_id, 100, 200),
        )
        with self.session_factory() as session:
            purchase = session.query(GatewayEnterprisePlanPurchase).one()
            self.assertEqual(purchase.status, "pending")
            self.assertEqual(purchase.max_active_keys, 200)
            self.assertEqual(
                session.query(GatewayEnterpriseEntitlement).count(),
                0,
            )

    def test_enterprise_plan_price_mismatch_fails_before_creating_checkout(self):
        with (
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
            patch.object(main, "_create_paddle_transaction") as create_transaction,
        ):
            response = self.client.post(
                "/account/billing/checkout",
                json={
                    "api_key_id": self.gateway_key_id,
                    "amount_usd": 100,
                    "enterprise_key_limit": 1000,
                },
            )

        self.assertEqual(response.status_code, 400)
        create_transaction.assert_not_called()

    def test_paddle_checkout_error_logs_safe_code_and_request_id_only(self):
        private_detail = "customer-specific provider error detail"
        paddle_response = requests.Response()
        paddle_response.status_code = 400
        paddle_response._content = json.dumps(
            {
                "error": {
                    "code": "price_not_found",
                    "detail": private_detail,
                }
            }
        ).encode()
        paddle_error = requests.HTTPError(response=paddle_response)

        with (
            patch.object(
                main, "_paddle_configuration", return_value=self.paddle_config
            ),
            patch.object(
                main,
                "_create_paddle_transaction",
                side_effect=paddle_error,
            ),
            self.assertLogs("main", level="WARNING") as captured,
        ):
            response = self.client.post(
                "/account/billing/checkout",
                json={"api_key_id": self.gateway_key_id, "amount_usd": 5},
            )

        self.assertEqual(response.status_code, 502)
        self.assertNotIn("price_not_found", response.text)
        log_output = "\n".join(captured.output)
        self.assertIn("provider_error_code=price_not_found", log_output)
        self.assertIn(response.headers["x-request-id"], log_output)
        self.assertNotIn(private_detail, log_output)

    def test_verified_completion_credits_once_and_records_wallet_ledger(self):
        self._pending_top_up()

        response = self._post_completed_webhook(self._completion_event())
        duplicate = self._post_completed_webhook(self._completion_event())

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["credited"])
        self.assertFalse(response.json()["duplicate"])
        self.assertTrue(duplicate.json()["duplicate"])
        with self.session_factory() as session:
            wallet = session.query(GatewayAccountWallet).one()
            transaction = session.query(GatewayWalletTransaction).one()
            top_up = session.query(GatewayPaddleTopUp).one()
            self.assertEqual(wallet.balance_nanos, 5 * main.NANOS_PER_USD)
            self.assertEqual(transaction.kind, "paddle_top_up")
            self.assertEqual(transaction.amount_nanos, 5 * main.NANOS_PER_USD)
            self.assertEqual(top_up.status, "completed")

    def test_verified_completion_accepts_either_available_totals_container(self):
        for missing_totals in ("line_item", "transaction"):
            transaction_id = f"txn_test_missing_{missing_totals}_totals"
            self._pending_top_up(transaction_id=transaction_id)
            event = self._completion_event(transaction_id=transaction_id)
            if missing_totals == "line_item":
                event["data"]["items"][0].pop("totals")
            else:
                event["data"]["details"].pop("totals")

            with self.subTest(missing_totals=missing_totals):
                response = self._post_completed_webhook(event)

            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()["credited"])

        transaction_id = "txn_test_missing_all_totals"
        self._pending_top_up(transaction_id=transaction_id)
        event = self._completion_event(transaction_id=transaction_id)
        event["data"]["items"][0].pop("totals")
        event["data"]["details"].pop("totals")
        response = self._post_completed_webhook(event)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Paddle transaction totals are missing."
        )
        with self.session_factory() as session:
            wallet = session.query(GatewayAccountWallet).one()
            self.assertEqual(wallet.balance_nanos, 10 * main.NANOS_PER_USD)
            self.assertEqual(
                session.query(GatewayPaddleTopUp)
                .filter(GatewayPaddleTopUp.status == "pending")
                .count(),
                1,
            )

    def test_transaction_totals_take_precedence_over_line_item_totals(self):
        self._pending_top_up()
        event = self._completion_event()
        event["data"]["items"][0]["totals"]["subtotal"] = "100"

        response = self._post_completed_webhook(event)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["credited"])

    def test_top_up_validation_errors_identify_the_mismatch(self):
        cases = (
            (
                "quantity",
                "Paddle item quantity is outside the allowed top-up range.",
            ),
            (
                "amount",
                "Paddle credit amount does not match item quantity.",
            ),
            (
                "price_id",
                "Paddle item price does not match the configured credit price.",
            ),
        )
        for mismatch, expected_detail in cases:
            event = self._completion_event()
            if mismatch == "quantity":
                event["data"]["items"][0]["quantity"] = 4
                event["data"]["custom_data"]["credit_amount_usd"] = "4"
            elif mismatch == "amount":
                event["data"]["custom_data"]["credit_amount_usd"] = "19"
            else:
                event["data"]["items"][0]["price_id"] = "pri_other"

            with self.subTest(mismatch=mismatch):
                response = self._post_completed_webhook(event)

            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["detail"], expected_detail)

    def test_unknown_checkout_webhook_is_retryable_not_acknowledged(self):
        response = self._post_completed_webhook(self._completion_event())

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["retry-after"], "5")
        self.assertIn("retry", response.json()["detail"].lower())
        with self.session_factory() as session:
            self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)

    def test_enterprise_completion_credits_shared_wallet_and_unlocks_keys_once(self):
        self._pending_plan_purchase()
        event = self._completion_event(amount_usd=100)
        event["data"]["custom_data"]["enterprise_key_limit"] = "200"

        response = self._post_completed_webhook(event)
        duplicate = self._post_completed_webhook(event)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["credited"])
        self.assertTrue(duplicate.json()["duplicate"])
        with self.session_factory() as session:
            wallet = session.query(GatewayAccountWallet).one()
            entitlement = session.query(GatewayEnterpriseEntitlement).one()
            purchase = session.query(GatewayEnterprisePlanPurchase).one()
            self.assertEqual(wallet.balance_nanos, 100 * main.NANOS_PER_USD)
            self.assertEqual(entitlement.max_active_keys, 200)
            self.assertEqual(purchase.status, "completed")

    def test_rejects_invalid_paddle_signature_without_crediting_wallet(self):
        self._pending_top_up()
        raw_body = json.dumps(self._completion_event()).encode()
        with patch.object(
            main, "_paddle_configuration", return_value=self.paddle_config
        ):
            response = self.client.post(
                "/webhooks/paddle",
                content=raw_body,
                headers={"Paddle-Signature": "ts=1800000000;h1=invalid"},
            )
        self.assertEqual(response.status_code, 401)
        with self.session_factory() as session:
            self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)

    def test_rejects_checkout_metadata_mismatch_without_crediting_wallet(self):
        self._pending_top_up()
        event = self._completion_event()
        event["data"]["items"][0]["quantity"] = 50

        response = self._post_completed_webhook(event)

        self.assertEqual(response.status_code, 400)
        with self.session_factory() as session:
            self.assertEqual(
                session.query(GatewayAccountWallet).one().balance_nanos, 0
            )
            self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)

    def test_rejects_paddle_subtotal_mismatch_without_crediting_wallet(self):
        self._pending_top_up()
        event = self._completion_event()
        event["data"]["items"][0]["totals"]["subtotal"] = "5000"
        event["data"]["details"]["totals"]["subtotal"] = "5000"

        response = self._post_completed_webhook(event)

        self.assertEqual(response.status_code, 400)
        self.assertIn("amount does not match", response.json()["detail"])
        with self.session_factory() as session:
            self.assertEqual(session.query(GatewayAccountWallet).one().balance_nanos, 0)
            self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)

    def test_customer_can_submit_bounded_feedback(self):
        response = self.client.post(
            "/account/feedback",
            json={
                "category": "idea",
                "message": "Please add a model usage export.",
            },
        )

        self.assertEqual(response.status_code, 201, response.text)
        with self.session_factory() as session:
            feedback = session.query(GatewayFeedback).one()
            self.assertEqual(feedback.user_id, self.user.id)
            self.assertEqual(feedback.category, "idea")
            self.assertEqual(feedback.message, "Please add a model usage export.")


if __name__ == "__main__":
    unittest.main()
