CREATE OR REPLACE TABLE marts.cohort_retention AS
WITH act AS (
    SELECT DISTINCT f.customer_unique_id, d.cohort_month,
           date_diff('month', d.cohort_month, f.month) AS month_offset
    FROM marts.fct_orders f JOIN marts.dim_customers d USING (customer_unique_id)
    WHERE f.status NOT IN ('canceled', 'unavailable')
),
c AS (SELECT cohort_month, month_offset, count(*) AS active FROM act GROUP BY 1, 2)
SELECT cohort_month, month_offset, active,
       max(active) FILTER (WHERE month_offset = 0) OVER (PARTITION BY cohort_month) AS cohort_size,
       round(active / max(active) FILTER (WHERE month_offset = 0) OVER (PARTITION BY cohort_month), 5) AS retention_rate
FROM c ORDER BY 1, 2;
