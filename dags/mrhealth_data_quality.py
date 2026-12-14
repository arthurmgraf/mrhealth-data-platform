"""
MR. Health Data Quality DAG
============================

Executes 6 automated quality checks across all Medallion layers.
Results are saved to mrhealth_monitoring.data_quality_log and a plain-language
triage of the run (Gemini when GEMINI_API_KEY is set, rules otherwise) goes to
mrhealth_monitoring.quality_triage.

Schedule: Daily at 03:00 BRT (after daily_pipeline completes at 02:00)
Tasks:
    1-6. check_* (parallel) - 6 independent quality checks
    7. save_results          - Persist results to BigQuery
    8. triage_failures       - Plain-language summary (Gemini or rules) to quality_triage
    9. alert_on_failures     - Alert if any check failed

Author: Arthur Graf
Date: February 2026
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from mrhealth.callbacks.alerts import on_task_failure
from mrhealth.config.loader import get_project_id

from airflow import DAG
from airflow.operators.python import PythonOperator

logger = logging.getLogger(__name__)

DAG_ID = "mrhealth_data_quality"
SCHEDULE = "0 3 * * *"
TAGS = ["mrhealth", "quality", "monitoring"]
TRIAGE_TABLE = "quality_triage"

CHECK_NAMES = [
    "freshness",
    "completeness",
    "accuracy",
    "uniqueness",
    "referential_integrity",
    "volume_anomaly",
]


def run_quality_check(check_name: str, **context: Any) -> dict[str, Any]:
    """Execute a single quality check and return the result via XCom."""
    from mrhealth.quality.checks import DataQualityChecker

    project_id = get_project_id()
    ds = context["ds"]

    checker = DataQualityChecker(
        project_id=project_id,
        execution_date=datetime.strptime(ds, "%Y-%m-%d").date(),
    )

    check_method = getattr(checker, f"check_{check_name}")
    result = check_method()

    logger.info(
        "[%s] %s: %s (actual=%s)",
        result.result.upper(),
        result.check_name,
        result.check_category,
        result.actual_value,
    )

    return {
        "check_name": result.check_name,
        "result": result.result,
        "actual_value": result.actual_value,
    }


def save_all_results(**context: Any) -> None:
    """Run all checks and save results to BigQuery."""
    from mrhealth.quality.checks import DataQualityChecker

    project_id = get_project_id()
    ds = context["ds"]
    dag_run_id = context["run_id"]

    checker = DataQualityChecker(
        project_id=project_id,
        execution_date=datetime.strptime(ds, "%Y-%m-%d").date(),
    )
    checker.run_all_checks()
    saved = checker.save_results(dag_run_id=dag_run_id)
    logger.info("Saved %d quality check results to BigQuery.", saved)


def triage_failures(**context: Any) -> None:
    """Summarize the quality run in plain language and store it in BigQuery.

    Advisory only: the summary never changes data. Uses Gemini when
    GEMINI_API_KEY is set, otherwise the deterministic rule-based fallback.
    """
    from mrhealth.ai.triage import summarize_quality_run
    from mrhealth.quality.checks import DataQualityChecker

    project_id = get_project_id()
    ds = context["ds"]
    dag_run_id = context["run_id"]

    checker = DataQualityChecker(
        project_id=project_id,
        execution_date=datetime.strptime(ds, "%Y-%m-%d").date(),
    )
    results = [asdict(r) for r in checker.run_all_checks()]
    summary = summarize_quality_run(results, execution_date=ds)
    logger.info(
        "[TRIAGE %s] %s (source=%s)", summary.severity.upper(), summary.headline, summary.source
    )

    row = {
        "execution_date": ds,
        "dag_run_id": dag_run_id,
        **summary.to_dict(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    table_id = f"{project_id}.{DataQualityChecker.MONITORING_DATASET}.{TRIAGE_TABLE}"
    errors = checker.client.insert_rows_json(table_id, [row])
    if errors:
        logger.error("Failed to save quality triage: %s", errors)


def alert_on_failures(**context: Any) -> None:
    """Check results and alert if any check failed."""
    from mrhealth.quality.checks import DataQualityChecker

    project_id = get_project_id()
    ds = context["ds"]

    checker = DataQualityChecker(
        project_id=project_id,
        execution_date=datetime.strptime(ds, "%Y-%m-%d").date(),
    )
    results = checker.run_all_checks()

    failures = [r for r in results if r.result == "fail"]
    if failures:
        for f in failures:
            logger.error(
                "QUALITY FAILURE: %s - expected %s, got %s",
                f.check_name,
                f.expected_value,
                f.actual_value,
            )
    else:
        logger.info("All %d quality checks PASSED.", len(results))


default_args = {
    "owner": "mrhealth-data-team",
    "depends_on_past": False,
    "email_on_failure": True,
    "email": ["alerts@mrhealth.local"],
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
    "execution_timeout": timedelta(minutes=20),
    "on_failure_callback": on_task_failure,
}

with DAG(
    dag_id=DAG_ID,
    default_args=default_args,
    description="Data quality checks across all Medallion layers",
    schedule=SCHEDULE,
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=TAGS,
    doc_md=__doc__,
) as dag:
    check_tasks = []
    for check_name in CHECK_NAMES:
        task = PythonOperator(
            task_id=f"check_{check_name}",
            python_callable=run_quality_check,
            op_kwargs={"check_name": check_name},
        )
        check_tasks.append(task)

    save = PythonOperator(
        task_id="save_results",
        python_callable=save_all_results,
    )

    triage = PythonOperator(
        task_id="triage_failures",
        python_callable=triage_failures,
        trigger_rule="all_done",
    )

    alert = PythonOperator(
        task_id="alert_on_failures",
        python_callable=alert_on_failures,
        trigger_rule="all_done",
    )

    check_tasks >> save >> triage >> alert
