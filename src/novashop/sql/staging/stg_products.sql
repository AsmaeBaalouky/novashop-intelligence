-- Product catalogue. Missing unit costs are imputed with the category median margin
-- (and flagged) so that margin KPIs are never silently biased.
CREATE OR REPLACE TABLE staging.products AS
WITH typed AS (
    SELECT product_id, category, product_name,
           CAST(list_price AS DOUBLE) AS list_price,
           TRY_CAST(unit_cost AS DOUBLE) AS unit_cost
    FROM raw.products
),
cat_margin AS (
    SELECT category, median(1 - unit_cost / list_price) AS median_margin
    FROM typed WHERE unit_cost IS NOT NULL GROUP BY category
)
SELECT t.product_id, t.category, t.product_name, t.list_price,
       COALESCE(t.unit_cost, round(t.list_price * (1 - m.median_margin), 2)) AS unit_cost,
       t.unit_cost IS NULL AS is_cost_imputed
FROM typed t JOIN cat_margin m USING (category);
