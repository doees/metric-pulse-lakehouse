"""Pydantic request and response schemas for MetricPulse API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class PipelineRunRequest(BaseModel):
    seed: int = Field(default=42, ge=1, le=999999)
    n_customers: int = Field(default=1200, ge=100, le=20000)
    n_orders: int = Field(default=4800, ge=200, le=100000)


class AgentQueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)
    use_llm: bool = False
    simulate_initial_fault: bool = False
    max_retries: int = Field(default=3, ge=0, le=5)


class AttemptTraceOut(BaseModel):
    attempt_no: int
    sql: str
    status: str
    error: str | None = None
    repair_note: str | None = None
    latency_ms: float


class AgentQueryResponse(BaseModel):
    question: str
    plan: str
    target_tables: list[str]
    final_sql: str | None = None
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    attempts: list[AttemptTraceOut]
    self_corrected: bool
    blocked_by_guardrail: bool
    engine_mode: str
    answer_summary: str
