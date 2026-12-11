"""Medallion Lakehouse ELT orchestrator: Bronze -> Quarantine -> Silver -> Gold -> Contracts."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from src.data_generator import generate_bronze_dataset
from src.data_quality import run_quality_contracts

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_SQL_DIR = PROJECT_ROOT / "sql"
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports"

SILVER_MODELS = [
    "silver_customers",
    "silver_orders",
    "silver_order_items",
    "silver_payments",
    "silver_refunds",
]

GOLD_MODELS = [
    ("gold_mart_daily_revenue", "mart_daily_revenue.sql"),
    ("gold_mart_cohort_retention", "mart_cohort_retention.sql"),
    ("gold_mart_customer_rfm", "mart_customer_rfm.sql"),
    ("gold_mart_category_unit_economics", "mart_category_unit_economics.sql"),
]


def _extract_quarantine_tables(
    con: duckdb.DuckDBPyConnection, quarantine_dir: Path
) -> dict[str, int]:
    """Identify and persist Bronze anomalies rejected during Silver transformation."""
    quarantine_queries = {
        "quarantine_customers": """
            SELECT *, 'invalid_pk_email_or_duplicate' AS quarantine_reason
            FROM bronze_customers
            WHERE customer_id IS NULL
               OR TRIM(customer_id) = ''
               OR email IS NULL
               OR NOT CONTAINS(email, '@')
               OR customer_id IN (
                    SELECT customer_id FROM bronze_customers
                    WHERE customer_id IS NOT NULL
                    GROUP BY customer_id HAVING COUNT(*) > 1
               )
        """,
        "quarantine_orders": """
            SELECT o.*, 'orphan_customer_negative_shipping_or_duplicate' AS quarantine_reason
            FROM bronze_orders o
            LEFT JOIN silver_customers c ON TRIM(o.customer_id) = c.customer_id
            WHERE o.order_id IS NULL
               OR c.customer_id IS NULL
               OR CAST(o.shipping_fee_idr AS DOUBLE) < 0
               OR o.order_id IN (
                    SELECT order_id FROM bronze_orders
                    WHERE order_id IS NOT NULL
                    GROUP BY order_id HAVING COUNT(*) > 1
               )
        """,
        "quarantine_order_items": """
            SELECT oi.*, 'orphan_order_or_invalid_economics' AS quarantine_reason
            FROM bronze_order_items oi
            LEFT JOIN silver_orders o ON TRIM(oi.order_id) = o.order_id
            WHERE oi.order_item_id IS NULL
               OR o.order_id IS NULL
               OR CAST(oi.quantity AS INTEGER) <= 0
               OR CAST(oi.unit_price_idr AS DOUBLE) <= 0
               OR CAST(oi.unit_cogs_idr AS DOUBLE) <= 0
        """,
        "quarantine_payments": """
            SELECT p.*, 'orphan_order_or_negative_payment' AS quarantine_reason
            FROM bronze_payments p
            LEFT JOIN silver_orders o ON TRIM(p.order_id) = o.order_id
            WHERE p.payment_id IS NULL
               OR o.order_id IS NULL
               OR CAST(p.paid_amount_idr AS DOUBLE) < 0
        """,
        "quarantine_refunds": """
            SELECT r.*, 'orphan_order_or_nonpositive_refund' AS quarantine_reason
            FROM bronze_refunds r
            LEFT JOIN silver_orders o ON TRIM(r.order_id) = o.order_id
            WHERE r.refund_id IS NULL
               OR o.order_id IS NULL
               OR CAST(r.refund_amount_idr AS DOUBLE) <= 0
        """,
    }

    quarantine_counts: dict[str, int] = {}
    quarantine_dir.mkdir(parents=True, exist_ok=True)

    for qname, sql in quarantine_queries.items():
        con.execute(f"CREATE OR REPLACE TABLE {qname} AS {sql}")
        parquet_path = (quarantine_dir / f"{qname}.parquet").as_posix()
        con.execute(f"COPY {qname} TO '{parquet_path}' (FORMAT PARQUET)")
        cnt = con.execute(f"SELECT COUNT(*) FROM {qname}").fetchone()[0]
        quarantine_counts[qname] = int(cnt)

    return quarantine_counts


def run_medallion_pipeline(
    data_dir: str | Path | None = None,
    sql_dir: str | Path | None = None,
    reports_dir: str | Path | None = None,
    seed: int = 42,
    n_customers: int = 1200,
    n_orders: int = 4800,
) -> dict:
    """Execute full Bronze -> Silver -> Gold ELT pipeline + Data Quality contracts."""
    t0 = time.perf_counter()
    base_data = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    base_sql = Path(sql_dir) if sql_dir else DEFAULT_SQL_DIR
    base_reports = Path(reports_dir) if reports_dir else DEFAULT_REPORTS_DIR

    bronze_dir = base_data / "bronze"
    silver_dir = base_data / "silver"
    gold_dir = base_data / "gold"
    quarantine_dir = base_data / "quarantine"
    db_path = base_data / "metric_pulse.duckdb"

    for folder in (bronze_dir, silver_dir, gold_dir, quarantine_dir, base_reports):
        folder.mkdir(parents=True, exist_ok=True)

    # Step 1: Generate Bronze parquet dataset
    bronze_dfs = generate_bronze_dataset(
        bronze_dir=bronze_dir,
        seed=seed,
        n_customers=n_customers,
        n_orders=n_orders,
    )
    bronze_counts = {name: int(len(df)) for name, df in bronze_dfs.items()}

    # Step 2: Load Bronze into DuckDB & materialize Silver + Gold SQL models
    con = duckdb.connect(str(db_path))
    try:
        for name in bronze_dfs:
            bpath = (bronze_dir / f"{name}.parquet").as_posix()
            con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM read_parquet('{bpath}')")

        silver_counts: dict[str, int] = {}
        for model in SILVER_MODELS:
            sql_text = (base_sql / "silver" / f"{model}.sql").read_text(encoding="utf-8")
            con.execute(f"CREATE OR REPLACE TABLE {model} AS {sql_text.rstrip().rstrip(';')}")
            spath = (silver_dir / f"{model}.parquet").as_posix()
            con.execute(f"COPY {model} TO '{spath}' (FORMAT PARQUET)")
            silver_counts[model] = int(con.execute(f"SELECT COUNT(*) FROM {model}").fetchone()[0])

        quarantine_counts = _extract_quarantine_tables(con, quarantine_dir)

        gold_counts: dict[str, int] = {}
        for table_name, filename in GOLD_MODELS:
            sql_text = (base_sql / "gold" / filename).read_text(encoding="utf-8")
            con.execute(f"CREATE OR REPLACE TABLE {table_name} AS {sql_text.rstrip().rstrip(';')}")
            gpath = (gold_dir / f"{table_name.replace('gold_', '')}.parquet").as_posix()
            con.execute(f"COPY {table_name} TO '{gpath}' (FORMAT PARQUET)")
            gold_counts[table_name] = int(con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])

        # Step 3: Run 14 Data Quality contracts
        dq_report = run_quality_contracts(con)

        # Step 4: Executive KPI summary from Gold marts
        kpi_row = con.execute(
            """
            SELECT
                ROUND(SUM(net_revenue_idr), 2) AS total_net_revenue_idr,
                ROUND(SUM(gross_profit_idr), 2) AS total_gross_profit_idr,
                ROUND(SUM(net_profit_idr), 2) AS total_net_profit_idr,
                ROUND(SUM(refunded_amount_idr), 2) AS total_refunded_idr,
                SUM(order_count) AS total_non_cancelled_orders,
                ROUND(AVG(gross_margin_pct), 2) AS avg_daily_channel_margin_pct
            FROM gold_mart_daily_revenue
            """
        ).fetchone()
    finally:
        con.close()

    elapsed_sec = round(time.perf_counter() - t0, 3)

    report = {
        "pipeline_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "execution_seconds": elapsed_sec,
        "duckdb_path": str(db_path),
        "row_counts": {
            "bronze": bronze_counts,
            "silver": silver_counts,
            "gold": gold_counts,
            "quarantine": quarantine_counts,
        },
        "kpis": {
            "total_net_revenue_idr": float(kpi_row[0] or 0.0),
            "total_gross_profit_idr": float(kpi_row[1] or 0.0),
            "total_net_profit_idr": float(kpi_row[2] or 0.0),
            "total_refunded_idr": float(kpi_row[3] or 0.0),
            "total_non_cancelled_orders": int(kpi_row[4] or 0),
            "avg_daily_channel_margin_pct": float(kpi_row[5] or 0.0),
        },
        "data_quality": dq_report,
    }

    report_path = base_reports / "pipeline_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    summary = run_medallion_pipeline()
    print(
        json.dumps(
            {
                "execution_seconds": summary["execution_seconds"],
                "silver": summary["row_counts"]["silver"],
                "gold": summary["row_counts"]["gold"],
                "quarantine": summary["row_counts"]["quarantine"],
                "dq_passed": f"{summary['data_quality']['passed_checks']}/{summary['data_quality']['total_checks']}",
            },
            indent=2,
        )
    )
