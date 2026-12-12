-- Customer dimension with lifetime aggregates. Accounts opened by fraud rings are
-- flagged and excluded from every customer-behaviour analysis downstream.
CREATE OR REPLACE TABLE marts.dim_customers AS
WITH agg AS (
    SELECT customer_id,
           min(order_ts)                                   AS first_order_ts,
           max(order_ts)                                   AS last_order_ts,
           count(*)                                        AS n_orders,
           sum(recognized_revenue)                         AS lifetime_revenue,
           sum(gross_margin)                               AS lifetime_margin,
           avg(is_late::INT)                               AS late_rate,
           avg(review_score)                               AS avg_review,
           bool_or(fraud_type = 'fraud_ring')              AS is_fraud_account,
           bool_or(fraud_type = 'account_takeover')        AS was_ato_victim
    FROM marts.fct_orders
    WHERE status <> 'canceled'
    GROUP BY 1
)
SELECT c.*,
       a.first_order_ts, a.last_order_ts,
       COALESCE(a.n_orders, 0)                             AS n_orders,
       COALESCE(a.lifetime_revenue, 0)                     AS lifetime_revenue,
       COALESCE(a.lifetime_margin, 0)                      AS lifetime_margin,
       a.late_rate, a.avg_review,
       COALESCE(a.is_fraud_account, FALSE)                 AS is_fraud_account,
       COALESCE(a.was_ato_victim, FALSE)                   AS was_ato_victim,
       date_trunc('month', a.first_order_ts)::DATE         AS cohort_month
FROM staging.customers c
LEFT JOIN agg a USING (customer_id);
