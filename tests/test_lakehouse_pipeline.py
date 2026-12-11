"""Unit & integration tests for Medallion Lakehouse ELT pipeline and 14 Data Quality contracts."""

from __future__ import annotations

from pathlib import Path

from src.pipeline import DEFAULT_SQL_DIR, run_medallion_pipeline


def test_medallion_pipeline_and_all_14_contracts_pass(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    reports_dir = tmp_path / "reports"

    report = run_medallion_pipeline(
        data_dir=data_dir,
        sql_dir=DEFAULT_SQL_DIR,
        reports_dir=reports_dir,
        seed=42,
        n_customers=400,
        n_orders=1200,
    )

    # 1. Verify Parquet outputs across all 4 Medallion & Quarantine directories
    assert len(list((data_dir / "bronze").glob("*.parquet"))) == 5
    assert len(list((data_dir / "silver").glob("*.parquet"))) == 5
    assert len(list((data_dir / "gold").glob("*.parquet"))) == 4
    assert len(list((data_dir / "quarantine").glob("*.parquet"))) == 5

    # 2. Verify Bronze anomalies were actively isolated into Quarantine
    total_quarantined = sum(report["row_counts"]["quarantine"].values())
    assert total_quarantined >= 7
    assert report["row_counts"]["silver"]["silver_customers"] == 400

    # 3. Verify 14/14 Data Quality contracts passed with zero violations
    dq = report["data_quality"]
    assert dq["total_checks"] == 14
    assert dq["passed_checks"] == 14
    assert dq["failed_checks"] == 0
    assert dq["all_passed"] is True
    assert dq["pass_rate_pct"] == 100.0

    # 4. Verify positive revenue KPIs
    assert report["kpis"]["total_net_revenue_idr"] > 0
    assert report["kpis"]["total_net_profit_idr"] > 0
    assert (reports_dir / "pipeline_report.json").exists()
