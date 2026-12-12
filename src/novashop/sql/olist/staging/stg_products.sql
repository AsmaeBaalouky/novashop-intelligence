-- Categories are in Portuguese; 2 have no English translation and 610 products have no category.
-- Weights of 0 g are physically impossible -> NULL rather than a fake value.
CREATE OR REPLACE TABLE staging.products AS
SELECT p.product_id,
       COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category,
       p.product_category_name IS NOT NULL AND t.product_category_name_english IS NULL AS is_untranslated,
       NULLIF(TRY_CAST(p.product_weight_g AS DOUBLE), 0)                         AS weight_g,
       TRY_CAST(p.product_length_cm AS DOUBLE) * TRY_CAST(p.product_height_cm AS DOUBLE)
           * TRY_CAST(p.product_width_cm AS DOUBLE)                              AS volume_cm3,
       TRY_CAST(p.product_photos_qty AS INTEGER)                                 AS n_photos
FROM raw.products p
LEFT JOIN raw.category_translation t USING (product_category_name);
