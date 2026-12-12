-- One order can be paid in several parts (e.g. voucher + card): aggregated per order.
CREATE OR REPLACE TABLE staging.payments AS
SELECT order_id,
       sum(CAST(payment_value AS DOUBLE))                               AS payment_value,
       arg_max(payment_type, CAST(payment_value AS DOUBLE))             AS main_payment_type,
       max(CAST(payment_installments AS INTEGER))                       AS installments,
       count(*)                                                         AS n_payment_parts,
       bool_or(payment_type = 'voucher')                                AS used_voucher
FROM raw.payments
GROUP BY 1;
