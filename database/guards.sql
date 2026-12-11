-- Database-side protection of reference data, canonical truth, and immutable evidence.
CREATE FUNCTION truth.reject_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only; create a new version or batch', TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME
        USING ERRCODE = 'check_violation';
END $$;

CREATE FUNCTION truth.guard_batch() RETURNS trigger LANGUAGE plpgsql AS $$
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
    IF EXISTS (SELECT 1 FROM truth.integrity_issues i JOIN truth.people p
               ON split_part(i.record_id, '/', 1) = p.person_id::text WHERE p.batch_id = OLD.batch_id) THEN
        RAISE EXCEPTION 'Batch has unresolved truth integrity issues' USING ERRCODE = 'check_violation';
    END IF;
    -- Each scored identifier must have a reproducible rule or source pool.
    IF EXISTS (
        SELECT 1 FROM truth.people p CROSS JOIN unnest(ARRAY[
            'first_name','last_name','full_phone_number','date_of_birth','social_security_number',
            'dl_number','passport_number','bank_account_number','credit_card_number',
            'medical_record_number','health_insurance_member_id','username','ip_address']) AS f(field_name)
        LEFT JOIN truth.value_provenance v ON v.person_id=p.person_id AND v.field_name=f.field_name
        WHERE p.batch_id=OLD.batch_id AND v.person_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Identifier provenance is incomplete' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM truth.value_provenance v JOIN truth.people p USING (person_id)
        LEFT JOIN reference.format_rules r USING (rule_id)
        WHERE p.batch_id=OLD.batch_id AND
        (v.validation_class='synthetic_unverified' OR r.verification_status='pending_verification')) THEN
        RAISE EXCEPTION 'Unverified identifier rules cannot enter a frozen batch' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER protect_batch BEFORE UPDATE OR DELETE ON truth.generation_batches
FOR EACH ROW EXECUTE FUNCTION truth.guard_batch();
CREATE TRIGGER protect_batch_truncate BEFORE TRUNCATE ON truth.generation_batches
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();

CREATE FUNCTION truth.guard_person_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b truth.generation_batches%ROWTYPE;
BEGIN
    -- This lock serializes inserts with the freeze operation.
    SELECT * INTO b FROM truth.generation_batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    IF NOT FOUND OR b.frozen_at IS NOT NULL THEN
        RAISE EXCEPTION 'A person must belong to an existing, unfrozen batch' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.date_of_birth > b.reference_date - INTERVAL '18 years'
       OR NEW.date_of_birth <= b.reference_date - INTERVAL '81 years'
       OR NEW.passport_issue_date > b.reference_date OR NEW.passport_exp_date <= b.reference_date
       OR reference.month_end(make_date(NEW.credit_card_exp_year, NEW.credit_card_exp_month, 1)) < b.reference_date THEN
        RAISE EXCEPTION 'Profile does not meet baseline age or date rules' USING ERRCODE = 'check_violation';
    END IF;
    IF (SELECT issuer_kind FROM reference.issuers WHERE issuer_id=NEW.bank_id) IS DISTINCT FROM 'bank'
       OR (SELECT issuer_kind FROM reference.issuers WHERE issuer_id=NEW.medical_provider_id) IS DISTINCT FROM 'medical_provider'
       OR (SELECT issuer_kind FROM reference.issuers WHERE issuer_id=NEW.health_insurance_company_id) IS DISTINCT FROM 'health_insurer' THEN
        RAISE EXCEPTION 'Issuer type does not match profile field' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_person BEFORE INSERT ON truth.people
FOR EACH ROW EXECUTE FUNCTION truth.guard_person_insert();

CREATE FUNCTION truth.guard_provenance_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE frozen TIMESTAMPTZ;
BEGIN
    SELECT b.frozen_at INTO frozen FROM truth.generation_batches b JOIN truth.people p USING (batch_id)
        WHERE p.person_id=NEW.person_id FOR UPDATE OF b;
    IF NOT FOUND OR frozen IS NOT NULL THEN
        RAISE EXCEPTION 'Provenance requires an existing, unfrozen person batch' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
        WHERE table_schema='truth' AND table_name='people' AND column_name=NEW.field_name) THEN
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
CREATE TRIGGER validate_provenance BEFORE INSERT ON truth.value_provenance
FOR EACH ROW EXECUTE FUNCTION truth.guard_provenance_insert();

