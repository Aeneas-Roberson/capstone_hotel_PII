-- Support the user-selected probabilistic state-level phone policy.
-- Legacy strict geography remains pending; it is not silently relaxed.
CREATE OR REPLACE VIEW truth.integrity_issues AS
SELECT 'issuer_kind' AS issue, p.person_id::VARCHAR AS record_id
FROM truth.people p
JOIN reference.issuers b ON b.issuer_id = p.bank_id
JOIN reference.issuers m ON m.issuer_id = p.medical_provider_id
JOIN reference.issuers h ON h.issuer_id = p.health_insurance_company_id
WHERE b.issuer_kind <> 'bank' OR m.issuer_kind <> 'medical_provider' OR h.issuer_kind <> 'health_insurer'
UNION ALL
SELECT 'baseline_dates', p.person_id::VARCHAR
FROM truth.people p JOIN truth.generation_batches b USING (batch_id)
WHERE p.date_of_birth > b.reference_date - INTERVAL '18 years'
   OR p.date_of_birth <= b.reference_date - INTERVAL '81 years'
   OR p.passport_issue_date > b.reference_date OR p.passport_exp_date <= b.reference_date
   OR reference.month_end(make_date(p.credit_card_exp_year, p.credit_card_exp_month, 1)) < b.reference_date
UNION ALL
SELECT 'phone_geography', p.person_id::VARCHAR
FROM truth.people p JOIN truth.generation_batches b USING (batch_id)
JOIN reference.locations l USING (city_state_zip_id)
LEFT JOIN reference.area_codes a ON a.area_code = substr(p.full_phone_number,1,3)
WHERE CASE WHEN b.settings ->> 'phone_geography_mode' = 'state_probability'
THEN CASE
 WHEN jsonb_typeof(b.settings #> '{config,phone,same_state_probability}') IS DISTINCT FROM 'number' THEN true
 ELSE a.area_code IS NULL
   OR (b.settings #>> '{config,phone,same_state_probability}')::numeric NOT BETWEEN 0 AND 1
   OR ((b.settings #>> '{config,phone,same_state_probability}')::numeric = 1 AND a.state_code <> l.state_code)
   OR ((b.settings #>> '{config,phone,same_state_probability}')::numeric = 0 AND a.state_code = l.state_code)
 END
ELSE coalesce((b.settings ->> 'match_phone_region')::BOOLEAN, true) END
UNION ALL
SELECT 'provenance_field', v.person_id::VARCHAR || '/' || v.field_name
FROM truth.value_provenance v
WHERE v.field_name NOT IN (SELECT column_name FROM information_schema.columns
    WHERE table_schema = 'truth' AND table_name = 'people');

