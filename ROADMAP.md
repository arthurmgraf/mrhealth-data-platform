# Roadmap

This is a portfolio project that runs on synthetic data (a generator fakes the daily CSVs of a 50-unit restaurant chain).
It already covers event-driven CSV ingestion into BigQuery, a Bronze/Silver/Gold medallion with a Kimball star schema, Airflow on K3s, Superset dashboards, Prometheus/Grafana monitoring, Terraform modules (written, not yet applied) and 200+ tests.

## Done

- 2026-02: Event-driven ingestion with Cloud Functions 2nd Gen + Eventarc, with retry, quarantine for invalid rows and deduplication at load time.
- 2026-02: Gold layer as a star schema (4 dimensions, 2 facts, 3 aggregation tables) with SCD Type 2 scaffolding on dim_product.
- 2026-02: 5 Airflow DAGs on K3s (daily pipeline, data quality, retention, reference refresh, backfill monitor) with custom operators and sensors.
- 2026-02: Superset 4.0.2 with 4 dashboards, and Prometheus + Grafana for infrastructure and Airflow metrics.
- 2026-02: Shared utilities (config loader, SQL executor, constants) replacing duplicated code across scripts and Cloud Functions.
- 2026-02: Test suite for Cloud Functions, operators, sensors, callbacks, DAG parsing and an end-to-end pipeline check; CI with Ruff, Bandit, pip-audit and Gitleaks.
- 2026-02: Kubernetes Secrets via secretKeyRef, NetworkPolicy with default deny, no credentials in manifests.
- 2026-02: 9 ADRs and a data catalog with lineage and SLAs per table.

## Next

- Apply the Terraform modules to a real GCP project. They were written and reviewed but never applied; the environment today was created by hand and by scripts.
- LLM-assisted data quality triage: route failed quality checks to a model that summarizes the failure and suggests a probable cause. In progress, see docs/adr/010 when it lands.
- Move the Silver and Gold SQL to dbt, with tests and documentation generated from the models.
- Data contracts for the CSV schema sent by the units, versioned and validated at ingestion.
- Enrich dim_product with category and price tier, which the MVP left out on purpose.
- Add a terraform.tfvars.example so the modules can be applied without reading every variable file.
- Cost dashboard built on the free_tier_usage monitoring table, to show how close each service is to the free tier limit.

## Still open from earlier lists

- OpenAPI spec for the HTTP Cloud Functions (docstrings exist, no formal spec).
- Automated secret rotation on K3s (low priority on a single node).
