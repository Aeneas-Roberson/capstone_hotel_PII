CREATE TABLE reference.street_names (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (name=trim(name) AND length(name)>0)
);
CREATE TABLE reference.street_suffixes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    suffix TEXT NOT NULL UNIQUE CHECK (suffix=trim(suffix) AND length(suffix)>0)
);
CREATE TABLE reference.last_names (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (name=trim(name) AND length(name)>0)
);
CREATE TABLE reference.state_area_codes (
    state_code VARCHAR NOT NULL CHECK (reference.full_match(state_code, '[A-Z]{2}')),
    area_code_id UUID NOT NULL REFERENCES reference.area_codes(area_code_id),
    review_status TEXT NOT NULL CHECK (review_status IN ('supplied', 'needs_review', 'verified')),
    review_note TEXT,
    PRIMARY KEY (state_code, area_code_id)
);
ALTER TABLE truth.people ADD CONSTRAINT street_number_range CHECK (street_number::INTEGER BETWEEN 1 AND 10999);

DO $$ DECLARE target TEXT;
BEGIN
    FOREACH target IN ARRAY ARRAY['reference.street_names','reference.street_suffixes','reference.last_names'] LOOP
        EXECUTE format('CREATE TRIGGER reject_mutation BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation()', target);
        EXECUTE format('CREATE TRIGGER reject_truncate BEFORE TRUNCATE ON %s FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation()', target);
    END LOOP;
END $$;
GRANT SELECT ON reference.street_names, reference.street_suffixes, reference.last_names, reference.state_area_codes
TO capstone_generator, capstone_document_writer, capstone_reader;

-- State associations are saved as state-level evidence, never expanded into assumed ZIP mappings.
-- Exact location/area-code validation remains in place until a sampling policy is chosen.
