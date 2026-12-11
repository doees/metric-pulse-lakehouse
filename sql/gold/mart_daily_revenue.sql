-- Gold Mart: gold_mart_daily_revenue
-- Daily revenue, unit economics, refunds, payment fees, and AOV by acquisition/order channel.

WITH order_item_agg AS (
    SELECT
        order_id,
        SUM(gross_line_idr) AS order_gross_idr,
        SUM(discount_line_idr) AS order_discount_idr,
        SUM(net_line_idr) AS order_net_idr,
        SUM(cogs_line_idr) AS order_cogs_idr
    FROM silver_order_items
    GROUP BY order_id
),
payment_agg AS (
    SELECT
        order_id,
        SUM(payment_fee_idr) AS order_payment_fee_idr
    FROM silver_payments
    WHERE payment_status = 'paid'
    GROUP BY order_id
),
refund_agg AS (
    SELECT
        order_id,
        SUM(refund_amount_idr) AS order_refund_idr
    FROM silver_refunds
    WHERE refund_status = 'approved'
    GROUP BY order_id
)
SELECT
    o.order_date,
    o.order_month,
    o.channel,
    COUNT(DISTINCT o.order_id) AS order_count,
    COUNT(DISTINCT CASE WHEN o.order_status = 'completed' THEN o.order_id END) AS completed_orders,
    COUNT(DISTINCT o.customer_id) AS unique_customers,
    ROUND(SUM(COALESCE(oi.order_gross_idr, 0.0)), 2) AS gross_revenue_idr,
    ROUND(SUM(COALESCE(oi.order_discount_idr, 0.0)), 2) AS discount_amount_idr,
    ROUND(SUM(COALESCE(oi.order_net_idr, 0.0)), 2) AS net_revenue_idr,
    ROUND(SUM(COALESCE(oi.order_cogs_idr, 0.0)), 2) AS cogs_idr,
    ROUND(SUM(COALESCE(oi.order_net_idr, 0.0) - COALESCE(oi.order_cogs_idr, 0.0)), 2) AS gross_profit_idr,
    ROUND(
        CASE
            WHEN SUM(COALESCE(oi.order_net_idr, 0.0)) > 0
            THEN (SUM(COALESCE(oi.order_net_idr, 0.0) - COALESCE(oi.order_cogs_idr, 0.0)) / SUM(oi.order_net_idr)) * 100.0
            ELSE 0.0
        END,
        2
    ) AS gross_margin_pct,
    ROUND(SUM(COALESCE(rf.order_refund_idr, 0.0)), 2) AS refunded_amount_idr,
    ROUND(SUM(COALESCE(pa.order_payment_fee_idr, 0.0)), 2) AS payment_fees_idr,
    ROUND(
        SUM(
            COALESCE(oi.order_net_idr, 0.0)
            - COALESCE(oi.order_cogs_idr, 0.0)
            - COALESCE(rf.order_refund_idr, 0.0)
            - COALESCE(pa.order_payment_fee_idr, 0.0)
        ),
        2
    ) AS net_profit_idr,
    ROUND(
        CASE
            WHEN COUNT(DISTINCT o.order_id) > 0
            THEN SUM(COALESCE(oi.order_net_idr, 0.0)) / COUNT(DISTINCT o.order_id)
            ELSE 0.0
        END,
        2
    ) AS aov_idr
FROM silver_orders o
INNER JOIN order_item_agg oi
    ON o.order_id = oi.order_id
LEFT JOIN payment_agg pa
    ON o.order_id = pa.order_id
LEFT JOIN refund_agg rf
    ON o.order_id = rf.order_id
WHERE o.order_status <> 'cancelled'
GROUP BY o.order_date, o.order_month, o.channel
ORDER BY o.order_date ASC, o.channel ASC;
