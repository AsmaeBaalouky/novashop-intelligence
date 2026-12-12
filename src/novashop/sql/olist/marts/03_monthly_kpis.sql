CREATE OR REPLACE TABLE marts.monthly_kpis AS
SELECT f.month,
       count(*) FILTER (WHERE f.status NOT IN ('canceled', 'unavailable'))           AS orders,
       round(sum(f.items_value + f.freight_value)
             FILTER (WHERE f.status NOT IN ('canceled', 'unavailable')), 2)         AS gmv_brl,
       round(avg(f.payment_value) FILTER (WHERE f.status NOT IN ('canceled', 'unavailable')), 2) AS aov_brl,
       count(DISTINCT f.customer_unique_id) FILTER (WHERE d.cohort_month = f.month) AS new_customers,
       round(avg(f.is_late::INT) FILTER (WHERE f.is_measurable_delivery), 4)        AS late_rate,
       round(avg(f.delivery_days) FILTER (WHERE f.is_measurable_delivery), 2)       AS avg_delivery_days,
       round(avg(f.review_score), 3)                                                AS avg_review
FROM marts.fct_orders f
LEFT JOIN marts.dim_customers d USING (customer_unique_id)
GROUP BY 1 ORDER BY 1;