CREATE FUNCTION experiment.guard_document() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE stage SMALLINT; b experiment.documents%ROWTYPE;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM truth.people p JOIN truth.generation_batches g USING (batch_id)
        WHERE p.person_id=NEW.person_id AND g.frozen_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Documents require a frozen truth batch' USING ERRCODE = 'check_violation';
    END IF;
    SELECT c.stage INTO stage FROM experiment.conditions c WHERE condition_id=NEW.condition_id;
    IF stage=0 AND (NEW.baseline_document_id IS NOT NULL OR jsonb_array_length(NEW.applied_operations)<>0) THEN
        RAISE EXCEPTION 'Baseline documents cannot contain experimental edits' USING ERRCODE = 'check_violation';
    ELSIF stage>0 THEN
        SELECT * INTO b FROM experiment.documents WHERE document_id=NEW.baseline_document_id;
        IF NOT FOUND OR b.baseline_document_id IS NOT NULL OR b.person_id<>NEW.person_id
           OR b.template_id<>NEW.template_id OR b.document_date<>NEW.document_date THEN
            RAISE EXCEPTION 'Variant must reference a matching clean baseline' USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_document BEFORE INSERT ON experiment.documents
FOR EACH ROW EXECUTE FUNCTION experiment.guard_document();

CREATE FUNCTION experiment.guard_annotation() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE content TEXT; expected TEXT;
BEGIN
    IF TG_OP='UPDATE' THEN
        IF (to_jsonb(NEW)-'review_status') <> (to_jsonb(OLD)-'review_status') THEN
            RAISE EXCEPTION 'Annotation evidence is immutable; only review status can change' USING ERRCODE='check_violation';
        END IF;
    END IF;
    SELECT document_text INTO content FROM experiment.documents WHERE document_id=NEW.document_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM evaluation.document_results WHERE document_id=NEW.document_id) THEN
        RAISE EXCEPTION 'Cannot alter the answer key after evaluation begins' USING ERRCODE='check_violation';
    END IF;
    IF NEW.end_char>length(content) OR substr(content, NEW.start_char+1, NEW.end_char-NEW.start_char)<>NEW.displayed_value THEN
        RAISE EXCEPTION 'Annotation does not match final document text' USING ERRCODE='check_violation';
    END IF;
    SELECT to_jsonb(p)->>NEW.source_field INTO expected FROM truth.people_export p WHERE person_id=NEW.person_id;
    IF expected IS NULL OR expected<>NEW.canonical_value THEN
        RAISE EXCEPTION 'Annotation canonical value does not match truth' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_annotation BEFORE INSERT OR UPDATE ON experiment.annotations
FOR EACH ROW EXECUTE FUNCTION experiment.guard_annotation();
CREATE TRIGGER protect_annotation_delete BEFORE DELETE ON experiment.annotations
FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER protect_annotation_truncate BEFORE TRUNCATE ON experiment.annotations
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();

CREATE FUNCTION evaluation.guard_result() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE content TEXT;
BEGIN
    SELECT document_text INTO content FROM experiment.documents WHERE document_id=NEW.document_id FOR UPDATE;
    IF NEW.input_mode='canonical_text' AND NEW.submitted_text<>content THEN
        RAISE EXCEPTION 'Submitted input must match the generated document' USING ERRCODE='check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM experiment.annotations WHERE document_id=NEW.document_id AND review_status<>'verified') THEN
        RAISE EXCEPTION 'Answer key must be verified before evaluation' USING ERRCODE='check_violation';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF OLD.scoring_status<>'pending' OR (to_jsonb(NEW)-'scoring_status')<>(to_jsonb(OLD)-'scoring_status') THEN
            RAISE EXCEPTION 'Result evidence is immutable; only pending scoring status may advance' USING ERRCODE='check_violation';
        END IF;
    ELSIF NEW.scoring_status<>'pending' THEN
        RAISE EXCEPTION 'Results must start with pending scoring' USING ERRCODE='check_violation';
    END IF;
    IF NEW.scoring_status='complete' THEN
        IF NEW.input_mode<>'canonical_text' THEN
            RAISE EXCEPTION 'Extracted-file scoring requires a future verified alignment implementation' USING ERRCODE='check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM experiment.annotations a WHERE a.document_id=NEW.document_id AND a.is_detection_target
            AND NOT EXISTS (SELECT 1 FROM evaluation.matches m WHERE m.annotation_id=a.annotation_id AND m.run_id=NEW.run_id))
        OR EXISTS (SELECT 1 FROM evaluation.findings f WHERE f.run_id=NEW.run_id AND f.document_id=NEW.document_id
            AND NOT EXISTS (SELECT 1 FROM evaluation.matches m WHERE m.finding_id=f.finding_id AND m.run_id=NEW.run_id)) THEN
            RAISE EXCEPTION 'Cannot complete scoring with unaccounted targets or findings' USING ERRCODE='check_violation';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_result BEFORE INSERT OR UPDATE ON evaluation.document_results
