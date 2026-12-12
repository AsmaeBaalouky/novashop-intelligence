-- Does a bad first experience kill the relationship?
-- 90-day repurchase rate after the first delivered order, by delivery punctuality and review.
CREATE OR REPLACE TABLE marts.first_order_experience AS
WITH ranked AS (
    SELECT f.*, row_number() OVER (PARTITION BY f.customer_id ORDER BY f.order_ts) AS rn
    FROM marts.fct_orders f
    JOIN marts.dim_customers d USING (customer_id)
    WHERE NOT d.is_fraud_account AND f.status <> 'canceled'
),
first_orders AS (
    SELECT * FROM ranked
    WHERE rn = 1 AND status = 'delivered'
      AND order_ts <= TIMESTAMP '{{ref_date}}' - INTERVAL 90 DAY
),
outcome AS (
    SELECT fo.customer_id, fo.is_late, fo.review_score,
           EXISTS (SELECT 1 FROM ranked r
                   WHERE r.customer_id = fo.customer_id AND r.rn > 1
                     AND r.order_ts <= fo.order_ts + INTERVAL 90 DAY) AS repurchased_90d
    FROM first_orders fo
)
SELECT CASE WHEN is_late THEN 'Late delivery' ELSE 'On time' END AS first_delivery,
       CASE WHEN review_score IS NULL THEN 'No review'
            WHEN review_score <= 2 THEN 'Negative (1-2)'
            WHEN review_score = 3 THEN 'Neutral (3)'
            ELSE 'Positive (4-5)' END                          AS first_review,
       count(*)                                                AS customers,
       round(avg(repurchased_90d::INT), 4)                     AS repurchase_rate_90d
FROM outcome
GROUP BY ALL
ORDER BY 1, 2;
