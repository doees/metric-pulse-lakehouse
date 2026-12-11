"""Automated Data Quality Contract suite (14 checks across Silver and Gold lakehouse layers)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import duckdb


@dataclass(frozen=True)
class QualityContractSpec:
    """Declarative Data Quality contract assertion returning 0 violations when healthy."""

    check_id: str
    layer: str
    table_name: str
    description: str
    sql_violation_query: str


QUALITY_CONTRACTS: list[QualityContractSpec] = [
    QualityContractSpec(
        check_id="DQ-01",
        layer="silver",
        table_name="silver_customers",
        description="customer_id primary key is non-null and strictly unique",
        sql_violation_query="""
            SELECT COUNT(*) FROM (
                SELECT customer_id
                FROM silver_customers
                GROUP BY customer_id
                HAVING customer_id IS NULL OR COUNT(*) > 1
            )
        """,
    ),
    QualityContractSpec(
        check_id="DQ-02",
        layer="silver",
        table_name="silver_customers",
        description="valid customer email format and canonical segment enum",
        sql_violation_query="""
            SELECT COUNT(*) FROM silver_customers
            WHERE email IS NULL OR NOT CONTAINS(email, '@')
               OR segment NOT IN ('Enterprise', 'SMB', 'Consumer')
        """,
    ),
    QualityContractSpec(
        check_id="DQ-03",
        layer="silver",
        table_name="silver_orders",
        description="order_id primary key is non-null and strictly unique",
        sql_violation_query="""
            SELECT COUNT(*) FROM (
                SELECT order_id
                FROM silver_orders
                GROUP BY order_id
                HAVING order_id IS NULL OR COUNT(*) > 1
            )
        """,
    ),
    QualityContractSpec(
        check_id="DQ-04",
        layer="silver",
        table_name="silver_orders",
        description="referential integrity: every order maps to a valid silver_customers record",
        sql_violation_query="""
            SELECT COUNT(*) FROM silver_orders o
            LEFT JOIN silver_customers c ON o.customer_id = c.customer_id
            WHERE c.customer_id IS NULL
        """,
    ),
    QualityContractSpec(
        check_id="DQ-05",
        layer="silver",
        table_name="silver_orders",
        description="shipping_fee_idr >= 0 and order_status in allowed state enum",
        sql_violation_query="""
            SELECT COUNT(*) FROM silver_orders
            WHERE shipping_fee_idr < 0
               OR order_status NOT IN ('completed', 'shipped', 'processing', 'cancelled', 'returned')
        """,
    ),
    QualityContractSpec(
        check_id="DQ-06",
        layer="silver",
        table_name="silver_order_items",
        description="order_item_id primary key is non-null and strictly unique",
        sql_violation_query="""
            SELECT COUNT(*) FROM (
                SELECT order_item_id
                FROM silver_order_items
                GROUP BY order_item_id
                HAVING order_item_id IS NULL OR COUNT(*) > 1
            )
        """,
    ),
    QualityContractSpec(
        check_id="DQ-07",
        layer="silver",
        table_name="silver_order_items",
        description="referential integrity: every order item maps to a valid silver_orders record",
        sql_violation_query="""
            SELECT COUNT(*) FROM silver_order_items oi
            LEFT JOIN silver_orders o ON oi.order_id = o.order_id
            WHERE o.order_id IS NULL
        """,
    ),
    QualityContractSpec(
        check_id="DQ-08",
        layer="silver",
        table_name="silver_order_items",
        description="positive quantity, price, COGS, and bounded discount_pct in [0, 0.60]",
        sql_violation_query="""
            SELECT COUNT(*) FROM silver_order_items
            WHERE quantity <= 0 OR unit_price_idr <= 0 OR unit_cogs_idr <= 0
               OR discount_pct < 0 OR discount_pct > 0.60
        """,
    ),
    QualityContractSpec(
        check_id="DQ-09",
        layer="silver",
        table_name="silver_payments",
        description="payment_id unique, non-negative paid_amount, and valid order FK",
        sql_violation_query="""
            SELECT
                (SELECT COUNT(*) FROM (
                    SELECT payment_id FROM silver_payments
                    GROUP BY payment_id HAVING payment_id IS NULL OR COUNT(*) > 1
                ))
                +
                (SELECT COUNT(*) FROM silver_payments p
                 LEFT JOIN silver_orders o ON p.order_id = o.order_id
                 WHERE o.order_id IS NULL OR p.paid_amount_idr < 0)
        """,
    ),
    QualityContractSpec(
        check_id="DQ-10",
        layer="silver",
        table_name="silver_refunds",
        description="refund_id unique, positive refund_amount_idr, and valid order FK",
        sql_violation_query="""
            SELECT
                (SELECT COUNT(*) FROM (
                    SELECT refund_id FROM silver_refunds
                    GROUP BY refund_id HAVING refund_id IS NULL OR COUNT(*) > 1
                ))
                +
                (SELECT COUNT(*) FROM silver_refunds r
                 LEFT JOIN silver_orders o ON r.order_id = o.order_id
                 WHERE o.order_id IS NULL OR r.refund_amount_idr <= 0)
        """,
    ),
    QualityContractSpec(
        check_id="DQ-11",
        layer="gold",
        table_name="gold_mart_daily_revenue",
        description="non-empty mart with non-negative net revenue and bounded gross margin",
        sql_violation_query="""
            SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END
                 + SUM(CASE WHEN net_revenue_idr < 0 OR gross_margin_pct < -100 OR gross_margin_pct > 100 THEN 1 ELSE 0 END)
            FROM gold_mart_daily_revenue
        """,
    ),
    QualityContractSpec(
        check_id="DQ-12",
        layer="gold",
        table_name="gold_mart_cohort_retention",
        description="retention_rate_pct strictly between 0 and 100 and non-negative cohort month delta",
        sql_violation_query="""
            SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END
                 + SUM(CASE WHEN retention_rate_pct < 0 OR retention_rate_pct > 100 OR months_since_signup < 0 THEN 1 ELSE 0 END)
            FROM gold_mart_cohort_retention
        """,
    ),
    QualityContractSpec(
        check_id="DQ-13",
        layer="gold",
        table_name="gold_mart_customer_rfm",
        description="every customer classified into valid RFM tier with non-negative monetary revenue",
        sql_violation_query="""
            SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END
                 + SUM(CASE WHEN monetary_net_revenue_idr < 0 OR rfm_tier NOT IN ('Champions', 'Loyal', 'Potential Loyalist', 'At Risk', 'Hibernating') THEN 1 ELSE 0 END)
            FROM gold_mart_customer_rfm
        """,
    ),
    QualityContractSpec(
        check_id="DQ-14",
        layer="gold",
        table_name="cross_mart_reconciliation",
        description="cross-mart revenue reconciliation between daily revenue and category unit economics (< 1 IDR drift)",
        sql_violation_query="""
            SELECT CASE
                WHEN ABS(
                    (SELECT COALESCE(SUM(net_revenue_idr), 0.0) FROM gold_mart_daily_revenue)
                    - (SELECT COALESCE(SUM(net_sales_idr), 0.0) FROM gold_mart_category_unit_economics)
                ) < 1.0 THEN 0 ELSE 1
            END
        """,
    ),
]


def run_quality_contracts(
    con: duckdb.DuckDBPyConnection,
    extra_checks: list[Callable[[duckdb.DuckDBPyConnection], dict]] | None = None,
) -> dict:
    """Execute all 14 Data Quality contracts against DuckDB connection."""
    results: list[dict] = []
    passed_count = 0

    for spec in QUALITY_CONTRACTS:
        row = con.execute(spec.sql_violation_query).fetchone()
        violations = int(row[0]) if row and row[0] is not None else 1
        passed = violations == 0
        if passed:
            passed_count += 1
        results.append(
            {
                "check_id": spec.check_id,
                "layer": spec.layer,
                "table_name": spec.table_name,
                "description": spec.description,
                "violations": violations,
                "passed": passed,
            }
        )

    if extra_checks:
        for fn in extra_checks:
            res = fn(con)
            if res.get("passed"):
                passed_count += 1
            results.append(res)

    total = len(results)
    return {
        "total_checks": total,
        "passed_checks": passed_count,
        "failed_checks": total - passed_count,
        "pass_rate_pct": round((passed_count / total) * 100.0, 2) if total else 0.0,
        "all_passed": passed_count == total,
        "checks": results,
    }
