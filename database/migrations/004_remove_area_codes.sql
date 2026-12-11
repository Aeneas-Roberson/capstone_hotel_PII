-- User withdrew the supplied area-code data pending a replacement.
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
SELECT 'phone_geography_pending', p.person_id::VARCHAR
FROM truth.people p JOIN truth.generation_batches b USING (batch_id)
WHERE coalesce((b.settings ->> 'match_phone_region')::BOOLEAN, true)
UNION ALL
SELECT 'provenance_field', v.person_id::VARCHAR || '/' || v.field_name
FROM truth.value_provenance v
WHERE v.field_name NOT IN (SELECT column_name FROM information_schema.columns
    WHERE table_schema = 'truth' AND table_name = 'people');

DROP TABLE reference.state_area_codes;
DROP TABLE reference.location_area_codes;
DROP TABLE reference.area_codes;
