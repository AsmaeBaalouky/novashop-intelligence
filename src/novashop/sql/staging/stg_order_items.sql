-- Order lines. Physically impossible lines (price <= 0, quantity <= 0) are moved to a
-- quarantine table for the source team instead of being silently "fixed".
CREATE OR REPLACE TABLE staging.order_items_quarantine AS
SELECT *, CASE WHEN CAST(unit_price AS DOUBLE) <= 0 THEN 'non_positive_price'
               ELSE 'non_positive_quantity' END AS rejection_reason
FROM raw.order_items
WHERE CAST(unit_price AS DOUBLE) <= 0 OR CAST(quantity AS INTEGER) <= 0;

CREATE OR REPLACE TABLE staging.order_items AS
SELECT order_id, product_id,
       CAST(quantity AS INTEGER)     AS quantity,
       CAST(unit_price AS DOUBLE)    AS unit_price,
       CAST(discount_pct AS DOUBLE)  AS discount_pct,
       CAST(quantity AS INTEGER) * CAST(unit_price AS DOUBLE)                                   AS gross_amount,
       CAST(quantity AS INTEGER) * CAST(unit_price AS DOUBLE) * (1 - CAST(discount_pct AS DOUBLE)) AS net_amount
FROM raw.order_items
WHERE CAST(unit_price AS DOUBLE) > 0 AND CAST(quantity AS INTEGER) > 0;
