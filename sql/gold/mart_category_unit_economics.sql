-- Gold Mart: gold_mart_category_unit_economics
-- Category-by-month sales, margin, COGS, and return-rate unit economics.

WITH order_totals AS (
    SELECT
        o.order_id,
        o.order_month,
        SUM(oi.net_line_idr) AS order_net_total
    FROM silver_orders o
    INNER JOIN silver_order_items oi
        ON o.order_id = oi.order_id
    WHERE o.order_status <> 'cancelled'
    GROUP BY o.order_id, o.order_month
),
refunds_by_order AS (
    SELECT
        order_id,
        SUM(refund_amount_idr) AS order_refund_idr
    FROM silver_refunds
    WHERE refund_status = 'approved'
    GROUP BY order_id
),
item_enriched AS (
    SELECT
        oi.category,
        o.order_month,
        o.order_id,
        oi.quantity,
        oi.gross_line_idr,
        oi.discount_line_idr,
        oi.net_line_idr,
        oi.cogs_line_idr,
        CASE
            WHEN ot.order_net_total > 0 AND rb.order_refund_idr IS NOT NULL
            THEN rb.order_refund_idr * (oi.net_line_idr / ot.order_net_total)
            ELSE 0.0
        END AS allocated_refund_idr
    FROM silver_order_items oi
    INNER JOIN silver_orders o
        ON oi.order_id = o.order_id
    INNER JOIN order_totals ot
        ON o.order_id = ot.order_id
    LEFT JOIN refunds_by_order rb
        ON o.order_id = rb.order_id
    WHERE o.order_status <> 'cancelled'
)
SELECT
    category,
    order_month,
    SUM(quantity) AS units_sold,
    COUNT(*) AS line_items_count,
    COUNT(DISTINCT order_id) AS unique_orders,
    ROUND(SUM(gross_line_idr), 2) AS gross_sales_idr,
    ROUND(SUM(discount_line_idr), 2) AS discount_amount_idr,
    ROUND(SUM(net_line_idr), 2) AS net_sales_idr,
    ROUND(SUM(cogs_line_idr), 2) AS total_cogs_idr,
    ROUND(SUM(net_line_idr - cogs_line_idr), 2) AS gross_profit_idr,
    ROUND(
        CASE
            WHEN SUM(net_line_idr) > 0
            THEN (SUM(net_line_idr - cogs_line_idr) / SUM(net_line_idr)) * 100.0
            ELSE 0.0
        END,
        2
    ) AS gross_margin_pct,
    ROUND(SUM(allocated_refund_idr), 2) AS allocated_refund_idr,
    ROUND(
        CASE
            WHEN SUM(net_line_idr) > 0
            THEN (SUM(allocated_refund_idr) / SUM(net_line_idr)) * 100.0
            ELSE 0.0
        END,
        2
    ) AS return_rate_pct
FROM item_enriched
GROUP BY category, order_month
ORDER BY order_month ASC, net_sales_idr DESC;
