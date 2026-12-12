-- Order-grain fact table (one row per order), enriched with logistics, payment, review and
-- customer<->seller distance. Orders after the analysis cutoff ({{analysis_cutoff}}) are excluded:
-- the dataset tails off in Sept-Oct 2018 with only a handful of orders.
CREATE OR REPLACE TABLE marts.fct_orders AS
WITH items AS (
    SELECT i.order_id,
           count(*)                         AS n_items,
           count(DISTINCT i.seller_id)      AS n_sellers,
           sum(i.price)                     AS items_value,
           sum(i.freight_value)             AS freight_value,
           sum(p.weight_g)                  AS weight_g,
           sum(p.volume_cm3)                AS volume_cm3,
           arg_max(p.category, i.price)     AS main_category,
           arg_max(i.seller_id, i.price)    AS main_seller_id,
           max(i.shipping_limit_ts)         AS shipping_limit_ts
    FROM staging.order_items i
    LEFT JOIN staging.products p USING (product_id)
    GROUP BY 1
)
SELECT
    o.order_id, c.customer_unique_id, o.purchase_ts,
    date_trunc('month', o.purchase_ts)::DATE                AS month,
    o.status, c.state AS customer_state, s.state AS seller_state,
    c.state = s.state                                       AS same_state,
    it.* EXCLUDE (order_id),
    p.payment_value, p.main_payment_type, p.installments, p.used_voucher,
    r.review_score, r.has_comment,
    o.promised_days, o.delivery_days, o.delay_days, o.is_late, o.is_measurable_delivery,
    o.carrier_ts, o.delivered_ts, o.estimated_ts,
    o.carrier_ts > it.shipping_limit_ts                     AS seller_dispatched_late,
    2 * 6371 * asin(sqrt(
        pow(sin(radians(g2.lat - g1.lat) / 2), 2)
        + cos(radians(g1.lat)) * cos(radians(g2.lat)) * pow(sin(radians(g2.lng - g1.lng) / 2), 2)
    ))                                                      AS distance_km
FROM staging.orders o
JOIN staging.customers c          USING (customer_id)
LEFT JOIN items it                USING (order_id)
LEFT JOIN staging.sellers s       ON s.seller_id = it.main_seller_id
LEFT JOIN staging.payments p      USING (order_id)
LEFT JOIN staging.reviews r       USING (order_id)
LEFT JOIN staging.geolocation g1  ON g1.zip_prefix = c.zip_prefix
LEFT JOIN staging.geolocation g2  ON g2.zip_prefix = s.zip_prefix
WHERE o.purchase_ts < TIMESTAMP '{{analysis_cutoff}}' + INTERVAL 1 DAY;
