-- Scope freeze-time checks to the batch being frozen.
-- This avoids scanning every historical batch through truth.integrity_issues.

CREATE OR REPLACE FUNCTION truth.guard_batch() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    phone_mode TEXT;
    probability NUMERIC;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Generation batches cannot be deleted' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.frozen_at IS NOT NULL OR NEW.frozen_at IS NULL
       OR (to_jsonb(NEW) - 'frozen_at') <> (to_jsonb(OLD) - 'frozen_at') THEN
        RAISE EXCEPTION 'Only freezing an unfrozen batch is permitted' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM truth.people WHERE batch_id = OLD.batch_id) THEN
        RAISE EXCEPTION 'Cannot freeze an empty batch' USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM truth.people p
        JOIN reference.issuers b ON b.issuer_id = p.bank_id
        JOIN reference.issuers m ON m.issuer_id = p.medical_provider_id
        JOIN reference.issuers h ON h.issuer_id = p.health_insurance_company_id
        WHERE p.batch_id = OLD.batch_id
          AND (b.issuer_kind <> 'bank' OR m.issuer_kind <> 'medical_provider'
               OR h.issuer_kind <> 'health_insurer')
    ) THEN
        RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM truth.people p
        WHERE p.batch_id = OLD.batch_id
          AND (p.date_of_birth > OLD.reference_date - INTERVAL '18 years'
            OR p.date_of_birth <= OLD.reference_date - INTERVAL '81 years'
            OR p.passport_issue_date > OLD.reference_date
            OR p.passport_exp_date <= OLD.reference_date
            OR reference.month_end(make_date(p.credit_card_exp_year, p.credit_card_exp_month, 1)) < OLD.reference_date)
    ) THEN
        RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
    END IF;

    phone_mode := OLD.settings ->> 'phone_geography_mode';
    IF phone_mode = 'state_probability' THEN
        IF jsonb_typeof(OLD.settings #> '{config,phone,same_state_probability}') IS DISTINCT FROM 'number' THEN
            RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
        END IF;
        probability := (OLD.settings #>> '{config,phone,same_state_probability}')::NUMERIC;
        IF probability NOT BETWEEN 0 AND 1 THEN
            RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (
            SELECT 1
            FROM truth.people p
            JOIN reference.locations l USING (city_state_zip_id)
            LEFT JOIN reference.area_codes a ON a.area_code = substr(p.full_phone_number, 1, 3)
            WHERE p.batch_id = OLD.batch_id
              AND (a.area_code IS NULL OR (probability = 1 AND a.state_code <> l.state_code)
                   OR (probability = 0 AND a.state_code = l.state_code))
        ) THEN
            RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
        END IF;
    ELSIF coalesce((OLD.settings ->> 'match_phone_region')::BOOLEAN, true) THEN
        -- Legacy strict geography remains pending; the 008 view reports every
        -- person in this mode, so retain that freeze prohibition exactly.
        RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM truth.people p
        CROSS JOIN unnest(ARRAY[
            'first_name','last_name','full_phone_number','date_of_birth','social_security_number',
            'dl_number','passport_number','bank_account_number','credit_card_number',
            'medical_record_number','health_insurance_member_id','username','ip_address']) AS f(field_name)
        LEFT JOIN truth.value_provenance v
          ON v.person_id = p.person_id AND v.field_name = f.field_name
        WHERE p.batch_id = OLD.batch_id AND v.person_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Identifier provenance is incomplete' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM truth.value_provenance v
        JOIN truth.people p USING (person_id)
        WHERE p.batch_id = OLD.batch_id
          AND v.field_name NOT IN (
              SELECT a.attname
              FROM pg_catalog.pg_attribute a
              WHERE a.attrelid = 'truth.people'::regclass
                AND a.attnum > 0 AND NOT a.attisdropped)
    ) THEN
        RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM truth.value_provenance v
        JOIN truth.people p USING (person_id)
        LEFT JOIN reference.format_rules r USING (rule_id)
        WHERE p.batch_id = OLD.batch_id
          AND (v.validation_class = 'synthetic_unverified' OR r.verification_status = 'pending_verification')
    ) THEN
        RAISE EXCEPTION 'Unverified identifier rules cannot enter a frozen batch' USING ERRCODE = 'check_violation';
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
WHERE v.field_name NOT IN (
    SELECT a.attname
    FROM pg_catalog.pg_attribute a
    WHERE a.attrelid = 'truth.people'::regclass
      AND a.attnum > 0 AND NOT a.attisdropped
);
