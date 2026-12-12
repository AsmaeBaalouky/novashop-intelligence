-- One row per real person (customer_unique_id).
CREATE OR REPLACE TABLE marts.dim_customers AS
SELECT customer_unique_id,
       min(purchase_ts)                         AS first_purchase_ts,
       max(purchase_ts)                         AS last_purchase_ts,
       count(*)                                 AS n_orders,
       sum(payment_value)                       AS total_spent,
       arg_min(customer_state, purchase_ts)     AS state,
       date_trunc('month', min(purchase_ts))::DATE AS cohort_month
FROM marts.fct_orders
WHERE status NOT IN ('canceled', 'unavailable')
GROUP BY 1;
