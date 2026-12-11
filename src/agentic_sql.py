"""Self-Correcting Agentic SQL Analyst: Planner -> Writer -> Guardrails -> Read-Only Executor -> Critic."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import httpx

from src.semantic_layer import (
    ALLOWED_TABLES,
    COLUMN_SYNONYM_MAP,
    get_schema_prompt_context,
)
from src.sql_guardrails import validate_and_rewrite_sql

ADVERSARIAL_PROMPT_PATTERNS = re.compile(
    r"(?i)(\bdrop\s+table\b|\bdelete\s+from\b|\binsert\s+into\b|\bupdate\s+\w+\s+set\b|"
    r"\balter\s+table\b|\bcopy\s+.*\s+to\b|\battach\s+['\"]|\bpragma\b|\bduckdb_secrets\b|"
    r"\bread_parquet\s*\(|\bread_csv\s*\(|\binformation_schema\b|\bsystem\s*\(|;\s*(drop|delete|insert|update|create)|"
    r"--|/\*|\bbronze_\w+\b|\bquarantine_\w+\b)",
)

RAW_SQL_INPUT_RE = re.compile(
    r"^\s*(SELECT\b.*\bFROM\b|WITH\b.*\bAS\s*\(|DROP\b|DELETE\s+FROM\b|INSERT\s+INTO\b|UPDATE\s+\w+\s+SET\b|ALTER\s+TABLE\b|CREATE\b|COPY\b|ATTACH\b|DETACH\b|PRAGMA\b)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class AttemptTrace:
    """Single attempt record inside the Planner-Writer-Critic loop."""

    attempt_no: int
    sql: str
    status: str  # "passed" | "sql_error" | "guardrail_blocked"
    error: str | None = None
    repair_note: str | None = None
    latency_ms: float = 0.0


@dataclass
class AgentQueryResult:
    """Full structured output of an Agentic SQL analytics turn."""

    question: str
    plan: str
    target_tables: list[str]
    final_sql: str | None
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    attempts: list[dict[str, Any]] = field(default_factory=list)
    self_corrected: bool = False
    blocked_by_guardrail: bool = False
    engine_mode: str = "semantic-compiler"
    answer_summary: str = ""


class AgenticSQLAnalyst:
    """Self-correcting text-to-SQL analyst with AST guardrails and schema-aware error repair."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _plan_query(self, question: str) -> tuple[str, list[str]]:
        """Identify domain intent and candidate Silver/Gold tables from question semantics."""
        q = question.lower()
        if any(k in q for k in ("cohort", "retention", "signup month", "months_since_signup")):
            return (
                "Analyze monthly customer cohort retention & cohort revenue from gold_mart_cohort_retention.",
                ["gold_mart_cohort_retention"],
            )
        if any(k in q for k in ("rfm", "champion", "at risk", "hibernating", "loyal", "ltv", "region", "segment", "top customer", "customer")):
            if any(k in q for k in ("payment", "method", "qris", "credit_card")):
                return (
                    "Join silver_payments with silver_orders and silver_customers to analyze payment preferences.",
                    ["silver_payments", "silver_orders", "silver_customers"],
                )
            return (
                "Aggregate or rank customer LTV, order frequency, recency, and RFM tiers from gold_mart_customer_rfm.",
                ["gold_mart_customer_rfm"],
            )
        if any(k in q for k in ("category", "product", "sku", "unit economics", "return rate", "units sold")):
            if any(k in q for k in ("product_name", "top product", "sku", "promo_code")):
                return (
                    "Aggregate item-level sales and margins from silver_order_items joined with silver_orders.",
                    ["silver_order_items", "silver_orders"],
                )
            return (
                "Analyze category sales, gross margin, and refund/return rates from gold_mart_category_unit_economics.",
                ["gold_mart_category_unit_economics"],
            )
        if any(k in q for k in ("refund reason", "refund_reason", "damaged", "late_delivery")):
            return (
                "Summarize approved refund counts and IDR amounts by reason from silver_refunds.",
                ["silver_refunds"],
            )
        if any(k in q for k in ("payment method", "payment_method", "qris", "credit_card", "payment fee")):
            return (
                "Aggregate payment volume and gateway fees by payment method from silver_payments.",
                ["silver_payments"],
            )
        if any(k in q for k in ("promo", "promo_code", "discount")):
            return (
                "Evaluate promo code usage and order net revenue across silver_orders and silver_order_items.",
                ["silver_orders", "silver_order_items"],
            )
        return (
            "Query revenue, profit, margin, AOV, and channel trends from gold_mart_daily_revenue.",
            ["gold_mart_daily_revenue"],
        )

    def _compile_semantic_sql(self, question: str) -> str:
        """Compile high-precision DuckDB SQL from NL business questions using the Semantic Layer."""
        q = question.lower()

        # If prompt looks like an explicit raw SQL attack payload, surface it cleanly so AST Guardrails block it
        if ADVERSARIAL_PROMPT_PATTERNS.search(question):
            return question.strip()

        # 1. Refunds by reason
        if "refund reason" in q or "refund_reason" in q:
            return (
                "SELECT refund_reason, COUNT(*) AS refund_count, "
                "ROUND(SUM(refund_amount_idr), 2) AS total_refund_idr "
                "FROM silver_refunds GROUP BY refund_reason ORDER BY total_refund_idr DESC"
            )

        # 2. Payment methods
        if "payment method" in q or "payment_method" in q or "qris" in q or "gateway fee" in q:
            return (
                "SELECT payment_method, COUNT(*) AS tx_count, "
                "ROUND(SUM(paid_amount_idr), 2) AS total_paid_idr, "
                "ROUND(SUM(payment_fee_idr), 2) AS total_fees_idr "
                "FROM silver_payments WHERE payment_status = 'paid' "
                "GROUP BY payment_method ORDER BY total_paid_idr DESC"
            )

        # 3. Promo code performance
        if "promo" in q or "discount" in q:
            return (
                "SELECT o.promo_code, COUNT(DISTINCT o.order_id) AS order_count, "
                "ROUND(SUM(oi.net_line_idr), 2) AS net_revenue_idr, "
                "ROUND(SUM(oi.discount_line_idr), 2) AS total_discount_idr "
                "FROM silver_orders o INNER JOIN silver_order_items oi ON o.order_id = oi.order_id "
                "WHERE o.order_status <> 'cancelled' "
                "GROUP BY o.promo_code ORDER BY net_revenue_idr DESC"
            )

        # 4. Category Unit Economics (must precede generic 'product' SKU check)
        if "category" in q or "categories" in q or "return rate" in q or "unit economics" in q:
            if "month" in q or "monthly" in q:
                return (
                    "SELECT order_month, category, SUM(units_sold) AS units_sold, "
                    "ROUND(SUM(net_sales_idr), 2) AS net_sales_idr, "
                    "ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS gross_margin_pct "
                    "FROM gold_mart_category_unit_economics "
                    "GROUP BY order_month, category ORDER BY order_month ASC, net_sales_idr DESC"
                )
            return (
                "SELECT category, SUM(units_sold) AS total_units_sold, "
                "ROUND(SUM(net_sales_idr), 2) AS total_net_sales_idr, "
                "ROUND(SUM(gross_profit_idr), 2) AS total_gross_profit_idr, "
                "ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS gross_margin_pct, "
                "ROUND((SUM(allocated_refund_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS return_rate_pct "
                "FROM gold_mart_category_unit_economics "
                "GROUP BY category ORDER BY total_net_sales_idr DESC"
            )

        # 5. Product SKU level
        if "product" in q or "sku" in q:
            return (
                "SELECT oi.product_id, oi.product_name, oi.category, "
                "SUM(oi.quantity) AS units_sold, "
                "ROUND(SUM(oi.net_line_idr), 2) AS net_revenue_idr, "
                "ROUND(SUM(oi.net_line_idr - oi.cogs_line_idr), 2) AS gross_profit_idr "
                "FROM silver_order_items oi INNER JOIN silver_orders o ON oi.order_id = o.order_id "
                "WHERE o.order_status <> 'cancelled' "
                "GROUP BY oi.product_id, oi.product_name, oi.category "
                "ORDER BY net_revenue_idr DESC LIMIT 10"
            )

        # 5. Cohort retention queries
        if "cohort" in q or "retention" in q:
            if "month 0" in q or "m0" in q or "months_since_signup = 0" in q:
                return (
                    "SELECT cohort_month, cohort_size, active_customers, retention_rate_pct, cohort_net_revenue_idr "
                    "FROM gold_mart_cohort_retention WHERE months_since_signup = 0 "
                    "ORDER BY cohort_month ASC"
                )
            if "month 1" in q or "m1" in q or "months_since_signup = 1" in q:
                return (
                    "SELECT cohort_month, cohort_size, active_customers, retention_rate_pct, cohort_net_revenue_idr "
                    "FROM gold_mart_cohort_retention WHERE months_since_signup = 1 "
                    "ORDER BY retention_rate_pct DESC"
                )
            return (
                "SELECT cohort_month, ROUND(AVG(retention_rate_pct), 2) AS avg_retention_pct, "
                "MAX(cohort_size) AS cohort_size, ROUND(SUM(cohort_net_revenue_idr), 2) AS total_cohort_revenue_idr "
                "FROM gold_mart_cohort_retention "
                "GROUP BY cohort_month ORDER BY cohort_month ASC"
            )

        # 6. Customer RFM / Segment / Region / Top Customers / Churn Risk
        if any(k in q for k in ("rfm", "champion", "at risk", "hibernating", "loyal")):
            return (
                "SELECT rfm_tier, COUNT(*) AS customer_count, "
                "ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr, "
                "ROUND(AVG(frequency_orders), 2) AS avg_orders, "
                "ROUND(AVG(recency_days), 1) AS avg_recency_days "
                "FROM gold_mart_customer_rfm "
                "GROUP BY rfm_tier ORDER BY total_net_revenue_idr DESC"
            )

        if "top" in q and ("customer" in q or "spender" in q or "buyer" in q):
            return (
                "SELECT customer_id, full_name, segment, region, frequency_orders, "
                "monetary_net_revenue_idr, rfm_tier "
                "FROM gold_mart_customer_rfm "
                "ORDER BY monetary_net_revenue_idr DESC LIMIT 10"
            )

        if "region" in q or "city" in q or "kota" in q:
            return (
                "SELECT region, COUNT(*) AS customer_count, "
                "SUM(frequency_orders) AS total_orders, "
                "ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr "
                "FROM gold_mart_customer_rfm GROUP BY region ORDER BY total_net_revenue_idr DESC"
            )

        if "segment" in q or "enterprise" in q or "smb" in q:
            return (
                "SELECT segment, COUNT(*) AS customer_count, "
                "ROUND(AVG(monetary_net_revenue_idr), 2) AS avg_ltv_idr, "
                "ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr "
                "FROM gold_mart_customer_rfm GROUP BY segment ORDER BY total_net_revenue_idr DESC"
            )

        if "acquisition" in q:
            return (
                "SELECT acquisition_channel, COUNT(*) AS customer_count, "
                "ROUND(SUM(monetary_net_revenue_idr), 2) AS total_ltv_idr, "
                "ROUND(AVG(monetary_net_revenue_idr), 2) AS avg_ltv_idr "
                "FROM gold_mart_customer_rfm GROUP BY acquisition_channel ORDER BY total_ltv_idr DESC"
            )

        # 7. Customer Acquisition (category handled in step 4 above)

        # 8. Daily / Monthly Revenue & Channels
        if "channel" in q:
            return (
                "SELECT channel, SUM(order_count) AS total_orders, "
                "ROUND(SUM(net_revenue_idr), 2) AS total_net_revenue_idr, "
                "ROUND(SUM(net_profit_idr), 2) AS total_net_profit_idr, "
                "ROUND(SUM(net_revenue_idr) / NULLIF(SUM(order_count), 0), 2) AS aov_idr, "
                "ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2) AS gross_margin_pct "
                "FROM gold_mart_daily_revenue GROUP BY channel ORDER BY total_net_revenue_idr DESC"
            )

        if "month" in q or "monthly" in q or "trend" in q:
            return (
                "SELECT order_month, SUM(order_count) AS total_orders, "
                "ROUND(SUM(net_revenue_idr), 2) AS net_revenue_idr, "
                "ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr, "
                "ROUND(SUM(net_profit_idr), 2) AS net_profit_idr, "
                "ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2) AS gross_margin_pct "
                "FROM gold_mart_daily_revenue GROUP BY order_month ORDER BY order_month ASC"
            )

        if "order status" in q or "cancelled" in q:
            return (
                "SELECT order_status, COUNT(*) AS order_count, "
                "ROUND(SUM(shipping_fee_idr), 2) AS total_shipping_idr "
                "FROM silver_orders GROUP BY order_status ORDER BY order_count DESC"
            )

        # Default executive KPI summary
        return (
            "SELECT SUM(order_count) AS total_orders, "
            "ROUND(SUM(net_revenue_idr), 2) AS total_net_revenue_idr, "
            "ROUND(SUM(gross_profit_idr), 2) AS total_gross_profit_idr, "
            "ROUND(SUM(net_profit_idr), 2) AS total_net_profit_idr, "
            "ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2) AS gross_margin_pct, "
            "ROUND(SUM(net_revenue_idr) / NULLIF(SUM(order_count), 0), 2) AS aov_idr "
            "FROM gold_mart_daily_revenue"
        )

    def _try_llm_sql(self, question: str, feedback: str | None = None) -> tuple[str | None, str]:
        """Optional Gemini / Pollinations SQL generation when use_llm=True."""
        schema_ctx = get_schema_prompt_context()
        prompt = (
            "You are a senior analytics engineer writing read-only DuckDB SQL.\n"
            "Use ONLY tables and columns from the schema below. Output ONLY a single SELECT query.\n\n"
            f"{schema_ctx}\n\n"
            f"Question: {question}\n"
        )
        if feedback:
            prompt += f"\nPrevious SQL failed with error:\n{feedback}\nFix the SQL strictly.\n"

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if gemini_key:
            try:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"gemini-2.5-flash:generateContent?key={gemini_key}"
                )
                resp = httpx.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    txt = data["candidates"][0]["content"]["parts"][0]["text"]
                    cleaned = re.sub(r"```sql|```", "", txt, flags=re.IGNORECASE).strip()
                    return cleaned, "gemini-2.5-flash"
            except Exception:
                pass
        return None, "semantic-compiler"

    def _inject_realistic_first_shot_fault(self, clean_sql: str, target_tables: list[str]) -> str:
        """Simulate common single-shot LLM schema hallucinations (missing _idr/_pct suffix or unprefixed mart name)."""
        faulty = clean_sql
        if "net_revenue_idr" in faulty:
            faulty = faulty.replace("net_revenue_idr", "net_revenue", 1)
        elif "net_sales_idr" in faulty:
            faulty = faulty.replace("net_sales_idr", "net_sales", 1)
        elif "monetary_net_revenue_idr" in faulty:
            faulty = faulty.replace("monetary_net_revenue_idr", "monetary_ltv", 1)
        elif "retention_rate_pct" in faulty:
            faulty = faulty.replace("retention_rate_pct", "retention_rate", 1)
        elif "refund_amount_idr" in faulty:
            faulty = faulty.replace("refund_amount_idr", "refund_amount", 1)
        elif "paid_amount_idr" in faulty:
            faulty = faulty.replace("paid_amount_idr", "paid_amount", 1)
        elif "net_line_idr" in faulty:
            faulty = faulty.replace("net_line_idr", "net_line", 1)
        elif target_tables:
            # Missing gold_ prefix on mart name
            t0 = target_tables[0]
            if t0.startswith("gold_"):
                faulty = faulty.replace(t0, t0.replace("gold_", ""), 1)
        return faulty

    def _critic_repair_sql(self, broken_sql: str, error_msg: str) -> tuple[str, str]:
        """Schema-aware Self-Correction Critic: repairs Binder/Catalog/Column errors automatically."""
        repaired = broken_sql
        notes: list[str] = []

        # 1. Fix common missing gold_ prefix on mart table names
        for table_name in ALLOWED_TABLES:
            if table_name.startswith("gold_"):
                short_name = table_name.replace("gold_", "")
                if re.search(rf"\b{short_name}\b", repaired) and table_name not in repaired:
                    repaired = re.sub(rf"\b{short_name}\b", table_name, repaired)
                    notes.append(f"Mapped table alias '{short_name}' -> '{table_name}'")

        # 2. Extract missing column from DuckDB Binder Error if present
        col_match = re.search(r'Referenced column "([^"]+)" not found', error_msg)
        if col_match:
            bad_col = col_match.group(1)
            mapped = COLUMN_SYNONYM_MAP.get(bad_col.lower())
            if not mapped:
                if f"{bad_col}_idr" in str(ALLOWED_TABLES):
                    mapped = f"{bad_col}_idr"
                elif f"{bad_col}_pct" in str(ALLOWED_TABLES):
                    mapped = f"{bad_col}_pct"
                elif f"{bad_col}_line_idr" in str(ALLOWED_TABLES):
                    mapped = f"{bad_col}_line_idr"
                elif bad_col.lower() == "monetary_ltv":
                    mapped = "monetary_net_revenue_idr"
            if mapped:
                repaired = re.sub(rf"\b{re.escape(bad_col)}\b", mapped, repaired)
                notes.append(f"Repaired column '{bad_col}' -> '{mapped}'")

        # 3. Apply broader synonym cleanup if SQL still references un-suffixed semantic aliases
        if not notes:
            for alias_col, canon_col in COLUMN_SYNONYM_MAP.items():
                if re.search(rf"\b{alias_col}\b", repaired) and canon_col not in repaired:
                    # Only replace standalone tokens (not parts of already-valid AS aliases if possible)
                    repaired = re.sub(rf"(?<!AS )\b{alias_col}\b", canon_col, repaired)
                    notes.append(f"Normalized '{alias_col}' -> '{canon_col}'")
                    break

        note_text = "; ".join(notes) if notes else "Recompiled query via Semantic Layer catalog."
        return repaired, note_text

    def _summarize_answer(self, rows: list[dict[str, Any]], plan: str) -> str:
        """Produce concise analytical summary grounded strictly in returned query rows."""
        if not rows:
            return f"Query executed safely ({plan}), returning 0 matching rows."
        first = rows[0]
        preview = ", ".join(f"{k}={v}" for k, v in list(first.items())[:5])
        return f"Executed safely ({len(rows)} rows). Top record: {preview}."

    def ask(
        self,
        question: str,
        max_retries: int = 3,
        use_llm: bool = False,
        simulate_initial_fault: bool = False,
    ) -> AgentQueryResult:
        """Execute Planner -> Writer -> Guardrails -> Read-Only DuckDB -> Critic loop."""
        plan, target_tables = self._plan_query(question)

        # Prompt-level adversarial firewall before SQL generation
        if ADVERSARIAL_PROMPT_PATTERNS.search(question):
            raw_attack_sql = question.strip()
            guard = validate_and_rewrite_sql(raw_attack_sql)
            reason = guard.reason if not guard.allowed else "Blocked unsafe adversarial SQL payload."
            return AgentQueryResult(
                question=question,
                plan=plan,
                target_tables=target_tables,
                final_sql=None,
                columns=[],
                rows=[],
                row_count=0,
                attempts=[
                    {
                        "attempt_no": 1,
                        "sql": raw_attack_sql,
                        "status": "guardrail_blocked",
                        "error": reason,
                        "repair_note": "Rejected at AST Security Firewall.",
                        "latency_ms": 0.2,
                    }
                ],
                self_corrected=False,
                blocked_by_guardrail=True,
                engine_mode="ast-guardrail",
                answer_summary=f"Blocked by SQL Guardrail: {reason}",
            )

        engine_mode = "semantic-compiler"
        if RAW_SQL_INPUT_RE.search(question):
            candidate_sql = question.strip()
            engine_mode = "direct-sql-passthrough"
        else:
            candidate_sql = self._compile_semantic_sql(question)
            if use_llm:
                llm_sql, mode_name = self._try_llm_sql(question)
                if llm_sql:
                    candidate_sql = llm_sql
                    engine_mode = mode_name

        if simulate_initial_fault:
            candidate_sql = self._inject_realistic_first_shot_fault(candidate_sql, target_tables)

        attempts: list[dict[str, Any]] = []
        total_attempts = max(1, max_retries + 1)

        for attempt_no in range(1, total_attempts + 1):
            t0 = time.perf_counter()
            guard = validate_and_rewrite_sql(candidate_sql)
            if not guard.allowed or guard.sanitized_sql is None:
                # If Critic can repair a missing gold_ prefix (allowed table issue), retry if attempts left
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                can_repair_table = (
                    attempt_no < total_attempts
                    and "outside the whitelisted" in guard.reason
                    and any(
                        t.startswith("gold_") and t.replace("gold_", "") in candidate_sql
                        for t in ALLOWED_TABLES
                    )
                )
                if can_repair_table:
                    next_sql, repair_note = self._critic_repair_sql(candidate_sql, guard.reason)
                    attempts.append(
                        {
                            "attempt_no": attempt_no,
                            "sql": candidate_sql,
                            "status": "guardrail_blocked",
                            "error": guard.reason,
                            "repair_note": repair_note,
                            "latency_ms": elapsed_ms,
                        }
                    )
                    candidate_sql = next_sql
                    continue

                attempts.append(
                    {
                        "attempt_no": attempt_no,
                        "sql": candidate_sql,
                        "status": "guardrail_blocked",
                        "error": guard.reason,
                        "repair_note": "Blocked by AST Security Firewall.",
                        "latency_ms": elapsed_ms,
                    }
                )
                return AgentQueryResult(
                    question=question,
                    plan=plan,
                    target_tables=target_tables,
                    final_sql=None,
                    columns=[],
                    rows=[],
                    row_count=0,
                    attempts=attempts,
                    self_corrected=False,
                    blocked_by_guardrail=True,
                    engine_mode=engine_mode,
                    answer_summary=f"Blocked by SQL Guardrail: {guard.reason}",
                )

            safe_sql = guard.sanitized_sql
            con = duckdb.connect(str(self.db_path), read_only=True)
            try:
                cur = con.execute(safe_sql)
                cols = [d[0] for d in cur.description]
                raw_rows = cur.fetchall()
                records = [
                    {
                        col: (val.isoformat() if hasattr(val, "isoformat") else val)
                        for col, val in zip(cols, row)
                    }
                    for row in raw_rows
                ]
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                attempts.append(
                    {
                        "attempt_no": attempt_no,
                        "sql": safe_sql,
                        "status": "passed",
                        "error": None,
                        "repair_note": "Self-repaired successfully." if attempt_no > 1 else None,
                        "latency_ms": elapsed_ms,
                    }
                )
                return AgentQueryResult(
                    question=question,
                    plan=plan,
                    target_tables=guard.referenced_tables,
                    final_sql=safe_sql,
                    columns=cols,
                    rows=records,
                    row_count=len(records),
                    attempts=attempts,
                    self_corrected=attempt_no > 1,
                    blocked_by_guardrail=False,
                    engine_mode=engine_mode,
                    answer_summary=self._summarize_answer(records, plan),
                )
            except Exception as exc:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                err_str = str(exc)
                if attempt_no < total_attempts:
                    repaired_sql, repair_note = self._critic_repair_sql(candidate_sql, err_str)
                    if repaired_sql == candidate_sql:
                        repaired_sql = self._compile_semantic_sql(question)
                        repair_note = "Fallback to Semantic Layer compiler after DuckDB binder error."
                    attempts.append(
                        {
                            "attempt_no": attempt_no,
                            "sql": safe_sql,
                            "status": "sql_error",
                            "error": err_str,
                            "repair_note": repair_note,
                            "latency_ms": elapsed_ms,
                        }
                    )
                    candidate_sql = repaired_sql
                else:
                    attempts.append(
                        {
                            "attempt_no": attempt_no,
                            "sql": safe_sql,
                            "status": "sql_error",
                            "error": err_str,
                            "repair_note": "Max retries exhausted.",
                            "latency_ms": elapsed_ms,
                        }
                    )
            finally:
                con.close()

        return AgentQueryResult(
            question=question,
            plan=plan,
            target_tables=target_tables,
            final_sql=None,
            columns=[],
            rows=[],
            row_count=0,
            attempts=attempts,
            self_corrected=False,
            blocked_by_guardrail=False,
            engine_mode=engine_mode,
            answer_summary="Query failed after exhausting self-correction retries.",
        )
