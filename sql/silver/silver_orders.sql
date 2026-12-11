-- Silver Model: silver_orders
-- Deduplicates orders, enforces non-negative shipping & customer referential integrity.

WITH ranked AS (
    SELECT
        TRIM(o.order_id) AS order_id,
        TRIM(o.customer_id) AS customer_id,
        CAST(o.order_ts AS TIMESTAMP) AS order_ts,
        CAST(CAST(o.order_ts AS TIMESTAMP) AS DATE) AS order_date,
        STRFTIME(CAST(o.order_ts AS TIMESTAMP), '%Y-%m') AS order_month,
        LOWER(TRIM(o.order_status)) AS order_status,
        LOWER(TRIM(o.channel)) AS channel,
        UPPER(TRIM(COALESCE(o.promo_code, 'NONE'))) AS promo_code,
        CAST(o.shipping_fee_idr AS DOUBLE) AS shipping_fee_idr,
        CAST(o.ingested_at AS TIMESTAMP) AS ingested_at,
        ROW_NUMBER() OVER (
            PARTITION BY TRIM(o.order_id)
            ORDER BY CAST(o.ingested_at AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_orders o
    INNER JOIN silver_customers c
        ON TRIM(o.customer_id) = c.customer_id
    WHERE o.order_id IS NOT NULL
      AND CAST(o.shipping_fee_idr AS DOUBLE) >= 0
      AND LOWER(TRIM(o.order_status)) IN ('completed', 'shipped', 'processing', 'cancelled', 'returned')
)
SELECT
    order_id,
    customer_id,
    order_ts,
    order_date,
    order_month,
    order_status,
    channel,
    promo_code,
    shipping_fee_idr,
    ingested_at
FROM ranked
WHERE rn = 1;
