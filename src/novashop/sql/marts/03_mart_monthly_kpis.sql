-- Executive monthly KPIs (legit activity), plus fraud exposure.
CREATE OR REPLACE TABLE marts.monthly_kpis AS
WITH firsts AS (
    SELECT customer_id, cohort_month FROM marts.dim_customers WHERE NOT is_fraud_account
)
SELECT
    f.order_month                                                             AS month,
    count(*) FILTER (WHERE f.status <> 'canceled' AND NOT f.is_fraud)          AS orders,
    round(sum(f.recognized_revenue), 2)                                       AS revenue,
    round(sum(f.gross_margin), 2)                                             AS gross_margin,
    round(sum(f.recognized_revenue) / nullif(count(*) FILTER (WHERE f.recognized_revenue > 0), 0), 2) AS aov,
    count(DISTINCT f.customer_id) FILTER (WHERE NOT f.is_fraud AND f.status <> 'canceled') AS active_customers,
    count(DISTINCT f.customer_id) FILTER (WHERE fi.cohort_month = f.order_month) AS new_customers,
    round(avg(f.is_late::INT) FILTER (WHERE f.status <> 'canceled' AND NOT f.is_fraud), 4) AS late_delivery_rate,
    round(avg(f.review_score), 3)                                             AS avg_review,
    round(avg(f.used_promo::INT), 4)                                          AS promo_share,
    count(*) FILTER (WHERE f.is_fraud)                                        AS fraud_orders,
    round(sum(f.fraud_loss), 2)                                               AS fraud_loss_eur
FROM marts.fct_orders f
LEFT JOIN firsts fi USING (customer_id)
GROUP BY 1
ORDER BY 1;
