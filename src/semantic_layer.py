"""Semantic Layer: certified business metrics, whitelisted lakehouse catalog, and column glossary."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CertifiedMetric:
    """Authoritative KPI definition exposed to the Agentic SQL Planner & Critic."""

    name: str
    display_name: str
    sql_expression: str
    source_table: str
    unit: str
    description: str
    synonyms: tuple[str, ...]


ALLOWED_TABLES: dict[str, list[str]] = {
    "gold_mart_daily_revenue": [
        "order_date",
        "order_month",
        "channel",
        "order_count",
        "completed_orders",
        "unique_customers",
        "gross_revenue_idr",
        "discount_amount_idr",
        "net_revenue_idr",
        "cogs_idr",
        "gross_profit_idr",
        "gross_margin_pct",
        "refunded_amount_idr",
        "payment_fees_idr",
        "net_profit_idr",
        "aov_idr",
    ],
    "gold_mart_cohort_retention": [
        "cohort_month",
        "activity_month",
        "months_since_signup",
        "cohort_size",
        "active_customers",
        "retention_rate_pct",
        "cohort_net_revenue_idr",
    ],
    "gold_mart_customer_rfm": [
        "customer_id",
        "full_name",
        "segment",
        "region",
        "acquisition_channel",
        "signup_date",
        "first_order_date",
        "last_order_date",
        "recency_days",
        "frequency_orders",
        "monetary_net_revenue_idr",
        "refund_total_idr",
        "rfm_tier",
    ],
    "gold_mart_category_unit_economics": [
        "category",
        "order_month",
        "units_sold",
        "line_items_count",
        "unique_orders",
        "gross_sales_idr",
        "discount_amount_idr",
        "net_sales_idr",
        "total_cogs_idr",
        "gross_profit_idr",
        "gross_margin_pct",
        "allocated_refund_idr",
        "return_rate_pct",
    ],
    "silver_customers": [
        "customer_id",
        "email",
        "full_name",
        "segment",
        "region",
        "acquisition_channel",
        "signup_date",
        "ingested_at",
    ],
    "silver_orders": [
        "order_id",
        "customer_id",
        "order_ts",
        "order_date",
        "order_month",
        "order_status",
        "channel",
        "promo_code",
        "shipping_fee_idr",
        "ingested_at",
    ],
    "silver_order_items": [
        "order_item_id",
        "order_id",
        "product_id",
        "product_name",
        "category",
        "quantity",
        "unit_price_idr",
        "unit_cogs_idr",
        "discount_pct",
        "gross_line_idr",
        "discount_line_idr",
        "net_line_idr",
        "cogs_line_idr",
        "ingested_at",
    ],
    "silver_payments": [
        "payment_id",
        "order_id",
        "payment_method",
        "payment_status",
        "paid_amount_idr",
        "payment_fee_idr",
        "paid_at",
        "ingested_at",
    ],
    "silver_refunds": [
        "refund_id",
        "order_id",
        "refund_reason",
        "refund_amount_idr",
        "refund_status",
        "refunded_at",
        "ingested_at",
    ],
}


CERTIFIED_METRICS: list[CertifiedMetric] = [
    CertifiedMetric(
        name="net_revenue_idr",
        display_name="Net Revenue (IDR)",
        sql_expression="ROUND(SUM(net_revenue_idr), 2)",
        source_table="gold_mart_daily_revenue",
        unit="IDR",
        description="Revenue after line-item discounts excluding cancelled orders.",
        synonyms=("net revenue", "revenue", "sales", "pendapatan bersih", "omzet"),
    ),
    CertifiedMetric(
        name="gross_profit_idr",
        display_name="Gross Profit (IDR)",
        sql_expression="ROUND(SUM(gross_profit_idr), 2)",
        source_table="gold_mart_daily_revenue",
        unit="IDR",
        description="Net revenue minus COGS.",
        synonyms=("gross profit", "laba kotor", "profit"),
    ),
    CertifiedMetric(
        name="net_profit_idr",
        display_name="Net Contribution Profit (IDR)",
        sql_expression="ROUND(SUM(net_profit_idr), 2)",
        source_table="gold_mart_daily_revenue",
        unit="IDR",
        description="Net revenue minus COGS, approved refunds, and payment gateway fees.",
        synonyms=("net profit", "contribution profit", "laba bersih"),
    ),
    CertifiedMetric(
        name="gross_margin_pct",
        display_name="Gross Margin (%)",
        sql_expression="ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2)",
        source_table="gold_mart_daily_revenue",
        unit="%",
        description="Weighted gross margin percentage.",
        synonyms=("margin", "gross margin", "margin percentage"),
    ),
    CertifiedMetric(
        name="aov_idr",
        display_name="Average Order Value (IDR)",
        sql_expression="ROUND(SUM(net_revenue_idr) / NULLIF(SUM(order_count), 0), 2)",
        source_table="gold_mart_daily_revenue",
        unit="IDR",
        description="Net revenue divided by non-cancelled order count.",
        synonyms=("aov", "average order value", "basket size"),
    ),
    CertifiedMetric(
        name="retention_rate_pct",
        display_name="Cohort Retention Rate (%)",
        sql_expression="ROUND(AVG(retention_rate_pct), 2)",
        source_table="gold_mart_cohort_retention",
        unit="%",
        description="Active cohort customers divided by initial cohort size * 100.",
        synonyms=("retention", "cohort retention", "repeat rate"),
    ),
    CertifiedMetric(
        name="return_rate_pct",
        display_name="Refund / Return Rate (%)",
        sql_expression="ROUND((SUM(allocated_refund_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2)",
        source_table="gold_mart_category_unit_economics",
        unit="%",
        description="Allocated refund IDR as share of net category sales.",
        synonyms=("return rate", "refund rate"),
    ),
    CertifiedMetric(
        name="customer_ltv_idr",
        display_name="Customer Lifetime Net Revenue (IDR)",
        sql_expression="ROUND(SUM(monetary_net_revenue_idr), 2)",
        source_table="gold_mart_customer_rfm",
        unit="IDR",
        description="Cumulative net spend per customer.",
        synonyms=("ltv", "lifetime value", "customer spend", "rfm monetary"),
    ),
]


COLUMN_SYNONYM_MAP: dict[str, str] = {
    "net_revenue": "net_revenue_idr",
    "revenue": "net_revenue_idr",
    "gross_revenue": "gross_revenue_idr",
    "net_profit": "net_profit_idr",
    "gross_profit": "gross_profit_idr",
    "gross_margin": "gross_margin_pct",
    "aov": "aov_idr",
    "refunded_amount": "refunded_amount_idr",
    "net_sales": "net_sales_idr",
    "gross_sales": "gross_sales_idr",
    "cogs": "cogs_idr",
    "retention_rate": "retention_rate_pct",
    "monetary": "monetary_net_revenue_idr",
    "ltv": "monetary_net_revenue_idr",
    "frequency": "frequency_orders",
    "recency": "recency_days",
}


def get_schema_prompt_context() -> str:
    """Format allowed tables and columns as compact structured schema prompt text."""
    lines: list[str] = ["### Whitelisted Lakehouse Tables (DuckDB)"]
    for table, cols in ALLOWED_TABLES.items():
        lines.append(f"- {table}: {', '.join(cols)}")
    lines.append("\n### Certified Metrics")
    for metric in CERTIFIED_METRICS:
        lines.append(
            f"- {metric.name} ({metric.unit}) on {metric.source_table}: {metric.sql_expression} — {metric.description}"
        )
    return "\n".join(lines)
