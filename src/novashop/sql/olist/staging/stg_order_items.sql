CREATE OR REPLACE TABLE staging.order_items AS
SELECT order_id,
       CAST(order_item_id AS INTEGER)            AS item_seq,
       product_id, seller_id,
       CAST(shipping_limit_date AS TIMESTAMP)    AS shipping_limit_ts,
       CAST(price AS DOUBLE)                     AS price,
       CAST(freight_value AS DOUBLE)             AS freight_value
FROM raw.order_items;
