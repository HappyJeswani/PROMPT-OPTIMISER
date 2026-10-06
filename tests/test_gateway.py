import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from models import Base, GatewayAPIKey, GatewayUsageEvent, User, hash_api_key


class FakeUpstreamResponse:
    status_code = 200

    @staticmethod
    def json():
        return {
            "id": "test-completion",
            "choices": [{"message": {"content": "Sorted."}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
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
        sent = FakeAsyncClient.captured_request
        self.assertIsNotNone(sent)
        self.assertEqual(sent["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent["headers"]["Authorization"], "Bearer test-provider-key")
        self.assertEqual(sent["payload"]["model"], "openai/gpt-oss-20b")
        sent_text = sent["payload"]["messages"][-1]["content"]
        self.assertNotIn(secret, sent_text)
        self.assertIn("[REDACTED]", sent_text)
        self.assertFalse(sent_text.startswith("Hi"))
        self.record_usage_mock.assert_called_once_with(
            1, "completed", 200, "openai/gpt-oss-20b", "low", 104, 22
        )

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
            },
        )
        self.assertEqual(sum(day["requests"] for day in data["daily"]), 3)
        self.assertEqual(data["models"], [{"model": "openai/gpt-oss-20b", "requests": 2}])

    def test_analytics_rejects_unsupported_period(self):
        response = self.client.get("/analytics?days=14")
        self.assertEqual(response.status_code, 400)

    def test_usage_writer_persists_reported_counts(self):
        main.record_usage(
            self.api_key_id,
            "completed",
            200,
            "openai/gpt-oss-20b",
            "low",
            33,
            9,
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

    def test_frontend_origin_can_call_analytics_from_browser(self):
        response = self.client.options(
            "/analytics?days=7",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-api-key",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:3000",
        )


if __name__ == "__main__":
    unittest.main()
