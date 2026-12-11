-- Silver Model: silver_customers
-- Deduplicates by latest ingested_at, normalizes text attributes, and enforces PK & email contract.

WITH ranked AS (
    SELECT
        TRIM(customer_id) AS customer_id,
        LOWER(TRIM(email)) AS email,
        TRIM(full_name) AS full_name,
        CASE LOWER(TRIM(segment))
            WHEN 'enterprise' THEN 'Enterprise'
            WHEN 'smb' THEN 'SMB'
            WHEN 'consumer' THEN 'Consumer'
            ELSE TRIM(segment)
        END AS segment,
        CASE LOWER(TRIM(region))
            WHEN 'jakarta' THEN 'Jakarta'
            WHEN 'surabaya' THEN 'Surabaya'
            WHEN 'bandung' THEN 'Bandung'
            WHEN 'medan' THEN 'Medan'
            WHEN 'bali' THEN 'Bali'
            WHEN 'yogyakarta' THEN 'Yogyakarta'
            ELSE TRIM(region)
        END AS region,
        TRIM(acquisition_channel) AS acquisition_channel,
        CAST(signup_date AS DATE) AS signup_date,
        CAST(ingested_at AS TIMESTAMP) AS ingested_at,
        ROW_NUMBER() OVER (
            PARTITION BY TRIM(customer_id)
            ORDER BY CAST(ingested_at AS TIMESTAMP) DESC
        ) AS rn
    FROM bronze_customers
    WHERE customer_id IS NOT NULL
      AND TRIM(customer_id) <> ''
      AND email IS NOT NULL
      AND CONTAINS(email, '@')
)
SELECT
    customer_id,
    email,
    full_name,
    segment,
    region,
    acquisition_channel,
    signup_date,
    ingested_at
FROM ranked
WHERE rn = 1
  AND segment IN ('Enterprise', 'SMB', 'Consumer');
