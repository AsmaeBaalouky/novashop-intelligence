-- Clean customer master data: normalise text, derive e-mail risk signals.
CREATE OR REPLACE TABLE staging.customers AS
SELECT
    customer_id,
    CAST(signup_ts AS TIMESTAMP)                                  AS signup_ts,
    acquisition_channel,
    COALESCE(NULLIF(trim(region), ''), 'Unknown')                 AS region,
    -- ' LYON  ' / 'Lyon' -> 'Lyon' (keeps accents, fixes casing & padding)
    upper(substr(trim(city), 1, 1)) || lower(substr(trim(city), 2)) AS city,
    age_band,
    lower(trim(email))                                            AS email,
    split_part(lower(trim(email)), '@', 2)                        AS email_domain,
    split_part(lower(trim(email)), '@', 2) IN
        ('mailinator.com', 'tempmail.net', 'yopmail.com', 'guerrillamail.com') AS is_disposable_email,
    CAST(newsletter_optin AS BOOLEAN)                             AS newsletter_optin
FROM raw.customers
QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY _loaded_at DESC) = 1;
