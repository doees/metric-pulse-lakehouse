-- Silver Model: silver_payments
-- Deduplicates payments and filters non-negative amounts tied to valid silver orders.

WITH ranked AS (
    SELECT
        TRIM(p.payment_id) AS payment_id,
        TRIM(p.order_id) AS order_id,
        LOWER(TRIM(p.payment_method)) AS payment_method,
        LOWER(TRIM(p.payment_status)) AS payment_status,
        CAST(p.paid_amount_idr AS DOUBLE) AS paid_amount_idr,
        CAST(p.payment_fee_idr AS DOUBLE) AS payment_fee_idr,
        CAST(p.paid_at AS TIMESTAMP) AS paid_at,
        CAST(p.ingested_at AS TIMESTAMP) AS ingested_at,
        ROW_NUMBER() OVER (
            PARTITION BY TRIM(p.payment_id)
            ORDER BY CAST(p.ingested_at AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_payments p
    INNER JOIN silver_orders o
        ON TRIM(p.order_id) = o.order_id
    WHERE p.payment_id IS NOT NULL
      AND CAST(p.paid_amount_idr AS DOUBLE) >= 0
      AND CAST(p.payment_fee_idr AS DOUBLE) >= 0
)
SELECT
    payment_id,
    order_id,
    payment_method,
    payment_status,
    paid_amount_idr,
    payment_fee_idr,
    paid_at,
    ingested_at
FROM ranked
WHERE rn = 1;
