-- Order-grain fact table: one row per order with revenue, margin, logistics, payment & review.
-- Revenue recognition rule: only delivered, non-fraudulent orders generate revenue.
CREATE OR REPLACE TABLE marts.fct_orders AS
WITH lines AS (
    SELECT i.order_id,
           sum(i.gross_amount)                                 AS gross_amount,
           sum(i.net_amount)                                   AS net_amount,
           sum(i.gross_amount - i.net_amount)                  AS discount_amount,
           sum(i.quantity * p.unit_cost)                       AS cogs,
           sum(i.quantity)                                     AS n_units,
           count(*)                                            AS n_lines,
           arg_max(p.category, i.unit_price)                   AS main_category,
           sum(i.net_amount) FILTER (WHERE p.category = 'gift_cards')  / nullif(sum(i.net_amount), 0) AS gift_card_share,
           sum(i.net_amount) FILTER (WHERE p.category = 'electronics') / nullif(sum(i.net_amount), 0) AS electronics_share
    FROM staging.order_items i
    JOIN staging.products p USING (product_id)
    GROUP BY 1
)
SELECT
    o.order_id, o.customer_id, o.order_ts,
    date_trunc('month', o.order_ts)::DATE                      AS order_month,
    o.platform, o.promo_code, o.promo_code IS NOT NULL         AS used_promo,
    o.status, o.promised_days, o.delivery_days, COALESCE(o.is_late, FALSE) AS is_late,
    o.shipping_fee,
    COALESCE(l.gross_amount, 0)                                AS gross_amount,
    COALESCE(l.discount_amount, 0)                             AS discount_amount,
    COALESCE(l.net_amount, 0)                                  AS net_amount,
    COALESCE(l.cogs, 0)                                        AS cogs,
    l.n_units, l.n_lines, l.main_category,
    COALESCE(l.gift_card_share, 0)                             AS gift_card_share,
    COALESCE(l.electronics_share, 0)                           AS electronics_share,
    p.payment_method, p.amount_eur AS paid_amount,
    COALESCE(p.is_chargeback, FALSE)                           AS is_fraud,
    p.fraud_type,
    r.review_score,
    CASE WHEN o.status = 'delivered' AND NOT COALESCE(p.is_chargeback, FALSE)
         THEN COALESCE(l.net_amount, 0) ELSE 0 END             AS recognized_revenue,
    CASE WHEN o.status = 'delivered' AND NOT COALESCE(p.is_chargeback, FALSE)
         THEN COALESCE(l.net_amount, 0) - COALESCE(l.cogs, 0) ELSE 0 END AS gross_margin,
    CASE WHEN COALESCE(p.is_chargeback, FALSE) THEN p.amount_eur ELSE 0 END AS fraud_loss
FROM staging.orders o
LEFT JOIN lines l            USING (order_id)
LEFT JOIN staging.payments p USING (order_id)
LEFT JOIN staging.reviews r  USING (order_id);
