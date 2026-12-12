CREATE OR REPLACE TABLE staging.orders AS
WITH typed AS (
    SELECT order_id, customer_id, order_status AS status,
           CAST(order_purchase_timestamp AS TIMESTAMP)       AS purchase_ts,
           TRY_CAST(order_approved_at AS TIMESTAMP)          AS approved_ts,
           TRY_CAST(order_delivered_carrier_date AS TIMESTAMP)  AS carrier_ts,
           TRY_CAST(order_delivered_customer_date AS TIMESTAMP) AS delivered_ts,
           CAST(order_estimated_delivery_date AS TIMESTAMP)  AS estimated_ts
    FROM raw.orders
)
SELECT *,
       -- a 'delivered' status without a delivery date cannot be measured: excluded from SLA metrics
       status = 'delivered' AND delivered_ts IS NOT NULL                       AS is_measurable_delivery,
       date_diff('hour', purchase_ts, estimated_ts) / 24.0                     AS promised_days,
       date_diff('hour', purchase_ts, delivered_ts) / 24.0                     AS delivery_days,
       date_diff('day', CAST(estimated_ts AS DATE), CAST(delivered_ts AS DATE)) AS delay_days,
       CAST(delivered_ts AS DATE) > CAST(estimated_ts AS DATE)                 AS is_late,
       carrier_ts < purchase_ts                                                AS has_impossible_carrier_ts
FROM typed;
