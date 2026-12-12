-- RFM segmentation at the reference date ({{ref_date}}).
-- R and M use quintiles; F uses business thresholds because order counts are heavily tied.
CREATE OR REPLACE TABLE marts.rfm AS
WITH base AS (
    SELECT customer_id, acquisition_channel, region,
           date_diff('day', last_order_ts, TIMESTAMP '{{ref_date}} 23:59:59') AS recency_days,
           n_orders AS frequency, lifetime_revenue AS monetary
    FROM marts.dim_customers
    WHERE NOT is_fraud_account AND n_orders > 0
),
scored AS (
    SELECT *,
           ntile(5) OVER (ORDER BY recency_days DESC)   AS r_score,
           CASE WHEN frequency >= 9 THEN 5 WHEN frequency >= 5 THEN 4 WHEN frequency >= 3 THEN 3
                WHEN frequency = 2 THEN 2 ELSE 1 END    AS f_score,
           ntile(5) OVER (ORDER BY monetary)            AS m_score
    FROM base
)
SELECT *,
       CASE
           WHEN r_score >= 4 AND f_score >= 4 THEN 'Champions'
           WHEN r_score >= 3 AND f_score >= 3 THEN 'Loyal'
           WHEN r_score >= 4 AND f_score <= 2 THEN 'Promising'
           WHEN r_score = 3  AND f_score <= 2 THEN 'Need attention'
           WHEN r_score <= 2 AND f_score >= 3 THEN 'At risk'
           WHEN r_score = 2  AND f_score <= 2 THEN 'About to sleep'
           ELSE 'Hibernating'
       END AS segment
FROM scored;
