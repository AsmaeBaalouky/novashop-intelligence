-- Who is responsible for a late delivery: the seller (handed over to the carrier after the
-- shipping deadline) or the carrier (got the parcel on time, delivered late)?
CREATE OR REPLACE TABLE marts.lateness_root_cause AS
SELECT CASE WHEN seller_dispatched_late THEN 'Seller dispatched late'
            WHEN seller_dispatched_late IS NULL THEN 'Unknown'
            ELSE 'Carrier delay' END                  AS cause,
       count(*)                                        AS late_orders,
       round(avg(delay_days), 2)                       AS avg_delay_days,
       round(avg(review_score), 3)                     AS avg_review
FROM marts.fct_orders
WHERE is_measurable_delivery AND is_late
GROUP BY 1 ORDER BY late_orders DESC;
