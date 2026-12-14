# ADR-010: LLM-assisted Data Quality Triage

**Status:** Accepted
**Date:** 2026-12-14
**Decision Makers:** Arthur Graf

## Context

The `mrhealth_data_quality` DAG runs 6 checks (freshness, completeness, accuracy, uniqueness, referential integrity, volume anomaly) and writes one row per check to `mrhealth_monitoring.data_quality_log`. When something fails, the on-call reader still has to open the log, read expected/actual values and work out what probably happened and what to do first. For a small team that step is manual and repetitive.

We wanted a short plain-language summary per run (severity, headline, likely causes, next steps) without adding a hard dependency on an external service, a new SDK or any cost that the GCP Free Tier budget cannot absorb.

## Decision

Add `plugins/mrhealth/ai/triage.py` and a `triage_failures` task between `save_results` and `alert_on_failures`.

- **Optional.** The LLM path only runs when `GEMINI_API_KEY` is set. Without it the task still runs and produces the rule-based summary. The DAG never fails because of the LLM.
- **Gemini via REST, no SDK.** The task calls `generativelanguage.googleapis.com` with `requests` (already a transitive dependency of the Google client libraries), `response_mime_type = application/json` and a `response_schema` matching the `TriageSummary` dataclass. No new dependency, no pydantic. Gemini was chosen because the project already runs on GCP and the free tier of the API is enough for one small call per day.
- **Deterministic fallback.** `rule_based_summary` maps failed categories to known causes (freshness/volume: upstream delay; uniqueness/referential: ingestion dedup or reference refresh) and is used when there is no key, on any HTTP error, on malformed JSON or on an unexpected severity. The `source` column records which path produced the row (`gemini` or `rules`).
- **Advisory only.** The output is stored in `mrhealth_monitoring.quality_triage` (partitioned by `execution_date`) and read by people. It never changes data, never triggers reruns and does not replace the existing alert task.
- **Cost tracking.** `input_tokens` and `output_tokens` from `usageMetadata` are stored with every Gemini row so spend can be checked from the table.

## Consequences

- One more task (9) in the quality DAG and one more monitoring table (4), created by `scripts/deploy_monitoring_tables.py`.
- Summaries from the rules path are generic by design; the Gemini path adds specifics from the actual expected/actual values.
- Prompt and schema live in code and are covered by unit tests with an injected fake HTTP client, so CI needs no key and no network.
- Model name and timeout are parameters; swapping models does not change the table schema.
- Risk accepted: LLM text can be wrong. Mitigated by keeping it advisory, keeping `data_quality_log` as the source of truth and labeling every row with its `source`.

## Related

- Module: `plugins/mrhealth/ai/triage.py`
- Table: `sql/monitoring/04_create_quality_triage.sql`
- Tests: `tests/unit/test_ai_triage.py`
- Previous: [ADR-009: Security Hardening Decisions](009-security-hardening-decisions.md)
