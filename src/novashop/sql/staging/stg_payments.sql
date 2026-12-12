CREATE OR REPLACE TABLE staging.payments AS
SELECT payment_id, order_id,
       CAST(payment_ts AS TIMESTAMP)                 AS payment_ts,
       payment_method,
       CAST(amount_eur AS DOUBLE)                    AS amount_eur,
       CAST(installments AS INTEGER)                 AS installments,
       card_country, ip_country, device_id,
       CAST(is_new_device AS BOOLEAN)                AS is_new_device,
       CAST(n_attempts AS INTEGER)                   AS n_attempts,
       CAST(shipping_address_changed AS BOOLEAN)     AS shipping_address_changed,
       CAST(is_chargeback AS BOOLEAN)                AS is_chargeback,   -- label, known ~45 days later
       NULLIF(fraud_type, '')                        AS fraud_type
FROM raw.payments;
