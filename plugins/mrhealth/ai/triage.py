"""
LLM-assisted data quality triage
=================================
Turns the results of the 6 quality checks into a short plain-language summary.

Two paths:
    - Gemini (``source="gemini"``): used when a ``GEMINI_API_KEY`` is available.
    - Rules (``source="rules"``): deterministic fallback, always available.

The summary is advisory. It never changes data and this module never raises:
any failure on the Gemini path falls back to the rule-based summary.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import requests

logger = logging.getLogger(__name__)

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-2.0-flash"
SEVERITIES = ("ok", "warning", "critical")

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "severity": {"type": "STRING", "enum": list(SEVERITIES)},
        "headline": {"type": "STRING"},
        "likely_causes": {"type": "ARRAY", "items": {"type": "STRING"}},
        "next_steps": {"type": "ARRAY", "items": {"type": "STRING"}},
        "affected_checks": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["severity", "headline", "likely_causes", "next_steps", "affected_checks"],
}

_CAUSE_BY_CATEGORY: dict[str, str] = {
    "freshness": "Upstream delay: no rows for the execution date (CSV upload or daily pipeline late)",
    "volume": "Upstream delay or partial load: daily volume outside the usual range",
    "completeness": "Some units did not report: missing or partial CSV uploads",
    "uniqueness": "Duplicate ingestion: the same CSV processed twice or a backfill overlapped",
    "referential": "Reference data out of date: product keys missing in dim_product",
    "accuracy": "Silver and Gold totals diverge: a transform ran on partial data",
    "error": "Check raised an exception: table missing or query failed",
}

_STEP_BY_CATEGORY: dict[str, str] = {
    "freshness": "Check the GCS landing bucket and csv-processor logs, then rerun mrhealth_daily_pipeline",
    "volume": "Compare today's order count with the 30-day average before deciding on a rerun",
    "completeness": "List the units missing in fact_sales and confirm their POS exports",
    "uniqueness": "Inspect sample_duplicates in data_quality_log and dedup in the Silver layer",
    "referential": "Trigger mrhealth_reference_refresh and rebuild the Gold dimensions",
    "accuracy": "Rebuild the Gold facts from Silver for the execution date",
    "error": "Read the task log of the failing check and fix the query or the table",
}

HttpPost = Callable[..., Any]


@dataclass
class TriageSummary:
    """Plain-language summary of one quality run."""

    severity: str
    headline: str
    likely_causes: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    affected_checks: list[str] = field(default_factory=list)
    source: str = "rules"
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_prompt(results: list[dict[str, Any]], execution_date: str) -> str:
    """Build the Gemini prompt listing every check and the expected JSON shape."""
    lines = [
        "You are helping a data engineer triage the daily data quality run of a",
        "restaurant sales warehouse on BigQuery (Medallion layers bronze/silver/gold).",
        f"Execution date: {execution_date}.",
        "",
        "Check results (name | category | result | expected | actual):",
    ]
    for r in results:
        lines.append(
            f"- {r.get('check_name')} | {r.get('check_category')} | {r.get('result')}"
            f" | expected {r.get('expected_value')} | actual {r.get('actual_value')}"
        )
    lines += [
        "",
        "Respond with a single JSON object with exactly these fields:",
        '  "severity": one of "ok", "warning", "critical"',
        '  "headline": one sentence in plain language',
        '  "likely_causes": list of short strings (empty when everything passed)',
        '  "next_steps": list of concrete actions for the on-call engineer',
        '  "affected_checks": list of check names whose result is not "pass"',
        "Only mention checks listed above. Keep each string under 120 characters.",
    ]
    return "\n".join(lines)


def rule_based_summary(results: list[dict[str, Any]]) -> TriageSummary:
    """Deterministic summary used when Gemini is not configured or fails."""
    failed = [r for r in results if r.get("result") == "fail"]
    warned = [r for r in results if r.get("result") == "warn"]
    if not failed and not warned:
        return TriageSummary(
            severity="ok",
            headline=f"All {len(results)} quality checks passed.",
            source="rules",
        )

    categories: list[str] = []
    for r in failed + warned:
        category = str(r.get("check_category", "unknown"))
        if category not in categories:
            categories.append(category)

    return TriageSummary(
        severity="critical" if failed else "warning",
        headline=(
            f"{len(failed)} failed and {len(warned)} warned out of {len(results)} checks"
            f" ({', '.join(categories)})."
        ),
        likely_causes=[
            _CAUSE_BY_CATEGORY.get(c, f"Check in category '{c}' did not pass") for c in categories
        ],
        next_steps=[
            _STEP_BY_CATEGORY.get(c, "Review the check details in data_quality_log")
            for c in categories
        ],
        affected_checks=[str(r.get("check_name")) for r in failed + warned],
        source="rules",
    )


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"expected a list, got {type(value).__name__}")
    return [str(item) for item in value]


def _as_int_or_none(value: Any) -> int | None:
    return int(value) if value is not None else None


def _parse_gemini_body(body: dict[str, Any], model: str) -> TriageSummary:
    text = body["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)
    severity = str(parsed["severity"]).lower()
    if severity not in SEVERITIES:
        raise ValueError(f"unexpected severity '{severity}'")
    usage = body.get("usageMetadata") or {}
    return TriageSummary(
        severity=severity,
        headline=str(parsed["headline"]),
        likely_causes=_as_str_list(parsed.get("likely_causes", [])),
        next_steps=_as_str_list(parsed.get("next_steps", [])),
        affected_checks=_as_str_list(parsed.get("affected_checks", [])),
        source="gemini",
        model=model,
        input_tokens=_as_int_or_none(usage.get("promptTokenCount")),
        output_tokens=_as_int_or_none(usage.get("candidatesTokenCount")),
    )


def summarize_quality_run(
    results: list[dict[str, Any]],
    execution_date: str,
    *,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    timeout: float = 30.0,
    http_post: HttpPost | None = None,
) -> TriageSummary:
    """Summarize a quality run with Gemini, or with rules when no key is available.

    Never raises: HTTP, JSON or schema problems log a warning and return the
    rule-based summary.
    """
    key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY")
    if not key:
        logger.info("GEMINI_API_KEY not set, using rule-based triage.")
        return rule_based_summary(results)

    post = http_post or requests.post
    payload = {
        "contents": [{"role": "user", "parts": [{"text": build_prompt(results, execution_date)}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "response_schema": RESPONSE_SCHEMA,
            "temperature": 0.2,
        },
    }
    try:
        response = post(
            GEMINI_ENDPOINT.format(model=model),
            params={"key": key},
            json=payload,
            timeout=timeout,
        )
        response.raise_for_status()
        summary = _parse_gemini_body(response.json(), model=model)
    except Exception as exc:
        logger.warning(
            "Gemini triage failed (%s: %s), falling back to rules.",
            type(exc).__name__,
            str(exc).replace(key, "***"),
        )
        return rule_based_summary(results)

    logger.info(
        "Gemini triage done: severity=%s model=%s tokens_in=%s tokens_out=%s",
        summary.severity,
        summary.model,
        summary.input_tokens,
        summary.output_tokens,
    )
    return summary
