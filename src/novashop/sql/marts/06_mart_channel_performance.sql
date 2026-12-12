-- Unit economics per acquisition channel, on customers with >= 180 days of history
-- (otherwise recent channels would look artificially worse).
CREATE OR REPLACE TABLE marts.channel_performance AS
WITH eligible AS (
    SELECT * FROM marts.dim_customers
    WHERE NOT is_fraud_account AND n_orders > 0
      AND first_order_ts <= TIMESTAMP '{{ref_date}}' - INTERVAL 180 DAY
),
rev180 AS (
    SELECT e.customer_id, e.acquisition_channel,
           sum(f.recognized_revenue) AS revenue_180d,
           sum(f.gross_margin)       AS margin_180d,
           count(*) FILTER (WHERE f.status <> 'canceled') AS orders_180d
    FROM eligible e
    JOIN marts.fct_orders f
      ON f.customer_id = e.customer_id
     AND f.order_ts < e.first_order_ts + INTERVAL 180 DAY
    GROUP BY 1, 2
)
SELECT acquisition_channel,
       count(*)                                     AS customers,
       round(avg(revenue_180d), 2)                  AS revenue_180d_per_customer,
       round(avg(margin_180d), 2)                   AS margin_180d_per_customer,
       round(avg((orders_180d >= 2)::INT), 4)       AS repeat_rate_180d,
       round(avg(orders_180d), 3)                   AS orders_180d_per_customer
FROM rev180
GROUP BY 1
ORDER BY margin_180d_per_customer DESC;
