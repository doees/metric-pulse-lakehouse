"""FastAPI analytics & Lakehouse control-plane microservice for MetricPulse."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import duckdb
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.schemas import AgentQueryRequest, AgentQueryResponse, PipelineRunRequest
from src.agentic_sql import AgenticSQLAnalyst
from src.evals_benchmark import run_evals_benchmark
from src.pipeline import (
    DEFAULT_DATA_DIR,
    DEFAULT_REPORTS_DIR,
    DEFAULT_SQL_DIR,
    run_medallion_pipeline,
)
from src.semantic_layer import ALLOWED_TABLES, CERTIFIED_METRICS

DATA_DIR = Path(os.getenv("METRICPULSE_DATA_DIR", str(DEFAULT_DATA_DIR)))
REPORTS_DIR = Path(os.getenv("METRICPULSE_REPORTS_DIR", str(DEFAULT_REPORTS_DIR)))
SQL_DIR = Path(os.getenv("METRICPULSE_SQL_DIR", str(DEFAULT_SQL_DIR)))
DB_PATH = DATA_DIR / "metric_pulse.duckdb"


def ensure_artifacts_ready() -> None:
    """Materialize Lakehouse DuckDB + reports automatically on cold start."""
    pipeline_report_path = REPORTS_DIR / "pipeline_report.json"
    evals_report_path = REPORTS_DIR / "evals_report.json"

    if not DB_PATH.exists() or not pipeline_report_path.exists():
        run_medallion_pipeline(data_dir=DATA_DIR, sql_dir=SQL_DIR, reports_dir=REPORTS_DIR)
    if not evals_report_path.exists():
        run_evals_benchmark(db_path=DB_PATH, reports_dir=REPORTS_DIR)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_artifacts_ready()
    yield


app = FastAPI(
    title="MetricPulse Lakehouse & Agentic SQL API",
    version="1.0.0",
    description="Medallion Lakehouse ELT, 14 Data Quality Contracts, Semantic Layer, and Self-Correcting Agentic SQL.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _fetch_records(sql: str) -> list[dict[str, Any]]:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [
            {col: (val.isoformat() if hasattr(val, "isoformat") else val) for col, val in zip(cols, row)}
            for row in cur.fetchall()
        ]
    finally:
        con.close()


@app.get("/health")
def health() -> dict[str, Any]:
    ensure_artifacts_ready()
    pipeline_ok = (REPORTS_DIR / "pipeline_report.json").exists()
    evals_ok = (REPORTS_DIR / "evals_report.json").exists()
    return {
        "status": "ok",
        "service": "metric-pulse-api",
        "version": "1.0.0",
        "duckdb_ready": DB_PATH.exists(),
        "pipeline_report_ready": pipeline_ok,
        "evals_report_ready": evals_ok,
    }


@app.post("/pipeline/run")
def run_pipeline_endpoint(req: PipelineRunRequest) -> dict[str, Any]:
    report = run_medallion_pipeline(
        data_dir=DATA_DIR,
        sql_dir=SQL_DIR,
        reports_dir=REPORTS_DIR,
        seed=req.seed,
        n_customers=req.n_customers,
        n_orders=req.n_orders,
    )
    return report


@app.get("/pipeline/report")
def get_pipeline_report() -> dict[str, Any]:
    ensure_artifacts_ready()
    return json.loads((REPORTS_DIR / "pipeline_report.json").read_text(encoding="utf-8"))


@app.get("/marts/overview")
def get_marts_overview() -> dict[str, Any]:
    ensure_artifacts_ready()
    monthly_revenue = _fetch_records(
        """
        SELECT order_month,
               SUM(order_count) AS total_orders,
               ROUND(SUM(net_revenue_idr), 2) AS net_revenue_idr,
               ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr,
               ROUND(SUM(net_profit_idr), 2) AS net_profit_idr,
               ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2) AS gross_margin_pct
        FROM gold_mart_daily_revenue
        GROUP BY order_month
        ORDER BY order_month ASC
        """
    )
    channel_mix = _fetch_records(
        """
        SELECT channel,
               SUM(order_count) AS total_orders,
               ROUND(SUM(net_revenue_idr), 2) AS net_revenue_idr,
               ROUND(SUM(net_profit_idr), 2) AS net_profit_idr,
               ROUND(SUM(net_revenue_idr) / NULLIF(SUM(order_count), 0), 2) AS aov_idr
        FROM gold_mart_daily_revenue
        GROUP BY channel
        ORDER BY net_revenue_idr DESC
        """
    )
    category_summary = _fetch_records(
        """
        SELECT category,
               SUM(units_sold) AS units_sold,
               ROUND(SUM(net_sales_idr), 2) AS net_sales_idr,
               ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr,
               ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS gross_margin_pct,
               ROUND((SUM(allocated_refund_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS return_rate_pct
        FROM gold_mart_category_unit_economics
        GROUP BY category
        ORDER BY net_sales_idr DESC
        """
    )
    cohort_matrix = _fetch_records(
        """
        SELECT cohort_month, activity_month, months_since_signup,
               cohort_size, active_customers, retention_rate_pct
        FROM gold_mart_cohort_retention
        ORDER BY cohort_month ASC, months_since_signup ASC
        """
    )
    rfm_summary = _fetch_records(
        """
        SELECT rfm_tier,
               COUNT(*) AS customer_count,
               ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr,
               ROUND(AVG(frequency_orders), 2) AS avg_orders,
               ROUND(AVG(recency_days), 1) AS avg_recency_days
        FROM gold_mart_customer_rfm
        GROUP BY rfm_tier
        ORDER BY total_net_revenue_idr DESC
        """
    )
    return {
        "monthly_revenue": monthly_revenue,
        "channel_mix": channel_mix,
        "category_summary": category_summary,
        "cohort_matrix": cohort_matrix,
        "rfm_summary": rfm_summary,
    }


@app.post("/agent/query", response_model=AgentQueryResponse)
def agent_query_endpoint(req: AgentQueryRequest) -> AgentQueryResponse:
    ensure_artifacts_ready()
    analyst = AgenticSQLAnalyst(DB_PATH)
    res = analyst.ask(
        question=req.question,
        max_retries=req.max_retries,
        use_llm=req.use_llm,
        simulate_initial_fault=req.simulate_initial_fault,
    )
    return AgentQueryResponse(
        question=res.question,
        plan=res.plan,
        target_tables=res.target_tables,
        final_sql=res.final_sql,
        columns=res.columns,
        rows=res.rows,
        row_count=res.row_count,
        attempts=res.attempts,
        self_corrected=res.self_corrected,
        blocked_by_guardrail=res.blocked_by_guardrail,
        engine_mode=res.engine_mode,
        answer_summary=res.answer_summary,
    )


@app.post("/evals/run")
def run_evals_endpoint() -> dict[str, Any]:
    ensure_artifacts_ready()
    return run_evals_benchmark(db_path=DB_PATH, reports_dir=REPORTS_DIR)


@app.get("/evals/report")
def get_evals_report() -> dict[str, Any]:
    ensure_artifacts_ready()
    return json.loads((REPORTS_DIR / "evals_report.json").read_text(encoding="utf-8"))


@app.get("/semantic/catalog")
def get_semantic_catalog() -> dict[str, Any]:
    return {
        "allowed_tables": ALLOWED_TABLES,
        "certified_metrics": [
            {
                "name": m.name,
                "display_name": m.display_name,
                "sql_expression": m.sql_expression,
                "source_table": m.source_table,
                "unit": m.unit,
                "description": m.description,
            }
            for m in CERTIFIED_METRICS
        ],
    }
