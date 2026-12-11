-- PostgreSQL 17 schema, version 1. Install transactionally in a new database.
CREATE SCHEMA reference;
CREATE SCHEMA truth;
CREATE SCHEMA experiment;
CREATE SCHEMA evaluation;
CREATE FUNCTION reference.full_match(value TEXT, pattern TEXT) RETURNS BOOLEAN
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT value ~ ('\A(?:' || pattern || ')\Z') $$;
CREATE FUNCTION reference.text_sha256(value TEXT) RETURNS TEXT
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT encode(sha256(convert_to(value, 'UTF8')), 'hex') $$;
CREATE FUNCTION reference.finite_float(value DOUBLE PRECISION) RETURNS BOOLEAN
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT value NOT IN ('Infinity'::float8, '-Infinity'::float8, 'NaN'::float8) $$;
CREATE FUNCTION reference.month_end(value DATE) RETURNS DATE
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT (date_trunc('month', value::timestamp) + INTERVAL '1 month - 1 day')::date $$;
CREATE TABLE public.schema_versions (
    version INTEGER PRIMARY KEY,
    installed_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp,
    postgres_version VARCHAR NOT NULL,
    ddl_sha256 VARCHAR NOT NULL CHECK (reference.full_match(ddl_sha256, '[0-9a-f]{64}'))
);

CREATE TABLE reference.value_pools (
    pool_id UUID PRIMARY KEY,
    field_name VARCHAR NOT NULL CHECK (length(trim(field_name)) > 0),
    version VARCHAR NOT NULL,
    source_url VARCHAR,
    content_sha256 VARCHAR NOT NULL CHECK (reference.full_match(content_sha256, '[0-9a-f]{64}')),
    UNIQUE (field_name, version)
);
CREATE TABLE reference.pool_values (
    value_id UUID PRIMARY KEY,
    pool_id UUID NOT NULL REFERENCES reference.value_pools(pool_id),
    value VARCHAR NOT NULL CHECK (length(trim(value)) > 0),
    name_association VARCHAR,
    sampling_weight DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (reference.finite_float(sampling_weight) AND sampling_weight > 0)
);
CREATE TABLE reference.locations (
    city_state_zip_id UUID PRIMARY KEY,
    city VARCHAR NOT NULL CHECK (length(trim(city)) > 0),
    state_code VARCHAR NOT NULL CHECK (reference.full_match(state_code, '[A-Z]{2}')),
    zip_code VARCHAR NOT NULL CHECK (reference.full_match(zip_code, '[0-9]{5}')),
    source_url VARCHAR NOT NULL,
    source_version VARCHAR NOT NULL,
    UNIQUE (city, state_code, zip_code, source_version)
);
CREATE TABLE reference.area_codes (
    area_code_id UUID PRIMARY KEY,
    area_code VARCHAR NOT NULL CHECK (reference.full_match(area_code, '[2-9][0-9]{2}')),
    source_url VARCHAR NOT NULL,
    source_version VARCHAR NOT NULL,
    UNIQUE (area_code, source_version)
);
CREATE TABLE reference.location_area_codes (
    city_state_zip_id UUID NOT NULL REFERENCES reference.locations(city_state_zip_id),
    area_code_id UUID NOT NULL REFERENCES reference.area_codes(area_code_id),
    PRIMARY KEY (city_state_zip_id, area_code_id)
);
CREATE TABLE reference.format_rules (
    rule_id UUID PRIMARY KEY,
    field_name VARCHAR NOT NULL,
    jurisdiction VARCHAR,
    version VARCHAR NOT NULL,
    parameters JSONB NOT NULL CHECK (jsonb_typeof(parameters) = 'object'),
    source_url VARCHAR,
    verification_status VARCHAR NOT NULL CHECK (verification_status IN
        ('verified_external', 'synthetic_design', 'pending_verification')),
    CHECK (verification_status <> 'verified_external' OR source_url IS NOT NULL)
);
CREATE TABLE reference.issuers (
    issuer_id UUID PRIMARY KEY,
    issuer_kind VARCHAR NOT NULL CHECK (issuer_kind IN ('bank', 'medical_provider', 'health_insurer')),
    display_name VARCHAR NOT NULL CHECK (length(trim(display_name)) > 0),
    rule_id UUID NOT NULL REFERENCES reference.format_rules(rule_id),
    is_fictional BOOLEAN NOT NULL
);

