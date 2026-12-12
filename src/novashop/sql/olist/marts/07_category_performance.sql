CREATE OR REPLACE TABLE marts.category_performance AS
SELECT main_category AS category,
       count(*)                                         AS orders,
       round(sum(items_value), 2)                       AS revenue_brl,
       round(avg(review_score), 3)                      AS avg_review,
       round(avg((review_score <= 2)::INT), 4)          AS share_negative,
       round(avg(is_late::INT) FILTER (WHERE is_measurable_delivery), 4) AS late_rate
FROM marts.fct_orders
WHERE status NOT IN ('canceled', 'unavailable') AND main_category IS NOT NULL
GROUP BY 1 HAVING count(*) >= 300
ORDER BY revenue_brl DESC;
