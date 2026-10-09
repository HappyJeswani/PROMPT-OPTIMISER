import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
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
    GatewayUsageEvent,
    GatewayWallet,
    GatewayWalletReservation,
    GatewayWalletTransaction,
    GroqOptimizerMonthlyBudget,
    User,
    hash_api_key,
)


class FakeUpstreamResponse:
    status_code = 200

    @staticmethod
    def json():
        return {
            "id": "test-completion",
            "choices": [{"message": {"content": "Sorted."}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }


class FakeAnthropicUpstreamResponse:
    status_code = 200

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
    text = ""

    async def aread(self):
        return b""

    async def aiter_bytes(self):
        yield (
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":80}}}\n\n'
        )
        yield (
            b'event: message_delta\n'
            b'data: {"type":"message_delta","usage":{"output_tokens":9}}\n\n'
            b'data: [DONE]\n\n'
        )


class FakeAnthropicStreamingClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def build_request(self, method, url, headers, json):
        return {"method": method, "url": url, "headers": headers, "payload": json}

    async def send(self, _request, stream=False):
        return FakeAnthropicStreamingResponse()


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
        self.wallet_reserve_patch = patch.object(
            main, "reserve_wallet_charge", return_value="test-reservation"
        )
        self.wallet_reserve_mock = self.wallet_reserve_patch.start()
        self.addCleanup(self.wallet_reserve_patch.stop)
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
    @patch.object(main, "UPSTREAM_KEYS", {"groq": "test-provider-key"})
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_post_runs_pipeline_and_sends_sanitized_prompt_upstream(
        self, _available_models, _analysis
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
    @patch.object(main, "UPSTREAM_KEYS", {"groq": "test-provider-key"})
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_insufficient_wallet_blocks_final_provider_call(
        self, _available_models, _analysis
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
    @patch.object(main, "UPSTREAM_KEYS", {"groq": "test-provider-key"})
    @patch.object(main.httpx, "AsyncClient", FakeAsyncClient)
    def test_ambiguity_guardrail_stops_before_upstream_call(
        self, _analysis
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
    def test_does_not_forward_if_required_prompt_analysis_fails(self, _analysis):
        response = self.client.post(
            "/v1/messages",
            json={"messages": [{"role": "user", "content": "Please answer."}]},
        )
        self.assertEqual(response.status_code, 503)
        self.assertIn("request was not forwarded", response.json()["detail"])
        self.assertIsNone(FakeAsyncClient.captured_request)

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

    def test_chat_request_is_rejected_when_monthly_optimizer_budget_is_exhausted(
        self,
    ):
        FakeAsyncClient.captured_request = None
        with patch.object(main, "reserve_optimizer_budget", return_value=None):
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

        self.assertEqual(response.status_code, 429, response.text)
        self.assertIn("monthly Groq optimizer budget", response.json()["detail"])
        self.assertIn("retry-after", response.headers)
        self.assertIsNone(FakeAsyncClient.captured_request)
        session = self.session_factory()
        event = (
            session.query(GatewayUsageEvent)
            .filter(GatewayUsageEvent.api_key_id == self.api_key_id)
            .order_by(GatewayUsageEvent.id.desc())
            .first()
        )
        self.assertEqual((event.outcome, event.status_code), ("failed", 429))
        session.close()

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
        session.add(GatewayWallet(api_key_id=self.api_key_id, balance_nanos=4_000_000))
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
        wallet = session.query(GatewayWallet).one()
        self.assertEqual(wallet.balance_nanos, 4_000_000)
        self.assertEqual(wallet.reserved_nanos, 2_050_000)
        session.close()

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
                GatewayWallet(api_key_id=api_key_id, balance_nanos=3_000_000)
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
            wallet = session.query(GatewayWallet).one()
            self.assertEqual(wallet.reserved_nanos, 2_050_000)
            self.assertGreaterEqual(
                wallet.balance_nanos - wallet.reserved_nanos, 0
            )
            session.close()
            engine.dispose()

    def test_wallet_settlement_charges_final_provider_usage_and_releases_remainder(self):
        session = self.session_factory()
        session.add(
            GatewayWallet(
                api_key_id=self.api_key_id,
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
        wallet = session.query(GatewayWallet).one()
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
            analytics.json()["recent"][0]["charged_gateway_fee_usd"], "0.0007"
        )

    def test_failed_upstream_request_releases_wallet_reservation_without_charge(self):
        session = self.session_factory()
        session.add(
            GatewayWallet(
                api_key_id=self.api_key_id,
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
        wallet = session.query(GatewayWallet).one()
        reservation = session.query(GatewayWalletReservation).one()
        self.assertEqual(wallet.balance_nanos, 5_000_000)
        self.assertEqual(wallet.reserved_nanos, 0)
        self.assertEqual(reservation.state, "released")
        self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)
        session.close()

    def test_success_without_reported_usage_keeps_funds_reserved_for_reconciliation(self):
        session = self.session_factory()
        session.add(
            GatewayWallet(
                api_key_id=self.api_key_id,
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
        wallet = session.query(GatewayWallet).one()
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


if __name__ == "__main__":
    unittest.main()
