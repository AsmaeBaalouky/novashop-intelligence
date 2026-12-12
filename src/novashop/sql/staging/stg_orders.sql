-- Orders: remove ingestion replays, reconcile two timestamp formats, derive delivery SLA.
CREATE OR REPLACE TABLE staging.orders AS
WITH dedup AS (
    SELECT DISTINCT ON (order_id) *
    FROM raw.orders
    ORDER BY order_id, _loaded_at DESC
)
SELECT
    order_id,
    customer_id,
    COALESCE(try_strptime(order_ts, '%Y-%m-%d %H:%M:%S'),
             try_strptime(order_ts, '%d/%m/%Y %H:%M'))      AS order_ts,   -- legacy export format
    platform,
    NULLIF(promo_code, '')                                  AS promo_code,
    CAST(promised_days AS INTEGER)                          AS promised_days,
    TRY_CAST(TRY_CAST(delivery_days AS DOUBLE) AS INTEGER)  AS delivery_days,
    status,
    CAST(shipping_fee AS DOUBLE)                            AS shipping_fee,
    TRY_CAST(TRY_CAST(delivery_days AS DOUBLE) AS INTEGER) > CAST(promised_days AS INTEGER) AS is_late
FROM dedup;
