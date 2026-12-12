-- A customer can edit a review: keep only the latest version per order.
CREATE OR REPLACE TABLE staging.reviews AS
SELECT order_id, CAST(review_score AS INTEGER) AS review_score, CAST(review_ts AS TIMESTAMP) AS review_ts
FROM raw.reviews
QUALIFY row_number() OVER (PARTITION BY order_id ORDER BY CAST(review_ts AS TIMESTAMP) DESC) = 1;
