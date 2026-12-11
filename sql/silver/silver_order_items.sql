-- Silver Model: silver_order_items
-- Enforces positive quantities, prices, COGS, valid discount range, and order FK integrity.

WITH ranked AS (
    SELECT
        TRIM(oi.order_item_id) AS order_item_id,
        TRIM(oi.order_id) AS order_id,
        TRIM(oi.product_id) AS product_id,
        TRIM(oi.product_name) AS product_name,
        TRIM(oi.category) AS category,
        CAST(oi.quantity AS INTEGER) AS quantity,
        CAST(oi.unit_price_idr AS DOUBLE) AS unit_price_idr,
        CAST(oi.unit_cogs_idr AS DOUBLE) AS unit_cogs_idr,
        CAST(oi.discount_pct AS DOUBLE) AS discount_pct,
        CAST(oi.quantity AS DOUBLE) * CAST(oi.unit_price_idr AS DOUBLE) AS gross_line_idr,
        CAST(oi.quantity AS DOUBLE) * CAST(oi.unit_price_idr AS DOUBLE) * CAST(oi.discount_pct AS DOUBLE) AS discount_line_idr,
        CAST(oi.quantity AS DOUBLE) * CAST(oi.unit_price_idr AS DOUBLE) * (1.0 - CAST(oi.discount_pct AS DOUBLE)) AS net_line_idr,
        CAST(oi.quantity AS DOUBLE) * CAST(oi.unit_cogs_idr AS DOUBLE) AS cogs_line_idr,
        CAST(oi.ingested_at AS TIMESTAMP) AS ingested_at,
        ROW_NUMBER() OVER (
            PARTITION BY TRIM(oi.order_item_id)
            ORDER BY CAST(oi.ingested_at AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_order_items oi
    INNER JOIN silver_orders o
        ON TRIM(oi.order_id) = o.order_id
    WHERE oi.order_item_id IS NOT NULL
      AND CAST(oi.quantity AS INTEGER) > 0
      AND CAST(oi.unit_price_idr AS DOUBLE) > 0
      AND CAST(oi.unit_cogs_idr AS DOUBLE) > 0
      AND CAST(oi.discount_pct AS DOUBLE) BETWEEN 0.0 AND 0.60
)
SELECT
    order_item_id,
    order_id,
    product_id,
    product_name,
    category,
    quantity,
    unit_price_idr,
    unit_cogs_idr,
    discount_pct,
    ROUND(gross_line_idr, 2) AS gross_line_idr,
    ROUND(discount_line_idr, 2) AS discount_line_idr,
    ROUND(net_line_idr, 2) AS net_line_idr,
    ROUND(cogs_line_idr, 2) AS cogs_line_idr,
    ingested_at
FROM ranked
WHERE rn = 1;
