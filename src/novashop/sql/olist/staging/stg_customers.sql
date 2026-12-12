-- Trap #1 of this dataset: customer_id is generated PER ORDER. The real person is
-- customer_unique_id. Any retention metric built on customer_id is silently wrong (0 % repeat).
CREATE OR REPLACE TABLE staging.customers AS
SELECT customer_id,
       customer_unique_id,
       lpad(customer_zip_code_prefix, 5, '0') AS zip_prefix,   -- leading zeros lost by spreadsheets
       lower(trim(customer_city))              AS city,
       upper(trim(customer_state))             AS state
FROM raw.customers;
