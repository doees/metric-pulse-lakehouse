-- Silver Model: silver_refunds
-- Deduplicates refund events and enforces positive refund amounts linked to silver orders.

WITH ranked AS (
    SELECT
        TRIM(r.refund_id) AS refund_id,
        TRIM(r.order_id) AS order_id,
        LOWER(TRIM(r.refund_reason)) AS refund_reason,
        CAST(r.refund_amount_idr AS DOUBLE) AS refund_amount_idr,
        LOWER(TRIM(r.refund_status)) AS refund_status,
        CAST(r.refunded_at AS TIMESTAMP) AS refunded_at,
        CAST(r.ingested_at AS TIMESTAMP) AS ingested_at,
        ROW_NUMBER() OVER (
            PARTITION BY TRIM(r.refund_id)
            ORDER BY CAST(r.ingested_at AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_refunds r
    INNER JOIN silver_orders o
        ON TRIM(r.order_id) = o.order_id
    WHERE r.refund_id IS NOT NULL
      AND CAST(r.refund_amount_idr AS DOUBLE) > 0
)
SELECT
    refund_id,
    order_id,
    refund_reason,
    refund_amount_idr,
    refund_status,
    refunded_at,
    ingested_at
FROM ranked
WHERE rn = 1;
