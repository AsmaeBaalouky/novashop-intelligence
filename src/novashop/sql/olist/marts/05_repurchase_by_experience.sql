-- Do customers come back? 180-day repurchase after the first order, by first experience.
CREATE OR REPLACE TABLE marts.repurchase_by_experience AS
WITH ranked AS (
    SELECT *, row_number() OVER (PARTITION BY customer_unique_id ORDER BY purchase_ts, order_id) AS rn
    FROM marts.fct_orders WHERE status NOT IN ('canceled', 'unavailable')
),
firsts AS (
    SELECT f.customer_unique_id, f.is_late, f.review_score, f.purchase_ts,
           EXISTS (SELECT 1 FROM ranked r WHERE r.customer_unique_id = f.customer_unique_id AND r.rn > 1
                     AND r.purchase_ts <= f.purchase_ts + INTERVAL 180 DAY) AS repurchased_180d
    FROM ranked f
    WHERE f.rn = 1 AND f.is_measurable_delivery
      AND f.purchase_ts <= TIMESTAMP '{{analysis_cutoff}}' - INTERVAL 180 DAY
)
SELECT CASE WHEN is_late THEN 'Late' ELSE 'On time' END                 AS first_delivery,
       CASE WHEN review_score IS NULL THEN 'No review'
            WHEN review_score <= 2 THEN 'Negative (1-2)'
            WHEN review_score = 3 THEN 'Neutral (3)' ELSE 'Positive (4-5)' END AS first_review,
       count(*)                                                       AS customers,
       round(avg(repurchased_180d::INT), 4)                           AS repurchase_rate_180d
FROM firsts GROUP BY ALL ORDER BY 1, 2;
