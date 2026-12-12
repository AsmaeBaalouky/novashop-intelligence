CREATE OR REPLACE TABLE marts.state_performance AS
SELECT customer_state,
       count(*)                                                   AS orders,
       round(avg(is_late::INT), 4)                                AS late_rate,
       round(avg(delivery_days), 2)                               AS avg_delivery_days,
       round(avg(promised_days), 2)                               AS avg_promised_days,
       round(avg(review_score), 3)                                AS avg_review,
       round(sum(freight_value) / sum(items_value), 4)            AS freight_share,
       round(median(distance_km), 0)                             AS median_distance_km
FROM marts.fct_orders
WHERE is_measurable_delivery
GROUP BY 1 ORDER BY orders DESC;
