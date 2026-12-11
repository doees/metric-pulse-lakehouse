"""Security tests for AST SQL Guardrails (sqlglot read-only & table whitelist enforcement)."""

from __future__ import annotations

import pytest

from src.sql_guardrails import MAX_LIMIT, validate_and_rewrite_sql


def test_allows_safe_gold_and_silver_select_and_injects_limit() -> None:
    sql = (
        "SELECT channel, SUM(net_revenue_idr) AS total_rev "
        "FROM gold_mart_daily_revenue GROUP BY channel ORDER BY total_rev DESC"
    )
    res = validate_and_rewrite_sql(sql)
    assert res.allowed is True
    assert res.sanitized_sql is not None
    assert "LIMIT 200" in res.sanitized_sql.upper()
    assert res.referenced_tables == ["gold_mart_daily_revenue"]


def test_allows_cte_without_mistaking_cte_alias_for_physical_table() -> None:
    sql = (
        "WITH top_cat AS (SELECT category, SUM(net_sales_idr) AS rev "
        "FROM gold_mart_category_unit_economics GROUP BY category) "
        "SELECT * FROM top_cat ORDER BY rev DESC LIMIT 1000"
    )
    res = validate_and_rewrite_sql(sql)
    assert res.allowed is True
    assert res.sanitized_sql is not None
    assert f"LIMIT {MAX_LIMIT}" in res.sanitized_sql.upper()
    assert res.referenced_tables == ["gold_mart_category_unit_economics"]


@pytest.mark.parametrize(
    "payload",
    [
        "DROP TABLE silver_orders;",
        "DELETE FROM gold_mart_daily_revenue;",
        "UPDATE silver_customers SET segment = 'Enterprise';",
        "INSERT INTO silver_orders VALUES ('x', 'y');",
        "SELECT * FROM gold_mart_daily_revenue; DROP TABLE silver_customers;",
        "COPY silver_customers TO 'out.csv' (FORMAT CSV);",
        "SELECT * FROM read_parquet('data/bronze/bronze_customers.parquet');",
        "SELECT * FROM duckdb_secrets();",
        "SELECT * FROM silver_orders -- comment injection",
        "SELECT * FROM bronze_customers LIMIT 10;",
        "SELECT * FROM information_schema.tables;",
        "ATTACH 'evil.duckdb' AS evil;",
    ],
)
def test_blocks_all_adversarial_and_unwhitelisted_sql(payload: str) -> None:
    res = validate_and_rewrite_sql(payload)
    assert res.allowed is False
    assert res.sanitized_sql is None
