CREATE OR REPLACE TABLE staging.sellers AS
SELECT seller_id, lpad(seller_zip_code_prefix, 5, '0') AS zip_prefix,
       lower(trim(seller_city)) AS city, upper(trim(seller_state)) AS state
FROM raw.sellers;
