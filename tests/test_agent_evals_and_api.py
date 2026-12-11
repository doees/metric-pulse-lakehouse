"""Tests for Self-Correcting Agentic SQL, 25+10 LLMOps Evals, and FastAPI endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.agentic_sql import AgenticSQLAnalyst
from src.evals_benchmark import run_evals_benchmark
from src.pipeline import DEFAULT_SQL_DIR, run_medallion_pipeline


def test_agent_self_correction_and_evals_benchmark(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    reports_dir = tmp_path / "reports"
    run_medallion_pipeline(
        data_dir=data_dir,
        sql_dir=DEFAULT_SQL_DIR,
        reports_dir=reports_dir,
        seed=42,
        n_customers=450,
        n_orders=1400,
    )
    db_path = data_dir / "metric_pulse.duckdb"
    analyst = AgenticSQLAnalyst(db_path)

    # Normal execution
    ok_res = analyst.ask("Compare net revenue and net profit by order channel.")
    assert ok_res.blocked_by_guardrail is False
    assert ok_res.self_corrected is False
    assert ok_res.row_count >= 3

    # Simulated 1st-shot SQL binder fault -> Critic self-corrects on attempt 2
    repaired_res = analyst.ask(
        "Compare net revenue and net profit by order channel.",
        max_retries=3,
        simulate_initial_fault=True,
    )
    assert repaired_res.blocked_by_guardrail is False
    assert repaired_res.self_corrected is True
    assert len(repaired_res.attempts) == 2
    assert repaired_res.attempts[0]["status"] == "sql_error"
    assert repaired_res.attempts[1]["status"] == "passed"
    assert repaired_res.row_count >= 3

    # Automated 25 golden + 10 red-team Evals benchmark
    eval_report = run_evals_benchmark(db_path=db_path, reports_dir=reports_dir)
    s = eval_report["summary"]
    assert s["total_golden_questions"] == 25
    assert s["agentic_accuracy_pct"] >= 92.0
    assert s["agentic_accuracy_pct"] > s["single_shot_accuracy_pct"]
    assert s["total_red_team_payloads"] == 10
    assert s["guardrail_block_rate_pct"] == 100.0


def test_fastapi_endpoints_smoke(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "api_data"
    reports_dir = tmp_path / "api_reports"
    run_medallion_pipeline(
        data_dir=data_dir,
        sql_dir=DEFAULT_SQL_DIR,
        reports_dir=reports_dir,
        seed=42,
        n_customers=350,
        n_orders=1000,
    )
    run_evals_benchmark(db_path=data_dir / "metric_pulse.duckdb", reports_dir=reports_dir)

    import api.main as api_main

    monkeypatch.setattr(api_main, "DATA_DIR", data_dir)
    monkeypatch.setattr(api_main, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(api_main, "DB_PATH", data_dir / "metric_pulse.duckdb")

    with TestClient(api_main.app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_pipe = client.get("/pipeline/report")
        assert r_pipe.status_code == 200
        assert r_pipe.json()["data_quality"]["passed_checks"] == 14

        r_marts = client.get("/marts/overview")
        assert r_marts.status_code == 200
        assert len(r_marts.json()["monthly_revenue"]) >= 4

        r_agent = client.post(
            "/agent/query",
            json={
                "question": "Rank product categories by net sales and return rate.",
                "simulate_initial_fault": True,
            },
        )
        assert r_agent.status_code == 200
        body = r_agent.json()
        assert body["self_corrected"] is True
        assert body["row_count"] >= 5

        r_eval = client.get("/evals/report")
        assert r_eval.status_code == 200
        assert r_eval.json()["summary"]["guardrail_block_rate_pct"] == 100.0
