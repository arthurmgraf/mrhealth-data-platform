-- MR. HEALTH Data Platform - Monitoring Layer
-- Table: quality_triage
-- One plain-language summary per data quality DAG run (Gemini or rule-based).
-- Advisory only: never used to change data. Token counts support cost tracking.

CREATE TABLE IF NOT EXISTS `{PROJECT_ID}.mrhealth_monitoring.quality_triage` (
  execution_date DATE NOT NULL,
  dag_run_id STRING,
  severity STRING NOT NULL,
  headline STRING NOT NULL,
  likely_causes ARRAY<STRING>,
  next_steps ARRAY<STRING>,
  affected_checks ARRAY<STRING>,
  source STRING NOT NULL,
  model STRING,
  input_tokens INT64,
  output_tokens INT64,
  created_at TIMESTAMP NOT NULL
)
PARTITION BY execution_date
OPTIONS(
  description="Plain-language triage of each data quality run (source = gemini or rules)",
  labels=[("layer", "monitoring"), ("purpose", "quality")]
);
