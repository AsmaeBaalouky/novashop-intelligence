-- 1M rows for ~19k zip prefixes (many GPS points per prefix), some outside Brazil.
-- Keep one robust point per prefix: the median of points inside Brazil's bounding box.
CREATE OR REPLACE TABLE staging.geolocation AS
SELECT lpad(geolocation_zip_code_prefix, 5, '0') AS zip_prefix,
       median(CAST(geolocation_lat AS DOUBLE))   AS lat,
       median(CAST(geolocation_lng AS DOUBLE))   AS lng,
       count(*)                                  AS n_points
FROM raw.geolocation
WHERE CAST(geolocation_lat AS DOUBLE) BETWEEN -34.0 AND 5.3
  AND CAST(geolocation_lng AS DOUBLE) BETWEEN -74.0 AND -34.0
GROUP BY 1;
