import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from models import (
    Base,
    FirebaseAccount,
    GatewayAPIKey,
    GatewayAccountWallet,
    GatewayChargeEstimate,
    GatewayDemoKey,
    GatewayEnterprisePlanPurchase,
    GatewayFeedback,
    GatewayOptimizerBypassEvent,
    GatewayOwnerAuditLog,
    GatewayUsageEvent,
    GatewayWallet,
    GatewayWalletReservation,
    GatewayWalletTransaction,
    User,
    hash_api_key,
)

OWNER_EMAIL = "owner@example.invalid"
CUSTOMER_EMAIL = "customer@example.invalid"


class OwnerDashboardTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.session_factory() as session:
            owner = User(email=OWNER_EMAIL)
            customer = User(email=CUSTOMER_EMAIL)
            session.add_all([owner, customer])
            session.flush()
            self.owner_id, self.customer_id = owner.id, customer.id
            session.add(FirebaseAccount(user_id=owner.id, firebase_uid="owner-uid"))
            session.add(FirebaseAccount(user_id=customer.id, firebase_uid="customer-uid"))
            key = GatewayAPIKey(
                user_id=customer.id,
                hashed_key=hash_api_key("customer-secret"),
                label="main",
                token_balance=0,
                is_active=True,
            )
            session.add(key)
            session.flush()
            self.key_id = key.id
            session.add(
                GatewayAccountWallet(
                    user_id=customer.id, balance_nanos=5_000_000_000, reserved_nanos=0
                )
            )
            session.add(
                GatewayUsageEvent(api_key_id=key.id, outcome="success", status_code=200)
            )
            session.add(
                GatewayFeedback(
                    user_id=customer.id, category="bug", message="Something is broken."
                )
            )
            session.commit()
        patches = [
            patch.object(main, "SessionLocal", self.session_factory),
            patch.dict(main.os.environ, {"OWNER_EMAILS": OWNER_EMAIL}),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.identity = {"firebase_uid": "owner-uid", "email": OWNER_EMAIL}
        main.app.dependency_overrides[main.verify_firebase_user] = lambda: self.identity
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(self.engine.dispose)
        self.client = TestClient(main.app)

    def test_non_owner_is_forbidden(self):
        self.identity = {"firebase_uid": "customer-uid", "email": CUSTOMER_EMAIL}
        self.assertEqual(self.client.get("/owner/overview").status_code, 403)
        self.assertEqual(self.client.get("/owner/users").status_code, 403)

    def test_owner_access_disabled_without_configuration(self):
        with patch.dict(main.os.environ, {"OWNER_EMAILS": ""}):
            self.assertEqual(self.client.get("/owner/me").status_code, 403)

    def test_overview_and_user_list(self):
        overview = self.client.get("/owner/overview").json()
        self.assertEqual(overview["users"]["total"], 2)
        self.assertEqual(overview["requests"]["last_7d"], 1)
        self.assertEqual(overview["money"]["customer_balances_usd"], "5")
        self.assertEqual(overview["optimizer_bypasses_24h"]["count"], 0)
        listing = self.client.get("/owner/users", params={"q": "customer"}).json()
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["users"][0]["active_keys"], 1)
        self.assertEqual(listing["users"][0]["requests_30d"], 1)
        detail = self.client.get(f"/owner/users/{self.customer_id}").json()
        self.assertEqual(detail["wallet"]["available_usd"], "5")

    def test_overview_reports_recent_optimizer_bypasses_without_prompt_text(self):
        self.assertNotIn(
            "prompt",
            GatewayOptimizerBypassEvent.__table__.columns.keys(),
        )
        with self.session_factory() as session:
            session.add(
                GatewayOptimizerBypassEvent(
                    api_key_id=self.key_id,
                    failure_type="HTTPError",
                    failure_stage="complexity classification",
                    status_code=429,
                )
            )
            session.commit()

        bypass = self.client.get("/owner/overview").json()[
            "optimizer_bypasses_24h"
        ]
        self.assertEqual(bypass["count"], 1)
        self.assertEqual(
            bypass["latest"]["failure_type"],
            "HTTPError",
        )
        self.assertEqual(
            bypass["latest"]["failure_stage"],
            "complexity classification",
        )
        self.assertEqual(bypass["latest"]["status_code"], 429)
        self.assertIsNotNone(bypass["latest"]["at"])

    def test_owner_wallet_views_include_unmigrated_legacy_balances(self):
        with self.session_factory() as session:
            session.query(GatewayAccountWallet).filter(
                GatewayAccountWallet.user_id == self.customer_id
            ).delete()
            session.add(
                GatewayWallet(
                    api_key_id=self.key_id,
                    balance_nanos=5_000_000_000,
                    reserved_nanos=1_000_000_000,
                )
            )
            session.commit()

        overview = self.client.get("/owner/overview").json()
        self.assertEqual(overview["money"]["customer_balances_usd"], "5")
        self.assertEqual(overview["money"]["reserved_usd"], "1")
        listing = self.client.get(
            "/owner/users", params={"q": "customer"}
        ).json()["users"][0]
        self.assertEqual(listing["available_balance_usd"], "4")
        detail = self.client.get(f"/owner/users/{self.customer_id}").json()
        self.assertEqual(detail["wallet"]["balance_usd"], "5")
        self.assertEqual(detail["wallet"]["reserved_usd"], "1")
        self.assertEqual(detail["wallet"]["available_usd"], "4")

    def test_enterprise_plan_purchases_appear_in_payment_views(self):
        with self.session_factory() as session:
            session.add(
                GatewayEnterprisePlanPurchase(
                    paddle_transaction_id="txn_enterprise_100",
                    user_id=self.customer_id,
                    api_key_id=self.key_id,
                    amount_nanos=100_000_000_000,
                    max_active_keys=200,
                    status="pending",
                )
            )
            session.commit()

        payments = self.client.get(
            "/owner/payments", params={"status": "pending"}
        ).json()
        self.assertEqual(payments["total"], 1)
        self.assertEqual(payments["items"][0]["type"], "enterprise_plan")
        self.assertEqual(payments["items"][0]["type_label"], "Enterprise plan (200 keys)")
        detail = self.client.get(f"/owner/users/{self.customer_id}").json()
        self.assertEqual(detail["enterprise_purchases"][0]["transaction_id"], "txn_enterprise_100")

    def test_owner_can_create_list_and_revoke_limited_demo_key(self):
        created = self.client.post(
            "/owner/demo-keys", json={"label": "Conference demo"}
        )
        self.assertEqual(created.status_code, 201, created.text)
        result = created.json()
        self.assertTrue(result["api_key"].startswith("gw_"))
        self.assertEqual(result["max_usage_usd"], "5")
        self.assertEqual(result["requests_per_minute"], 20)
        with self.session_factory() as session:
            key = session.query(GatewayAPIKey).filter_by(id=result["api_key_id"]).one()
            demo = session.query(GatewayDemoKey).filter_by(api_key_id=key.id).one()
            self.assertNotEqual(key.hashed_key, result["api_key"])
            self.assertEqual(demo.max_usage_nanos, 5_000_000_000)
            self.assertAlmostEqual(
                (demo.expires_at - demo.created_at).total_seconds(),
                main.timedelta(days=30).total_seconds(),
                delta=1,
            )

        with patch.object(main, "consume_rate_limit", return_value=(1, 20)) as limited:
            import asyncio
            from starlette.requests import Request

            auth = asyncio.run(
                main.verify_api_key(
                    Request(
                        {
                            "type": "http",
                            "headers": [
                                (b"x-api-key", result["api_key"].encode("ascii"))
                            ],
                        }
                    )
                )
            )
        self.assertTrue(auth["is_demo"])
        limited.assert_called_once_with(result["api_key_id"], limit=20)

        listed = self.client.get("/owner/demo-keys").json()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("api_key", listed[0])
        self.assertEqual(listed[0]["remaining_usage_usd"], "5")
        self.assertEqual(
            self.client.post(
                f"/owner/demo-keys/{result['api_key_id']}/revoke", json={}
            ).status_code,
            200,
        )
        with self.session_factory() as session:
            key = session.query(GatewayAPIKey).filter_by(id=result["api_key_id"]).one()
            self.assertFalse(key.is_active)

    def test_demo_key_requires_caller_provider_key(self):
        created = self.client.post("/owner/demo-keys", json={}).json()
        with patch.object(main, "consume_rate_limit", return_value=(1, 20)):
            response = self.client.post(
                "/v1/messages",
                headers={"x-api-key": created["api_key"]},
                json={},
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("caller's own Anthropic API key", response.json()["detail"])

    def test_demo_key_cannot_use_openai_compatible_endpoint(self):
        created = self.client.post("/owner/demo-keys", json={}).json()
        with patch.object(main, "consume_rate_limit", return_value=(1, 20)):
            response = self.client.post(
                "/v1/chat/completions",
                headers={
                    "x-api-key": created["api_key"],
                    "x-provider": "groq",
                    "x-provider-api-key": "caller-owned-test-key",
                },
                json={"messages": [{"role": "user", "content": "Hello"}]},
            )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Anthropic Messages", response.json()["detail"])

    def test_demo_key_rejects_requests_after_expiration(self):
        created = self.client.post("/owner/demo-keys", json={}).json()
        with self.session_factory() as session:
            demo = session.query(GatewayDemoKey).filter_by(
                api_key_id=created["api_key_id"]
            ).one()
            demo.expires_at = main.datetime.now(main.timezone.utc).replace(
                tzinfo=None
            ) - main.timedelta(seconds=1)
            session.commit()

        with patch.object(main, "consume_rate_limit") as limited:
            import asyncio
            from fastapi import HTTPException
            from starlette.requests import Request

            with self.assertRaises(HTTPException) as caught:
                asyncio.run(
                    main.verify_api_key(
                        Request(
                            {
                                "type": "http",
                                "headers": [
                                    (b"x-api-key", created["api_key"].encode("ascii"))
                                ],
                            }
                        )
                    )
                )
        self.assertEqual(caught.exception.status_code, 403)
        limited.assert_not_called()

    def test_cors_preflight_allows_key_revocation(self):
        response = self.client.options(
            "/account/keys/1",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "DELETE",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("DELETE", response.headers["access-control-allow-methods"])

    def test_demo_usage_is_capped_metered_and_not_wallet_billed(self):
        with self.session_factory() as session:
            key = GatewayAPIKey(
                user_id=self.owner_id,
                hashed_key=hash_api_key("demo-settlement-key"),
                label="DEMO: test",
                token_balance=0,
                is_active=True,
            )
            session.add(key)
            session.flush()
            api_key_id = key.id
            session.add(
                GatewayDemoKey(
                    api_key_id=api_key_id,
                    created_by_email=OWNER_EMAIL,
                    max_usage_nanos=5_000_000_000,
                    expires_at=main.datetime.now(main.timezone.utc).replace(
                        tzinfo=None
                    )
                    + main.timedelta(days=30),
                )
            )
            session.commit()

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
            reservation_id = main.reserve_wallet_charge(
                api_key_id, {}, 1, "anthropic/claude-sonnet"
            )
            self.assertIsNotNone(reservation_id)
            main.record_usage(
                api_key_id,
                "completed",
                200,
                "anthropic/claude-sonnet",
                "medium",
                1000,
                200,
                provider_input_tokens=1000,
                provider_output_tokens=200,
                wallet_reservation_id=reservation_id,
            )

        with self.session_factory() as session:
            demo = session.query(GatewayDemoKey).filter_by(api_key_id=api_key_id).one()
            self.assertEqual(demo.spent_nanos, 700_000)
            self.assertEqual(demo.reserved_nanos, 0)
            reservation = session.query(GatewayWalletReservation).one()
            self.assertEqual(reservation.state, "settled")
            estimate = session.query(GatewayChargeEstimate).one()
            self.assertEqual(estimate.estimated_fee_nanos, 700_000)
            self.assertFalse(estimate.is_billable)
            self.assertEqual(
                session.query(GatewayAccountWallet)
                .filter_by(user_id=self.owner_id)
                .count(),
                0,
            )
            self.assertEqual(session.query(GatewayWalletTransaction).count(), 0)

    def test_demo_key_reservation_enforces_usage_cap(self):
        with self.session_factory() as session:
            key = GatewayAPIKey(
                user_id=self.owner_id,
                hashed_key=hash_api_key("demo-cap-key"),
                label="DEMO: cap",
                token_balance=0,
                is_active=True,
            )
            session.add(key)
            session.flush()
            session.add(
                GatewayDemoKey(
                    api_key_id=key.id,
                    created_by_email=OWNER_EMAIL,
                    max_usage_nanos=1_000_000,
                    expires_at=main.datetime.now(main.timezone.utc).replace(
                        tzinfo=None
                    )
                    + main.timedelta(days=30),
                )
            )
            api_key_id = key.id
            session.commit()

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
            reservation_id = main.reserve_wallet_charge(
                api_key_id, {}, 1, "anthropic/claude-sonnet"
            )
        self.assertIsNone(reservation_id)
        with self.session_factory() as session:
            demo = session.query(GatewayDemoKey).filter_by(api_key_id=api_key_id).one()
            self.assertEqual(demo.reserved_nanos, 0)

    def test_demo_wallet_endpoint_does_not_disclose_owner_wallet_balance(self):
        with self.session_factory() as session:
            key = GatewayAPIKey(
                user_id=self.owner_id,
                hashed_key=hash_api_key("demo-private-wallet-key"),
                label="DEMO: privacy",
                token_balance=0,
                is_active=True,
            )
            session.add(key)
            session.flush()
            session.add(
                GatewayDemoKey(
                    api_key_id=key.id,
                    created_by_email=OWNER_EMAIL,
                    max_usage_nanos=5_000_000_000,
                    expires_at=main.datetime.now(main.timezone.utc).replace(
                        tzinfo=None
                    )
                    + main.timedelta(days=30),
                )
            )
            session.add(
                GatewayAccountWallet(
                    user_id=self.owner_id,
                    balance_nanos=900_000_000_000,
                    reserved_nanos=0,
                )
            )
            session.commit()
            raw_key = "demo-private-wallet-key"

        with patch.object(main, "consume_rate_limit", return_value=(1, 20)):
            response = self.client.get("/wallet", headers={"x-api-key": raw_key})
        self.assertEqual(response.status_code, 200, response.text)
        wallet = response.json()
        self.assertTrue(wallet["demo_key"])
        self.assertEqual(wallet["available_usd"], "5")
        self.assertNotIn("900", response.text)

    def test_suspension_blocks_client_and_is_reversible(self):
        response = self.client.post(
            f"/owner/users/{self.customer_id}/suspension",
            json={"suspended": True, "reason": "abuse"},
        )
        self.assertEqual(response.status_code, 200)
        import asyncio
        from fastapi import HTTPException, Request

        scope = {
            "type": "http",
            "headers": [(b"x-api-key", b"customer-secret")],
        }
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(main.verify_api_key(Request(scope)))
        self.assertEqual(caught.exception.status_code, 403)
        self.client.post(
            f"/owner/users/{self.customer_id}/suspension",
            json={"suspended": False, "reason": ""},
        )
        result = asyncio.run(main.verify_api_key(Request(scope)))
        self.assertEqual(result["client_id"], self.key_id)

    def test_owner_cannot_suspend_self(self):
        response = self.client.post(
            f"/owner/users/{self.owner_id}/suspension",
            json={"suspended": True, "reason": "oops"},
        )
        self.assertEqual(response.status_code, 409)

    def test_balance_adjustment_and_audit(self):
        url = f"/owner/users/{self.customer_id}/balance"
        ok = self.client.post(
            url, json={"direction": "credit", "amount_usd": "2.5", "reason": "goodwill"}
        )
        self.assertEqual(ok.json()["balance_usd"], "7.5")
        too_much = self.client.post(
            url, json={"direction": "debit", "amount_usd": "100", "reason": "too much"}
        )
        self.assertEqual(too_much.status_code, 409)
        with self.session_factory() as session:
            actions = [row.action for row in session.query(GatewayOwnerAuditLog)]
        self.assertEqual(actions, ["owner_credit"])

    def test_key_limit_and_key_revocation(self):
        self.assertEqual(
            self.client.post(
                f"/owner/users/{self.customer_id}/key-limit", json={"max_active_keys": 50}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/owner/users/{self.customer_id}/keys/{self.key_id}",
                json={"is_active": False},
            ).status_code,
            200,
        )
        detail = self.client.get(f"/owner/users/{self.customer_id}").json()
        self.assertEqual(detail["max_active_keys"], 50)
        self.assertFalse(detail["keys"][0]["is_active"])

    def test_rate_limit_override_applies_and_resets(self):
        url = f"/owner/users/{self.customer_id}/rate-limit"
        self.assertEqual(
            self.client.post(url, json={"requests_per_minute": 2}).status_code, 200
        )
        with self.session_factory() as session:
            self.assertEqual(main.owner_ops.rate_limit_override(session, self.customer_id), 2)
        self.client.post(url, json={"requests_per_minute": None})
        with self.session_factory() as session:
            self.assertIsNone(main.owner_ops.rate_limit_override(session, self.customer_id))
        self.assertEqual(
            self.client.post(url, json={"requests_per_minute": 0}).status_code, 422
        )

    def test_payments_activity_and_csv(self):
        self.assertEqual(self.client.get("/owner/payments").json()["total"], 0)
        activity = self.client.get("/owner/activity").json()
        self.assertEqual(activity["total"], 1)
        self.assertEqual(activity["items"][0]["email"], CUSTOMER_EMAIL)
        self.assertEqual(
            self.client.get("/owner/activity", params={"errors_only": True}).json()["total"],
            0,
        )
        response = self.client.get("/owner/users.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn(CUSTOMER_EMAIL, response.text)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertEqual(self.client.get("/owner/overview").json()["models_30d"][0]["requests"], 1)

    def test_csv_cells_neutralise_formulas(self):
        self.assertEqual(main.owner_ops._csv_cell("=HYPERLINK(1)"), "\"'=HYPERLINK(1)\"")

    def test_feedback_inbox(self):
        items = self.client.get("/owner/feedback").json()["items"]
        self.assertEqual(len(items), 1)
        self.client.post(f"/owner/feedback/{items[0]['id']}", json={"is_resolved": True})
        self.assertEqual(self.client.get("/owner/feedback").json()["total"], 0)
        self.assertEqual(
            self.client.get("/owner/feedback", params={"state": "resolved"}).json()["total"],
            1,
        )


if __name__ == "__main__":
    unittest.main()
