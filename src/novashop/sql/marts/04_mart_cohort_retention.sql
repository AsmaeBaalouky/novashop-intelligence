-- Monthly acquisition cohorts: share of each cohort still purchasing N months later.
CREATE OR REPLACE TABLE marts.cohort_retention AS
WITH legit AS (
    SELECT customer_id, cohort_month FROM marts.dim_customers
    WHERE NOT is_fraud_account AND n_orders > 0
),
activity AS (
    SELECT DISTINCT f.customer_id, l.cohort_month,
           date_diff('month', l.cohort_month, f.order_month) AS month_offset
    FROM marts.fct_orders f JOIN legit l USING (customer_id)
    WHERE f.status <> 'canceled' AND NOT f.is_fraud
),
counts AS (
    SELECT cohort_month, month_offset, count(*) AS active_customers
    FROM activity GROUP BY 1, 2
)
SELECT cohort_month, month_offset, active_customers,
       max(active_customers) FILTER (WHERE month_offset = 0) OVER (PARTITION BY cohort_month) AS cohort_size,
       round(active_customers / max(active_customers) FILTER (WHERE month_offset = 0)
             OVER (PARTITION BY cohort_month), 4)                                         AS retention_rate
FROM counts
ORDER BY 1, 2;
