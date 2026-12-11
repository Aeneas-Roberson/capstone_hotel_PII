-- Bulk-load support for large clean batches.
--
-- The provenance trigger still validates every row.  This migration only
-- replaces information_schema's view-based lookup with pg_attribute's
-- catalog cache path and adds the indexes used by batch freeze/audit joins.

CREATE OR REPLACE FUNCTION truth.people_field_exists(candidate VARCHAR)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
PARALLEL SAFE
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_attribute
        WHERE attrelid = 'truth.people'::regclass
          AND attnum > 0
          AND NOT attisdropped
          AND attname = candidate
    )
$$;

-- permissions.sql ran before this migration, so explicitly restore its
-- function-execution boundary for this newly created helper.
REVOKE ALL ON FUNCTION truth.people_field_exists(VARCHAR) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION truth.people_field_exists(VARCHAR)
    TO capstone_generator, capstone_document_writer, capstone_evaluator, capstone_reader;

CREATE INDEX IF NOT EXISTS people_batch_id_idx
    ON truth.people (batch_id);

CREATE INDEX IF NOT EXISTS people_city_state_zip_id_idx
    ON truth.people (city_state_zip_id);

CREATE INDEX IF NOT EXISTS value_provenance_field_person_idx
    ON truth.value_provenance (field_name, person_id);

CREATE INDEX IF NOT EXISTS format_rules_field_rule_idx
    ON reference.format_rules (field_name, rule_id);

CREATE OR REPLACE FUNCTION truth.guard_provenance_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE frozen TIMESTAMPTZ;
BEGIN
    SELECT b.frozen_at INTO frozen FROM truth.generation_batches b JOIN truth.people p USING (batch_id)
        WHERE p.person_id=NEW.person_id FOR UPDATE OF b;
    IF NOT FOUND OR frozen IS NOT NULL THEN
        RAISE EXCEPTION 'Provenance requires an existing, unfrozen person batch' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT truth.people_field_exists(NEW.field_name) THEN
        RAISE EXCEPTION 'Unknown canonical field: %', NEW.field_name USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.rule_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM reference.format_rules
        WHERE rule_id=NEW.rule_id AND field_name=NEW.field_name) THEN
        RAISE EXCEPTION 'Provenance rule field mismatch' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.pool_value_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM reference.pool_values v JOIN reference.value_pools p USING (pool_id)
        WHERE v.value_id=NEW.pool_value_id AND p.field_name=NEW.field_name) THEN
        RAISE EXCEPTION 'Provenance pool field mismatch' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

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
WHERE NOT truth.people_field_exists(v.field_name);