FOR EACH ROW EXECUTE FUNCTION evaluation.guard_result();
CREATE TRIGGER protect_result_delete BEFORE DELETE ON evaluation.document_results
FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER protect_result_truncate BEFORE TRUNCATE ON evaluation.document_results
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();

CREATE FUNCTION evaluation.guard_finding() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE result evaluation.document_results%ROWTYPE;
BEGIN
    SELECT * INTO result FROM evaluation.document_results WHERE run_id=NEW.run_id AND document_id=NEW.document_id FOR UPDATE;
    IF NOT FOUND OR result.status<>'succeeded' OR result.scoring_status<>'pending' THEN
        RAISE EXCEPTION 'Findings require successful results with pending scoring' USING ERRCODE='check_violation';
    END IF;
    IF NEW.end_char>length(result.submitted_text)
       OR substr(result.submitted_text, NEW.start_char+1, NEW.end_char-NEW.start_char)<>NEW.matched_text THEN
        RAISE EXCEPTION 'Finding does not match submitted text' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_finding BEFORE INSERT ON evaluation.findings
FOR EACH ROW EXECUTE FUNCTION evaluation.guard_finding();

CREATE FUNCTION evaluation.guard_match() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE result evaluation.document_results%ROWTYPE;
BEGIN
    SELECT * INTO result FROM evaluation.document_results WHERE run_id=NEW.run_id AND document_id=NEW.document_id FOR UPDATE;
    IF NOT FOUND OR result.status<>'succeeded' OR result.scoring_status<>'pending' THEN
        RAISE EXCEPTION 'Matches require successful results with pending scoring' USING ERRCODE='check_violation';
    END IF;
    IF result.input_mode<>'canonical_text' THEN
        RAISE EXCEPTION 'Scoring extracted text is not implemented in schema version 1' USING ERRCODE='check_violation';
    END IF;
    IF NEW.annotation_id IS NOT NULL AND EXISTS (SELECT 1 FROM experiment.annotations a
        WHERE a.annotation_id=NEW.annotation_id AND NOT a.is_detection_target) AND NEW.outcome<>'excluded' THEN
        RAISE EXCEPTION 'Context-only annotations must be excluded' USING ERRCODE='check_violation';
    END IF;
    IF NEW.outcome IN ('exact','partial') AND NOT EXISTS (
        SELECT 1 FROM experiment.annotations a JOIN evaluation.findings f ON f.finding_id=NEW.finding_id
        WHERE a.annotation_id=NEW.annotation_id AND a.document_id=NEW.document_id AND f.document_id=NEW.document_id
        AND f.run_id=NEW.run_id AND a.entity_type=f.normalized_entity_type
        AND ((NEW.outcome='exact' AND a.start_char=f.start_char AND a.end_char=f.end_char)
          OR (NEW.outcome='partial' AND a.start_char<f.end_char AND f.start_char<a.end_char
              AND (a.start_char<>f.start_char OR a.end_char<>f.end_char)))) THEN
        RAISE EXCEPTION 'Match label or span is inconsistent with its outcome' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_match BEFORE INSERT ON evaluation.matches
FOR EACH ROW EXECUTE FUNCTION evaluation.guard_match();

DO $$ DECLARE target TEXT;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'reference.value_pools','reference.pool_values','reference.locations','reference.area_codes',
        'reference.location_area_codes','reference.format_rules','reference.issuers',
        'truth.people','truth.value_provenance','experiment.templates','experiment.conditions',
        'experiment.documents','evaluation.policies','evaluation.runs','evaluation.findings','evaluation.matches'
    ] LOOP
        EXECUTE format('CREATE TRIGGER reject_mutation BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation()', target);
        EXECUTE format('CREATE TRIGGER reject_truncate BEFORE TRUNCATE ON %s FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation()', target);
    END LOOP;
END $$;
