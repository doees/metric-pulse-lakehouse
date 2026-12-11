-- Gold Mart: gold_mart_customer_rfm
-- Customer Recency, Frequency, Monetary (RFM) segmentation and LTV metrics.

WITH max_ref_date AS (
    SELECT MAX(order_date) AS snapshot_date
    FROM silver_orders
),
order_values AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_date,
        SUM(oi.net_line_idr) AS order_net_idr
    FROM silver_orders o
    INNER JOIN silver_order_items oi
        ON o.order_id = oi.order_id
    WHERE o.order_status <> 'cancelled'
    GROUP BY o.order_id, o.customer_id, o.order_date
),
customer_refunds AS (
    SELECT
        o.customer_id,
        SUM(r.refund_amount_idr) AS refund_total_idr
    FROM silver_refunds r
    INNER JOIN silver_orders o
        ON r.order_id = o.order_id
    WHERE r.refund_status = 'approved'
    GROUP BY o.customer_id
),
customer_stats AS (
    SELECT
        c.customer_id,
        c.full_name,
        c.segment,
        c.region,
        c.acquisition_channel,
        c.signup_date,
        MIN(ov.order_date) AS first_order_date,
        MAX(ov.order_date) AS last_order_date,
        COALESCE(
            DATE_DIFF('day', MAX(ov.order_date), (SELECT snapshot_date FROM max_ref_date)),
            999
        ) AS recency_days,
        COUNT(DISTINCT ov.order_id) AS frequency_orders,
        ROUND(SUM(COALESCE(ov.order_net_idr, 0.0)), 2) AS monetary_net_revenue_idr,
        ROUND(MAX(COALESCE(cr.refund_total_idr, 0.0)), 2) AS refund_total_idr
    FROM silver_customers c
    LEFT JOIN order_values ov
        ON c.customer_id = ov.customer_id
    LEFT JOIN customer_refunds cr
        ON c.customer_id = cr.customer_id
    GROUP BY
        c.customer_id,
        c.full_name,
        c.segment,
        c.region,
        c.acquisition_channel,
        c.signup_date
)
SELECT
    customer_id,
    full_name,
    segment,
    region,
    acquisition_channel,
    signup_date,
    first_order_date,
    last_order_date,
    recency_days,
    frequency_orders,
    monetary_net_revenue_idr,
    refund_total_idr,
    CASE
        WHEN frequency_orders >= 5 AND recency_days <= 30 AND monetary_net_revenue_idr >= 12000000 THEN 'Champions'
        WHEN frequency_orders >= 3 AND recency_days <= 60 THEN 'Loyal'
        WHEN frequency_orders >= 1 AND recency_days <= 45 THEN 'Potential Loyalist'
        WHEN frequency_orders >= 2 AND recency_days > 60 THEN 'At Risk'
        ELSE 'Hibernating'
    END AS rfm_tier
FROM customer_stats
ORDER BY monetary_net_revenue_idr DESC, customer_id ASC;
