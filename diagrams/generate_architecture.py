"""MR. HEALTH Data Platform: system architecture diagram ("arquitetura final" style).

Usage:  python generate_architecture.py [output.excalidraw]

Draws only what exists in this repository: sources on the left, the data path from left to right on one main line
(Cloud Storage -> Cloud Functions -> BigQuery bronze/silver/gold -> Superset -> business user), a second band with
what supports the flow (reference-data extraction, PostgreSQL, Airflow) and a third band with observability and
infrastructure as code. Dashed box = written but not running yet.

Requires the diagram-generation kit (`.claude/kb/diagram-generation/geradores`: estilo_arquitetura.py,
excalidraw_base.py and the logos KB). Set DIAGRAM_KIT to its path or keep the kit inside a parent `.claude` folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_kit = os.environ.get("DIAGRAM_KIT") or next(
    (
        str(p / ".claude/kb/diagram-generation/geradores")
        for p in Path(__file__).resolve().parents
        if (p / ".claude/kb/diagram-generation/geradores").is_dir()
    ),
    None,
)
if not _kit:
    raise SystemExit(
        "diagram-generation kit not found: set DIAGRAM_KIT=<.claude/kb/diagram-generation/geradores>"
    )
sys.path.insert(0, _kit)

from estilo_arquitetura import (  # noqa: E402
    BH,
    LAYER,
    SOFT,
    T,
    area,
    arrow,
    b,
    comp,
    container,
    note,
    person,
    save,
    source,
    vline,
)

OUT = (
    Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("architecture.excalidraw")
)

# ------------------------------------------------------------------------------------------------ areas
Y0, Y1 = 40, 1070
SEP1, SEP2 = 300, 1520
vline(SEP1, Y0, Y1)
vline(SEP2, Y0, Y1)
T(40, Y0, "SOURCES", size=16)
area(330, Y0, "GOOGLE CLOUD · serverless · Free Tier, $0/month", logo="googlecloud")
area(SEP2 + 30, Y0, "ON-PREMISE · K3s, single node", logo="kubernetes")

# ------------------------------------------------------------------------------------------------ main line
MAIN_Y = 220
MY = MAIN_Y + BH / 2

pos = source(30, 245, 210, 90, "POS · 50 restaurant units", "~100 CSV files/day (synthetic data)")

gcs = comp(330, MAIN_Y, "Data lake", "Cloud Storage", logo="cloudstorage")
cf = comp(560, MAIN_Y, "Ingestion", "Cloud Functions", logo="cloudfunctions")

container(770, MAIN_Y - 30, 650, BH + 60, "DATA WAREHOUSE · BigQuery · medallion")
bronze = comp(790, MAIN_Y, "Bronze", "BigQuery", logo="bigquery", fill=LAYER["bronze"])
silver = comp(1020, MAIN_Y, "Silver", "BigQuery", logo="bigquery", fill=LAYER["prata"])
gold = comp(1250, MAIN_Y, "Gold · star schema", "BigQuery", logo="bigquery", fill=LAYER["ouro"])

sup = comp(1560, MAIN_Y, "Dashboards", "Superset 4.0", logo="superset")
person(1800, MAIN_Y + 28)
T(1835, MAIN_Y + 118, "Business user", size=13, align="center")

arrow(
    [(pos["r"], pos["cy"]), (gcs["l"], pos["cy"])],
    label="1 CSV",
    at=((pos["r"] + gcs["l"]) / 2, pos["cy"] - 20),
)
arrow([(gcs["r"], MY), (cf["l"], MY)], label="2 Eventarc", at=((gcs["r"] + cf["l"]) / 2, MY - 20))
arrow(
    [(cf["r"], MY), (bronze["l"], MY)], label="3 insert", at=((cf["r"] + bronze["l"]) / 2, MY - 20)
)
arrow(
    [(bronze["r"], MY), (silver["l"], MY)],
    label="4 SQL",
    at=((bronze["r"] + silver["l"]) / 2, MY - 20),
)
arrow(
    [(silver["r"], MY), (gold["l"], MY)], label="5 SQL", at=((silver["r"] + gold["l"]) / 2, MY - 20)
)
arrow([(gold["r"], MY), (sup["l"], MY)], label="6 SQL", at=((gold["r"] + sup["l"]) / 2, MY - 20))
arrow([(sup["r"], MY), (1800, MY)], label="7 browser", at=((sup["r"] + 1800) / 2, MY - 20))

# notes above the main line
NY = 100
note(330, NY, 150, "raw · reference · quarantine prefixes", to=(gcs["cx"], gcs["t"]))
note(560, NY, 150, "PyArrow schema check · SHA-256 dedup", to=(cf["cx"], cf["t"]))
note(790, NY, 150, "partitioned by date, clustered by unit", to=(bronze["cx"], bronze["t"] - 30))
note(1020, NY, 150, "typed · deduplicated · date-enriched", to=(silver["cx"], silver["t"] - 30))
note(1250, NY, 150, "4 dims · 2 facts · 3 aggregations", to=(gold["cx"], gold["t"] - 30))
note(1560, NY, 150, "4 dashboards · 25 charts · 9 filters", to=(sup["cx"], sup["t"]))
note(1770, NY, 170, "upload to dashboard in < 3 min", to=(1835, MAIN_Y + 28))

# ------------------------------------------------------------------------------------------------ second band
Y3 = 560
ext = comp(560, Y3, "Reference extraction", "Cloud Functions", logo="cloudfunctions")
pg = comp(1560, Y3, "Reference data", "PostgreSQL 16", logo="postgresql")
air = comp(1790, Y3, "Orchestration", "Airflow 2.8", logo="airflow")

# reference data: PostgreSQL (K3s) -> extractor function (cloud) -> data lake -> bronze
arrow(
    [(pg["l"], pg["cy"]), (ext["r"], pg["cy"])],
    label="SSH tunnel",
    at=((pg["l"] + ext["r"]) / 2, pg["cy"] - 20),
)
arrow(
    [(ext["l"], ext["cy"]), (gcs["cx"], ext["cy"]), (gcs["cx"], gcs["b"])],
    label="JSONL",
    at=(gcs["cx"] + 10, 470),
    align="left",
)
note(560, 740, 150, "daily 01:00 · products, units, geography", to=(ext["cx"], ext["b"]))
note(1560, 740, 150, "master data behind the dimensions", to=(pg["cx"], pg["b"]))
note(
    1960,
    580,
    170,
    "5 DAGs · daily 02:00 · 6 quality checks · retention · backfill",
    to=(air["r"], air["cy"]),
    frm="left",
)

# orchestration (dashed gray = triggers)
arrow(
    [(air["cx"], air["t"]), (air["cx"], 500), (silver["cx"], 500), (silver["cx"], silver["b"])],
    color=SOFT,
    dashed=True,
    label="runs Silver",
    at=(silver["cx"] + 10, 505),
    align="left",
)
arrow(
    [(air["cx"] - 20, air["t"]), (air["cx"] - 20, 480), (gold["cx"], 480), (gold["cx"], gold["b"])],
    color=SOFT,
    dashed=True,
    label="runs Gold + quality checks",
    at=(gold["cx"] + 10, 458),
    align="left",
)

# ------------------------------------------------------------------------------------------------ third band
Y4 = 820
obs = comp(
    1560, Y4, "Observability", "Prometheus + Grafana", logo="prometheus", logo2="grafana", w=380
)
arrow(
    [(air["cx"], air["b"]), (air["cx"], obs["t"])],
    color=SOFT,
    dashed=True,
    label="StatsD metrics",
    at=(air["cx"] + 10, 750),
    align="left",
)
note(
    1960, 840, 170, "K3s and Airflow dashboards · alert rules", to=(obs["r"], obs["cy"]), frm="left"
)

tf = comp(330, Y4, "Provisioning", "Terraform", logo="terraform", dashed=True)
note(
    560,
    840,
    230,
    "6 modules: GCS, BigQuery, Functions, IAM, Secret Manager, Scheduler",
    to=(tf["r"], tf["cy"]),
    frm="left",
)

T(
    SEP1 + 30,
    Y1 - 30,
    "1-7 = data path · dashed gray = orchestration and metrics · dashed box = infrastructure as code, not applied yet",
    size=11,
    color=SOFT,
)

# straight (elbow) arrows and lines, also in older Excalidraw renderers
for el in b.elements:
    if el["type"] in ("arrow", "line"):
        el["strokeSharpness"] = "sharp"
        el["roundness"] = None

save(OUT, source="mrhealth-data-platform")
