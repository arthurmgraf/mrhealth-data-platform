"""
Unit tests for the LLM-assisted data quality triage module.
No Airflow import, no network: the Gemini call is replaced by an injected fake.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import requests

from plugins.mrhealth.ai.triage import (
    TriageSummary,
    build_prompt,
    rule_based_summary,
    summarize_quality_run,
)

CHECK_NAMES = [
    "freshness_fact_sales",
    "completeness_all_units",
    "accuracy_cross_layer_totals",
    "uniqueness_order_id",
    "referential_integrity_product",
    "volume_anomaly_detection",
]
CATEGORIES = ["freshness", "completeness", "accuracy", "uniqueness", "referential", "volume"]


def _results(**overrides: str) -> list[dict[str, Any]]:
    """Six passing checks, with per-check result overrides (keyed by check name)."""
    return [
        {
            "check_name": name,
            "check_category": category,
            "result": overrides.get(name, "pass"),
            "expected_value": "expected",
            "actual_value": "actual",
        }
        for name, category in zip(CHECK_NAMES, CATEGORIES, strict=True)
    ]


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Server Error")

    def json(self) -> Any:
        return self._payload


class _FakePost:
    """Records the call and returns the canned response."""

    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def __call__(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self.response


def _gemini_body(text: str, usage: dict[str, int] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    if usage is not None:
        body["usageMetadata"] = usage
    return body


# --- rule-based path -----------------------------------------------------------


def test_rule_based_all_pass_is_ok():
    summary = rule_based_summary(_results())

    assert isinstance(summary, TriageSummary)
    assert summary.severity == "ok"
    assert summary.source == "rules"
    assert summary.affected_checks == []
    assert summary.likely_causes == []
    assert "6" in summary.headline


def test_rule_based_failures_are_critical_with_causes():
    results = _results(freshness_fact_sales="fail", uniqueness_order_id="fail")

    summary = rule_based_summary(results)

    assert summary.severity == "critical"
    assert summary.source == "rules"
    assert summary.affected_checks == ["freshness_fact_sales", "uniqueness_order_id"]
    assert any("delay" in cause.lower() for cause in summary.likely_causes)
    assert any("duplicate" in cause.lower() for cause in summary.likely_causes)
    assert len(summary.next_steps) == 2
    assert summary.model is None
    assert summary.input_tokens is None


def test_rule_based_warn_only_is_warning():
    summary = rule_based_summary(_results(volume_anomaly_detection="warn"))

    assert summary.severity == "warning"
    assert summary.affected_checks == ["volume_anomaly_detection"]


def test_rule_based_referential_points_to_reference_refresh():
    summary = rule_based_summary(_results(referential_integrity_product="fail"))

    assert any("reference" in cause.lower() for cause in summary.likely_causes)
    assert any("mrhealth_reference_refresh" in step for step in summary.next_steps)


# --- prompt ----------------------------------------------------------------------


def test_build_prompt_lists_every_check_and_asks_for_json():
    prompt = build_prompt(_results(freshness_fact_sales="fail"), "2026-02-05")

    for name in CHECK_NAMES:
        assert name in prompt
    assert "2026-02-05" in prompt
    for field_name in ("severity", "headline", "likely_causes", "next_steps", "affected_checks"):
        assert f'"{field_name}"' in prompt


# --- Gemini path -------------------------------------------------------------------


def test_gemini_path_parses_response_and_token_counts():
    canned = {
        "severity": "critical",
        "headline": "No sales rows landed for 2026-02-05.",
        "likely_causes": ["POS export did not arrive"],
        "next_steps": ["Check the GCS bucket", "Rerun the daily pipeline"],
        "affected_checks": ["freshness_fact_sales"],
    }
    body = _gemini_body(
        json.dumps(canned), usage={"promptTokenCount": 321, "candidatesTokenCount": 57}
    )
    fake_post = _FakePost(_FakeResponse(body))

    summary = summarize_quality_run(
        _results(freshness_fact_sales="fail"),
        "2026-02-05",
        api_key="test-key",
        model="gemini-2.0-flash",
        http_post=fake_post,
    )

    assert summary.source == "gemini"
    assert summary.model == "gemini-2.0-flash"
    assert summary.severity == "critical"
    assert summary.headline == canned["headline"]
    assert summary.likely_causes == canned["likely_causes"]
    assert summary.next_steps == canned["next_steps"]
    assert summary.affected_checks == ["freshness_fact_sales"]
    assert summary.input_tokens == 321
    assert summary.output_tokens == 57

    assert len(fake_post.calls) == 1
    call = fake_post.calls[0]
    assert call["url"].endswith("/models/gemini-2.0-flash:generateContent")
    assert call["params"] == {"key": "test-key"}
    assert call["timeout"] == 30.0
    generation = call["json"]["generationConfig"]
    assert generation["response_mime_type"] == "application/json"
    assert set(generation["response_schema"]["properties"]) == set(canned)
    assert "freshness_fact_sales" in call["json"]["contents"][0]["parts"][0]["text"]


def test_gemini_http_error_falls_back_to_rules():
    fake_post = _FakePost(_FakeResponse({"error": "boom"}, status_code=500))

    summary = summarize_quality_run(
        _results(freshness_fact_sales="fail"), "2026-02-05", api_key="k", http_post=fake_post
    )

    assert summary.source == "rules"
    assert summary.severity == "critical"
    assert summary.model is None


def test_gemini_malformed_json_falls_back_to_rules():
    fake_post = _FakePost(_FakeResponse(_gemini_body("this is not json {")))

    summary = summarize_quality_run(_results(), "2026-02-05", api_key="k", http_post=fake_post)

    assert summary.source == "rules"
    assert summary.severity == "ok"


def test_gemini_unexpected_severity_falls_back_to_rules():
    fake_post = _FakePost(
        _FakeResponse(_gemini_body(json.dumps({"severity": "meh", "headline": "x"})))
    )

    summary = summarize_quality_run(_results(), "2026-02-05", api_key="k", http_post=fake_post)

    assert summary.source == "rules"


def test_gemini_post_exception_falls_back_to_rules():
    def exploding_post(url: str, **kwargs: Any) -> Any:
        raise requests.ConnectionError("dns failure")

    summary = summarize_quality_run(
        _results(uniqueness_order_id="fail"), "2026-02-05", api_key="k", http_post=exploding_post
    )

    assert summary.source == "rules"
    assert summary.affected_checks == ["uniqueness_order_id"]


# --- API key resolution --------------------------------------------------------------


def test_env_var_is_used_when_api_key_is_none(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    body = _gemini_body(
        json.dumps(
            {
                "severity": "ok",
                "headline": "All good.",
                "likely_causes": [],
                "next_steps": [],
                "affected_checks": [],
            }
        )
    )
    fake_post = _FakePost(_FakeResponse(body))

    summary = summarize_quality_run(_results(), "2026-02-05", http_post=fake_post)

    assert summary.source == "gemini"
    assert fake_post.calls[0]["params"] == {"key": "env-key"}
    assert summary.input_tokens is None


def test_without_key_no_request_is_made(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def forbidden_post(url: str, **kwargs: Any) -> Any:
        raise AssertionError("network must not be called without an API key")

    summary = summarize_quality_run(_results(), "2026-02-05", http_post=forbidden_post)

    assert summary.source == "rules"
    assert summary.severity == "ok"