CREATE TABLE truth.generation_batches (
    batch_id UUID PRIMARY KEY,
    reference_date DATE NOT NULL CHECK (isfinite(reference_date)),
    generation_seed BIGINT NOT NULL,
    generator_version VARCHAR NOT NULL,
    environment_versions JSONB NOT NULL CHECK (jsonb_typeof(environment_versions) = 'object'),
    settings JSONB NOT NULL CHECK (jsonb_typeof(settings) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp,
    frozen_at TIMESTAMPTZ,
    CHECK (frozen_at IS NULL OR frozen_at >= created_at)
);
CREATE TABLE truth.people (
    person_id UUID PRIMARY KEY,
    batch_id UUID NOT NULL REFERENCES truth.generation_batches(batch_id),
    dataset_split VARCHAR NOT NULL CHECK (dataset_split IN ('pilot', 'evaluation')),
    first_name VARCHAR NOT NULL CHECK (length(trim(first_name)) > 0),
    last_name VARCHAR NOT NULL CHECK (length(trim(last_name)) > 0),
    gender VARCHAR NOT NULL CHECK (length(trim(gender)) > 0),
    phone_country_code VARCHAR NOT NULL DEFAULT '1' CHECK (phone_country_code = '1'),
    full_phone_number VARCHAR NOT NULL CHECK (reference.full_match(full_phone_number, '[2-9][0-9]{2}[2-9][0-9]{6}')),
    street_number VARCHAR NOT NULL CHECK (reference.full_match(street_number, '[0-9]{1,5}')),
    street_name VARCHAR NOT NULL CHECK (length(trim(street_name)) > 0),
    street_suffix VARCHAR NOT NULL CHECK (length(trim(street_suffix)) > 0),
    unit_number VARCHAR CHECK (unit_number IS NULL OR length(trim(unit_number)) > 0),
    city_state_zip_id UUID NOT NULL REFERENCES reference.locations(city_state_zip_id),
    date_of_birth DATE NOT NULL CHECK (isfinite(date_of_birth)),
    social_security_number VARCHAR NOT NULL CHECK (
        reference.full_match(social_security_number, '[0-9]{9}') AND
        substr(social_security_number, 1, 3) NOT IN ('000', '666') AND
        substr(social_security_number, 1, 1) <> '9' AND
        substr(social_security_number, 4, 2) <> '00' AND substr(social_security_number, 6, 4) <> '0000'),
    dl_state VARCHAR NOT NULL CHECK (reference.full_match(dl_state, '[A-Z]{2}')),
    dl_number VARCHAR NOT NULL CHECK (length(trim(dl_number)) > 0),
    passport_country VARCHAR NOT NULL DEFAULT 'US' CHECK (passport_country = 'US'),
    passport_number VARCHAR NOT NULL CHECK (reference.full_match(passport_number, '([0-9]{9}|[A-Z][0-9]{8})')),
    passport_issue_date DATE NOT NULL CHECK (isfinite(passport_issue_date)),
    passport_exp_date DATE NOT NULL CHECK (isfinite(passport_exp_date)),
    bank_id UUID NOT NULL REFERENCES reference.issuers(issuer_id),
    bank_account_number VARCHAR NOT NULL CHECK (reference.full_match(bank_account_number, '[0-9]{8,17}')),
    credit_card_number VARCHAR NOT NULL CHECK (reference.full_match(credit_card_number, '[0-9]{12,19}')),
    credit_card_type VARCHAR NOT NULL CHECK (credit_card_type IN ('visa', 'mastercard', 'amex', 'discover')),
    credit_card_exp_month SMALLINT NOT NULL CHECK (credit_card_exp_month BETWEEN 1 AND 12),
    credit_card_exp_year SMALLINT NOT NULL CHECK (credit_card_exp_year BETWEEN 1900 AND 9999),
    credit_card_cvv VARCHAR NOT NULL,
    medical_provider_id UUID NOT NULL REFERENCES reference.issuers(issuer_id),
    medical_record_number VARCHAR NOT NULL CHECK (length(trim(medical_record_number)) > 0),
    health_insurance_company_id UUID NOT NULL REFERENCES reference.issuers(issuer_id),
    health_insurance_member_id VARCHAR NOT NULL CHECK (length(trim(health_insurance_member_id)) > 0),
    username VARCHAR NOT NULL CHECK (reference.full_match(username, '[A-Za-z0-9_.]{6,24}')),
    ip_address VARCHAR NOT NULL CHECK (reference.full_match(ip_address,
        '(0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])(\.(0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])){3}')),
    CHECK (passport_issue_date >= date_of_birth AND passport_exp_date > passport_issue_date),
    CHECK ((credit_card_type = 'amex' AND reference.full_match(credit_card_cvv, '[0-9]{4}')) OR
        (credit_card_type <> 'amex' AND reference.full_match(credit_card_cvv, '[0-9]{3}'))),
    UNIQUE (batch_id, medical_provider_id, medical_record_number),
    UNIQUE (batch_id, health_insurance_company_id, health_insurance_member_id)
);
CREATE TABLE truth.value_provenance (
    person_id UUID NOT NULL REFERENCES truth.people(person_id),
    field_name VARCHAR NOT NULL,
    rule_id UUID REFERENCES reference.format_rules(rule_id),
    pool_value_id UUID REFERENCES reference.pool_values(value_id),
    validation_class VARCHAR NOT NULL CHECK (validation_class IN
        ('reserved_test', 'format_valid_synthetic', 'synthetic_unverified')),
    CHECK (rule_id IS NOT NULL OR pool_value_id IS NOT NULL),
    PRIMARY KEY (person_id, field_name)
);
CREATE VIEW truth.people_export AS
SELECT p.*, substr(p.full_phone_number, 1, 3) AS area_code,
    date_part('month', p.date_of_birth)::SMALLINT AS dob_month,
    date_part('day', p.date_of_birth)::SMALLINT AS dob_day,
    date_part('year', p.date_of_birth)::SMALLINT AS dob_year,
    p.first_name || ' ' || p.last_name AS full_name,
    l.city, l.state_code AS state, l.zip_code,
    p.street_number || ' ' || p.street_name || ' ' || p.street_suffix ||
        CASE WHEN p.unit_number IS NULL THEN '' ELSE ' Unit ' || p.unit_number END ||
        ', ' || l.city || ', ' || l.state_code || ' ' || l.zip_code AS full_address,
    i.display_name AS health_insurance_company, b.display_name AS bank_name,
    p.credit_card_exp_year::VARCHAR || '-' || lpad(p.credit_card_exp_month::VARCHAR, 2, '0') AS credit_card_exp_date
FROM truth.people p JOIN reference.locations l USING (city_state_zip_id)
JOIN reference.issuers i ON i.issuer_id = p.health_insurance_company_id
JOIN reference.issuers b ON b.issuer_id = p.bank_id;

CREATE TABLE experiment.templates (
    template_id UUID PRIMARY KEY,
    document_type VARCHAR NOT NULL,
    version VARCHAR NOT NULL,
    template_text VARCHAR NOT NULL,
    field_manifest JSONB NOT NULL CHECK (jsonb_typeof(field_manifest) = 'object'),
    content_sha256 VARCHAR NOT NULL CHECK (content_sha256 = reference.text_sha256(template_text)),
    UNIQUE (document_type, version)
);
CREATE TABLE experiment.conditions (
    condition_id UUID PRIMARY KEY,
    name VARCHAR NOT NULL,
    version VARCHAR NOT NULL,
    stage SMALLINT NOT NULL CHECK (stage BETWEEN 0 AND 5),
    operations JSONB NOT NULL CHECK (jsonb_typeof(operations) = 'array'),
    changes_identifier_content BOOLEAN NOT NULL,
    CHECK (stage <> 0 OR (jsonb_array_length(operations) = 0 AND NOT changes_identifier_content)),
    UNIQUE (name, version)
);
CREATE TABLE experiment.documents (
    document_id UUID PRIMARY KEY,
    person_id UUID NOT NULL REFERENCES truth.people(person_id),
    template_id UUID NOT NULL REFERENCES experiment.templates(template_id),
    condition_id UUID NOT NULL REFERENCES experiment.conditions(condition_id),
    baseline_document_id UUID REFERENCES experiment.documents(document_id),
    variation_seed BIGINT NOT NULL,
    document_date DATE NOT NULL CHECK (isfinite(document_date)),
    document_text VARCHAR NOT NULL,
    applied_operations JSONB NOT NULL CHECK (jsonb_typeof(applied_operations) = 'array'),
    text_sha256 VARCHAR NOT NULL CHECK (text_sha256 = reference.text_sha256(document_text)),
    artifact_path VARCHAR,
    artifact_sha256 VARCHAR CHECK (artifact_sha256 IS NULL OR reference.full_match(artifact_sha256, '[0-9a-f]{64}')),
    media_type VARCHAR NOT NULL DEFAULT 'text/plain',
    CHECK (baseline_document_id IS NULL OR baseline_document_id <> document_id),
    CHECK ((artifact_path IS NULL) = (artifact_sha256 IS NULL)),
    UNIQUE (document_id, person_id)
);
CREATE TABLE experiment.annotations (
    annotation_id UUID PRIMARY KEY,
    document_id UUID NOT NULL,
    person_id UUID NOT NULL,
    source_field VARCHAR NOT NULL,
    entity_type VARCHAR NOT NULL,
    canonical_value VARCHAR NOT NULL,
    displayed_value VARCHAR NOT NULL,
    start_char INTEGER NOT NULL CHECK (start_char >= 0),
    end_char INTEGER NOT NULL,
    occurrence_group_id UUID NOT NULL,
    fragment_index INTEGER NOT NULL CHECK (fragment_index >= 0),
    is_detection_target BOOLEAN NOT NULL,
    is_corrupted BOOLEAN NOT NULL,
    review_status VARCHAR NOT NULL CHECK (review_status IN ('generated', 'verified', 'needs_review')),
    CHECK (end_char > start_char AND length(displayed_value) = end_char - start_char),
    FOREIGN KEY (document_id, person_id) REFERENCES experiment.documents(document_id, person_id),
    UNIQUE (document_id, occurrence_group_id, fragment_index),
    UNIQUE (annotation_id, document_id)
);

CREATE TABLE evaluation.policies (
    policy_id UUID PRIMARY KEY,
    version VARCHAR NOT NULL UNIQUE,
    target_definitions JSONB NOT NULL CHECK (jsonb_typeof(target_definitions) = 'object'),
    entity_mapping JSONB NOT NULL CHECK (jsonb_typeof(entity_mapping) = 'object'),
    matching_rules JSONB NOT NULL CHECK (jsonb_typeof(matching_rules) = 'object'),
    residual_rules JSONB NOT NULL CHECK (jsonb_typeof(residual_rules) = 'object')
);
CREATE TABLE evaluation.runs (
    run_id UUID PRIMARY KEY,
    policy_id UUID NOT NULL REFERENCES evaluation.policies(policy_id),
    tool_name VARCHAR NOT NULL,
    tool_version VARCHAR,
    model_version VARCHAR,
    executed_at TIMESTAMPTZ NOT NULL,
    configuration JSONB NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    operation VARCHAR NOT NULL CHECK (operation IN ('detect', 'deidentify'))
);
CREATE TABLE evaluation.document_results (
    run_id UUID NOT NULL REFERENCES evaluation.runs(run_id),
    document_id UUID NOT NULL REFERENCES experiment.documents(document_id),
    status VARCHAR NOT NULL CHECK (status IN ('succeeded', 'failed', 'skipped')),
    scoring_status VARCHAR NOT NULL DEFAULT 'pending' CHECK (scoring_status IN ('pending', 'complete', 'not_applicable')),
    error_message VARCHAR,
    submitted_text VARCHAR NOT NULL,
    submitted_text_sha256 VARCHAR NOT NULL CHECK (submitted_text_sha256 = reference.text_sha256(submitted_text)),
    input_mode VARCHAR NOT NULL DEFAULT 'canonical_text' CHECK (input_mode IN ('canonical_text', 'extracted_text')),
    input_alignment JSONB,
    raw_response JSONB,
    deidentified_text VARCHAR,
    duration_ms DOUBLE PRECISION CHECK (duration_ms IS NULL OR (reference.finite_float(duration_ms) AND duration_ms >= 0)),
    CHECK (status <> 'failed' OR error_message IS NOT NULL),
    CHECK (scoring_status <> 'complete' OR status = 'succeeded'),
    CHECK (input_mode <> 'extracted_text' OR input_alignment IS NOT NULL),
    PRIMARY KEY (run_id, document_id)
);
CREATE TABLE evaluation.findings (
    finding_id UUID PRIMARY KEY,
    run_id UUID NOT NULL,
    document_id UUID NOT NULL,
    raw_entity_type VARCHAR NOT NULL,
    normalized_entity_type VARCHAR,
    start_char INTEGER NOT NULL CHECK (start_char >= 0),
    end_char INTEGER NOT NULL,
    matched_text VARCHAR NOT NULL,
    confidence DOUBLE PRECISION CHECK (confidence IS NULL OR (reference.finite_float(confidence) AND confidence BETWEEN 0 AND 1)),
    CHECK (end_char > start_char AND length(matched_text) = end_char - start_char),
    FOREIGN KEY (run_id, document_id) REFERENCES evaluation.document_results(run_id, document_id),
    UNIQUE (finding_id, run_id, document_id)
);
CREATE TABLE evaluation.matches (
    match_id UUID PRIMARY KEY,
    run_id UUID NOT NULL,
    document_id UUID NOT NULL,
    annotation_id UUID,
    finding_id UUID,
    outcome VARCHAR NOT NULL CHECK (outcome IN ('exact', 'partial', 'false_positive', 'missed', 'excluded')),
    residual_assessment JSONB,
    FOREIGN KEY (run_id, document_id) REFERENCES evaluation.document_results(run_id, document_id),
    FOREIGN KEY (annotation_id, document_id) REFERENCES experiment.annotations(annotation_id, document_id),
    FOREIGN KEY (finding_id, run_id, document_id) REFERENCES evaluation.findings(finding_id, run_id, document_id),
    UNIQUE (run_id, annotation_id),
    UNIQUE (run_id, finding_id),
    CHECK ((outcome IN ('exact', 'partial') AND annotation_id IS NOT NULL AND finding_id IS NOT NULL) OR
        (outcome = 'false_positive' AND annotation_id IS NULL AND finding_id IS NOT NULL) OR
        (outcome = 'missed' AND annotation_id IS NOT NULL AND finding_id IS NULL) OR
        (outcome = 'excluded' AND ((annotation_id IS NULL) <> (finding_id IS NULL))))
);

-- Cross-row checks are diagnostic views, not automatic insert-time constraints.
CREATE VIEW experiment.integrity_issues AS
SELECT 'document_pair' AS issue, d.document_id::VARCHAR AS record_id
FROM experiment.documents d JOIN experiment.conditions c USING (condition_id)
LEFT JOIN experiment.documents b ON b.document_id = d.baseline_document_id
WHERE (c.stage = 0 AND (d.baseline_document_id IS NOT NULL OR jsonb_array_length(d.applied_operations) <> 0))
   OR (c.stage > 0 AND (d.baseline_document_id IS NULL OR b.baseline_document_id IS NOT NULL
       OR b.person_id <> d.person_id OR b.template_id <> d.template_id OR b.document_date <> d.document_date))
UNION ALL
SELECT 'annotation_text', a.annotation_id::VARCHAR
FROM experiment.annotations a JOIN experiment.documents d USING (document_id)
WHERE a.end_char > length(d.document_text)
   OR substr(d.document_text, a.start_char + 1, a.end_char - a.start_char) <> a.displayed_value;

CREATE VIEW evaluation.integrity_issues AS
SELECT 'submitted_text' AS issue, r.run_id::VARCHAR || '/' || r.document_id::VARCHAR AS record_id
FROM evaluation.document_results r JOIN experiment.documents d USING (document_id)
WHERE r.input_mode = 'canonical_text' AND r.submitted_text <> d.document_text
UNION ALL
SELECT 'finding_text', f.finding_id::VARCHAR
FROM evaluation.findings f JOIN evaluation.document_results r USING (run_id, document_id)
WHERE r.status <> 'succeeded' OR f.end_char > length(r.submitted_text)
   OR substr(r.submitted_text, f.start_char + 1, f.end_char - f.start_char) <> f.matched_text
UNION ALL
SELECT 'unscored_annotation', r.run_id::VARCHAR || '/' || a.annotation_id::VARCHAR
FROM evaluation.document_results r JOIN experiment.annotations a USING (document_id)
LEFT JOIN evaluation.matches m ON m.run_id = r.run_id AND m.annotation_id = a.annotation_id
WHERE r.scoring_status = 'complete' AND a.is_detection_target AND m.match_id IS NULL
UNION ALL
SELECT 'unscored_finding', f.finding_id::VARCHAR
FROM evaluation.findings f JOIN evaluation.document_results r USING (run_id, document_id)
LEFT JOIN evaluation.matches m ON m.run_id = f.run_id AND m.finding_id = f.finding_id
WHERE r.scoring_status = 'complete' AND m.match_id IS NULL;

CREATE VIEW truth.integrity_issues AS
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
WHERE coalesce((b.settings ->> 'match_phone_region')::BOOLEAN, true)
AND NOT EXISTS (SELECT 1 FROM reference.location_area_codes l
    JOIN reference.area_codes a USING (area_code_id)
    WHERE l.city_state_zip_id = p.city_state_zip_id AND a.area_code = substr(p.full_phone_number, 1, 3))
UNION ALL
SELECT 'provenance_field', v.person_id::VARCHAR || '/' || v.field_name
FROM truth.value_provenance v
WHERE v.field_name NOT IN (SELECT column_name FROM information_schema.columns
    WHERE table_schema = 'truth' AND table_name = 'people');
