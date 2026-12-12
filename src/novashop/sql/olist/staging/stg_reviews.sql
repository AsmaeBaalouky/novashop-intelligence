-- Some orders have several reviews (customer answered twice): keep the latest answer.
CREATE OR REPLACE TABLE staging.reviews AS
SELECT order_id, CAST(review_score AS INTEGER) AS review_score,
       CAST(review_creation_date AS TIMESTAMP) AS review_ts,
       review_comment_message IS NOT NULL AND length(trim(review_comment_message)) > 0 AS has_comment
FROM raw.reviews
QUALIFY row_number() OVER (PARTITION BY order_id
                           ORDER BY CAST(review_answer_timestamp AS TIMESTAMP) DESC, review_id) = 1;
