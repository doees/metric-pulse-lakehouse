-- Gold Mart: gold_mart_cohort_retention
-- Monthly customer signup cohort retention matrix and cohort net revenue.

WITH customer_cohorts AS (
    SELECT
        customer_id,
        DATE_TRUNC('month', signup_date)::DATE AS cohort_month_date,
        STRFTIME(signup_date, '%Y-%m') AS cohort_month
    FROM silver_customers
),
cohort_sizes AS (
    SELECT
        cohort_month,
        cohort_month_date,
        COUNT(DISTINCT customer_id) AS cohort_size
    FROM customer_cohorts
    GROUP BY cohort_month, cohort_month_date
),
order_net AS (
    SELECT
        o.order_id,
        o.customer_id,
        DATE_TRUNC('month', o.order_date)::DATE AS activity_month_date,
        STRFTIME(o.order_date, '%Y-%m') AS activity_month,
        SUM(oi.net_line_idr) AS order_net_idr
    FROM silver_orders o
    INNER JOIN silver_order_items oi
        ON o.order_id = oi.order_id
    WHERE o.order_status <> 'cancelled'
    GROUP BY o.order_id, o.customer_id, DATE_TRUNC('month', o.order_date)::DATE, STRFTIME(o.order_date, '%Y-%m')
),
cohort_activity AS (
    SELECT
        cc.cohort_month,
        onv.activity_month,
        DATE_DIFF('month', cc.cohort_month_date, onv.activity_month_date) AS months_since_signup,
        COUNT(DISTINCT onv.customer_id) AS active_customers,
        ROUND(SUM(onv.order_net_idr), 2) AS cohort_net_revenue_idr
    FROM customer_cohorts cc
    INNER JOIN order_net onv
        ON cc.customer_id = onv.customer_id
    WHERE onv.activity_month_date >= cc.cohort_month_date
    GROUP BY cc.cohort_month, onv.activity_month, DATE_DIFF('month', cc.cohort_month_date, onv.activity_month_date)
)
SELECT
    ca.cohort_month,
    ca.activity_month,
    ca.months_since_signup,
    cs.cohort_size,
    ca.active_customers,
    ROUND((CAST(ca.active_customers AS DOUBLE) / cs.cohort_size) * 100.0, 2) AS retention_rate_pct,
    ca.cohort_net_revenue_idr
FROM cohort_activity ca
INNER JOIN cohort_sizes cs
    ON ca.cohort_month = cs.cohort_month
ORDER BY ca.cohort_month ASC, ca.months_since_signup ASC;
