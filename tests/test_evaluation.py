import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock, patch

from evals import run_model_routing_eval as evaluation


class RoutingEvaluationTests(unittest.TestCase):
    def test_gateway_origin_does_not_include_url_credentials_or_query(self):
        origin = evaluation.gateway_origin(
            "https://user:password@gateway.example:8443/path?token=secret"
        )

        self.assertEqual(origin, "https://gateway.example:8443")

    def test_gateway_origin_rejects_non_http_urls(self):
        with self.assertRaisesRegex(ValueError, "absolute HTTP or HTTPS"):
            evaluation.gateway_origin("file:///tmp/gateway")

    def test_loads_benchmark_cases_and_expected_review_criteria(self):
        cases = evaluation.load_cases()

        self.assertGreaterEqual(len(cases), 6)
        self.assertEqual(
            {case["expected_tier"] for case in cases},
            {"low", "medium", "high"},
        )
        self.assertTrue(all(case["review_criteria"] for case in cases))

    def test_rejects_malformed_benchmark_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            path.write_text(json.dumps([{"id": "incomplete"}]), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Each case needs"):
                evaluation.load_cases(path)

    def test_estimates_cost_only_with_model_and_reported_usage(self):
        prices = {"provider/model": (Decimal("0.5"), Decimal("1.5"))}

        cost = evaluation.estimated_cost_usd(
            "provider/model",
            {"prompt_tokens": 1000, "completion_tokens": 100},
            prices,
        )
        missing_usage = evaluation.estimated_cost_usd(
            "provider/model", {"prompt_tokens": 1000}, prices
        )
        unknown_model = evaluation.estimated_cost_usd(
            "other/model",
            {"prompt_tokens": 1000, "completion_tokens": 100},
            prices,
        )

        self.assertEqual(cost, "0.00065")
        self.assertIsNone(missing_usage)
        self.assertIsNone(unknown_model)

    def test_estimates_gateway_service_fee_at_configured_rates(self):
        fee = evaluation.estimated_gateway_fee_usd(
            {"input_tokens": 1_000_000, "output_tokens": 1_000_000},
            Decimal("0.50"),
            Decimal("1.00"),
        )
        missing_output = evaluation.estimated_gateway_fee_usd(
            {"input_tokens": 1_000_000},
            Decimal("0.50"),
            Decimal("1.00"),
        )

        self.assertEqual(fee, "1.50")
        self.assertIsNone(missing_output)

    def test_reads_gateway_service_rates_from_environment(self):
        with patch.dict(
            "os.environ",
            {
                "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
            },
        ):
            self.assertEqual(
                evaluation.gateway_service_prices(),
                (Decimal("0.50"), Decimal("1.00")),
            )

    def test_gateway_service_rates_must_be_configured_together(self):
        with patch.dict(
            "os.environ",
            {
                "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "",
            },
        ):
            with self.assertRaisesRegex(ValueError, "Set both"):
                evaluation.gateway_service_prices()

    @patch.object(evaluation.requests, "post")
    def test_runs_cases_and_records_model_usage_latency_and_review_rubric(self, post):
        response = Mock()
        response.raise_for_status = Mock()
        response.json.return_value = {
            "model": "provider/model",
            "choices": [
                {"message": {"content": "Here is the benchmark answer."}}
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4},
        }
        response.headers = {
            "x-gateway-optimizer-input-tokens": "15",
            "x-gateway-optimizer-output-tokens": "6",
        }
        post.return_value = response
        cases = [
            {
                "id": "test-case",
                "expected_tier": "low",
                "prompt": "A generic test prompt.",
                "review_criteria": ["The answer is relevant."],
            }
        ]

        report = evaluation.run_evaluation(
            "https://gateway.example",
            "gateway-secret",
            "openai",
            "provider-secret",
            cases,
            {"provider/model": (Decimal("1"), Decimal("2"))},
        )

        self.assertEqual(post.call_count, 1)
        self.assertEqual(
            post.call_args.kwargs["headers"]["x-api-key"], "gateway-secret"
        )
        self.assertEqual(
            post.call_args.kwargs["headers"]["x-provider-api-key"],
            "provider-secret",
        )
        result = report["results"][0]
        self.assertEqual(result["selected_model"], "provider/model")
        self.assertEqual(result["usage"]["prompt_tokens"], 10)
        self.assertEqual(result["estimated_cost_usd"], "0.000018")
        self.assertEqual(
            result["optimizer_usage"], {"input_tokens": 15, "output_tokens": 6}
        )
        self.assertEqual(result["review_criteria"], cases[0]["review_criteria"])
        self.assertIsNone(result["human_quality_score"])
        self.assertNotIn("gateway-secret", json.dumps(report))
        self.assertNotIn("provider-secret", json.dumps(report))

    @patch.object(evaluation.requests, "post")
    def test_anthropic_uses_messages_protocol_and_extracts_text_usage(self, post):
        response = Mock()
        response.raise_for_status = Mock()
        response.json.return_value = {
            "id": "msg_test",
            "model": "claude-haiku-current",
            "content": [
                {"type": "thinking", "thinking": "internal"},
                {"type": "text", "text": "First part."},
                {"type": "text", "text": "Second part."},
            ],
            "usage": {"input_tokens": 18, "output_tokens": 7},
        }
        post.return_value = response

        report = evaluation.run_evaluation(
            "https://gateway.example/",
            "gateway-secret",
            "anthropic",
            "anthropic-secret",
            [
                {
                    "id": "claude-case",
                    "expected_tier": "low",
                    "prompt": "A generic test prompt.",
                    "review_criteria": ["The answer is relevant."],
                }
            ],
            {"claude-haiku-current": (Decimal("0.8"), Decimal("4"))},
        )

        self.assertEqual(
            post.call_args.args[0],
            "https://gateway.example/v1/messages",
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["max_tokens"],
            1024,
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["model"],
            "gateway-router",
        )
        result = report["results"][0]
        self.assertEqual(result["selected_model"], "claude-haiku-current")
        self.assertEqual(result["answer"], "First part.\nSecond part.")
        self.assertEqual(
            result["estimated_cost_usd"],
            "0.0000424",
        )
        self.assertNotIn("gateway-secret", json.dumps(report))
        self.assertNotIn("anthropic-secret", json.dumps(report))
        self.assertNotIn("internal", result["answer"])

    @patch.object(evaluation.requests, "post")
    def test_paired_claude_compares_same_model_and_reports_input_and_cost_savings(
        self, post
    ):
        optimized = Mock()
        optimized.raise_for_status = Mock()
        optimized.json.return_value = {
            "model": "claude-sonnet-current",
            "content": [{"type": "text", "text": "Optimized answer"}],
            "usage": {"input_tokens": 18, "output_tokens": 8},
        }
        optimized.headers = {
            "x-gateway-optimizer-input-tokens": "100",
            "x-gateway-optimizer-output-tokens": "20",
        }
        baseline = Mock()
        baseline.raise_for_status = Mock()
        baseline.json.return_value = {
            "model": "claude-sonnet-current",
            "content": [{"type": "text", "text": "Baseline answer"}],
            "usage": {"input_tokens": 20, "output_tokens": 10},
        }
        baseline.headers = {}
        post.side_effect = [optimized, baseline]
        case = {
            "id": "paired-case",
            "expected_tier": "medium",
            "prompt": "Original prompt.",
            "review_criteria": ["Both answers satisfy the request."],
        }

        with patch.dict(
            "os.environ",
            {
                "GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS": "0.50",
                "GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS": "1.00",
            },
        ):
            report = evaluation.run_evaluation(
                "https://gateway.example",
                "gateway-secret",
                "anthropic",
                "anthropic-secret",
                [case],
                {
                    "claude-sonnet-current": (Decimal("2"), Decimal("10")),
                    "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.30")),
                },
                paired_claude=True,
            )

        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[0].args[0],
            "https://gateway.example/v1/messages",
        )
        self.assertEqual(
            post.call_args_list[1].args[0],
            "https://api.anthropic.com/v1/messages",
        )
        baseline_payload = post.call_args_list[1].kwargs["json"]
        self.assertEqual(baseline_payload["model"], "claude-sonnet-current")
        self.assertEqual(
            baseline_payload["messages"],
            [{"role": "user", "content": "Original prompt."}],
        )
        result = report["results"][0]
        self.assertEqual(
            result["comparison"]["input_token_reduction_percent"], "10.00"
        )
        self.assertEqual(result["comparison"]["baseline_provider_cost_usd"], "0.00014")
        self.assertEqual(result["comparison"]["optimized_provider_cost_usd"], "0.000116")
        self.assertEqual(
            result["comparison"]["gross_provider_cost_savings_usd"], "0.000024"
        )
        self.assertEqual(
            result["comparison"]["provider_cost_reduction_percent"], "17.14"
        )
        self.assertEqual(
            result["comparison"]["estimated_optimizer_cost_usd"], "0.0000135"
        )
        self.assertEqual(
            result["comparison"]["estimated_gateway_service_fee_usd"],
            "0.000017",
        )
        self.assertEqual(
            result["comparison"]["estimated_client_net_savings_usd"],
            "0.000007",
        )
        self.assertEqual(report["summary"]["paired_cases"], 1)
        self.assertEqual(
            report["summary"]["weighted_input_token_reduction_percent"], "10.00"
        )
        self.assertEqual(
            report["summary"]["gross_provider_cost_savings_usd"], "0.000024"
        )
        self.assertEqual(
            report["summary"]["estimated_optimizer_cost_usd"], "0.0000135"
        )
        self.assertEqual(
            report["summary"]["gross_savings_less_optimizer_cost_usd"],
            "0.0000105",
        )
        self.assertEqual(
            report["summary"]["estimated_gateway_service_fee_usd"], "0.000017"
        )
        self.assertEqual(
            report["summary"]["estimated_client_net_savings_usd"], "0.000007"
        )
        self.assertEqual(
            report["summary"]["estimated_operator_margin_before_other_costs_usd"],
            "0.0000035",
        )
        self.assertEqual(
            result["optimizer_usage"], {"input_tokens": 100, "output_tokens": 20}
        )
        self.assertEqual(result["baseline"]["answer"], "Baseline answer")
        self.assertIsNone(result["baseline"]["human_quality_score"])
        self.assertIsNone(result["human_quality_score"])
        self.assertNotIn("gateway-secret", json.dumps(report))
        self.assertNotIn("anthropic-secret", json.dumps(report))

    def test_paired_comparison_requires_anthropic(self):
        with self.assertRaisesRegex(ValueError, "requires Anthropic"):
            evaluation.run_evaluation(
                "https://gateway.example",
                "gateway-secret",
                "openai",
                "provider-secret",
                [],
                {},
                paired_claude=True,
            )

    def test_saved_report_can_be_priced_without_new_provider_calls(self):
        report = {
            "results": [
                {
                    "selected_model": "claude-sonnet-current",
                    "usage": {"input_tokens": 18, "output_tokens": 8},
                    "optimizer_model": "openai/gpt-oss-20b",
                    "optimizer_usage": {"input_tokens": 100, "output_tokens": 20},
                    "baseline": {
                        "selected_model": "claude-sonnet-current",
                        "usage": {"input_tokens": 20, "output_tokens": 10},
                    },
                }
            ]
        }
        prices = {
            "claude-sonnet-current": (Decimal("2"), Decimal("10")),
            "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.30")),
        }

        priced = evaluation.apply_prices_to_report(
            report, prices, (Decimal("0.50"), Decimal("1.00"))
        )

        result = priced["results"][0]
        self.assertEqual(result["estimated_cost_usd"], "0.000116")
        self.assertEqual(result["baseline"]["estimated_cost_usd"], "0.00014")
        self.assertEqual(
            result["comparison"]["gross_provider_cost_savings_usd"], "0.000024"
        )
        self.assertEqual(
            priced["summary"]["gross_savings_less_optimizer_cost_usd"],
            "0.0000105",
        )
        self.assertEqual(
            priced["summary"]["estimated_client_net_savings_usd"],
            "0.000007",
        )
