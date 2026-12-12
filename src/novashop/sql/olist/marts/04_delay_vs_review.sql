-- How satisfaction reacts to delivery punctuality (delivered & reviewed orders).
CREATE OR REPLACE TABLE marts.delay_vs_review AS
SELECT CASE WHEN delay_days <= -15 THEN '1. 15+ days early'
            WHEN delay_days <= -8  THEN '2. 8-14 days early'
            WHEN delay_days <= 0   THEN '3. 0-7 days early'
            WHEN delay_days <= 3   THEN '4. 1-3 days late'
            WHEN delay_days <= 7   THEN '5. 4-7 days late'
            WHEN delay_days <= 14  THEN '6. 8-14 days late'
            ELSE                        '7. 15+ days late' END AS delay_bucket,
       count(*)                                               AS orders,
       round(avg(review_score), 3)                            AS avg_review,
       round(avg((review_score <= 2)::INT), 4)                AS share_negative,
       round(avg(has_comment::INT), 4)                        AS share_with_comment
FROM marts.fct_orders
WHERE is_measurable_delivery AND review_score IS NOT NULL
GROUP BY 1 ORDER BY 1;
