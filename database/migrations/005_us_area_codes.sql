-- Replacement for the withdrawn list. Region labels come from the uploaded PDF.
CREATE TABLE reference.area_codes (
    area_code_id UUID PRIMARY KEY,
    area_code VARCHAR(3) NOT NULL UNIQUE CHECK (area_code ~ '^[2-9][0-9]{2}$'),
    state_code VARCHAR(2) NOT NULL CHECK (state_code ~ '^[A-Z]{2}$'),
    region_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_version TEXT NOT NULL
);
CREATE TRIGGER reject_mutation BEFORE UPDATE OR DELETE ON reference.area_codes
FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER reject_truncate BEFORE TRUNCATE ON reference.area_codes
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();
GRANT SELECT ON reference.area_codes
TO capstone_generator, capstone_document_writer, capstone_reader;
COMMENT ON TABLE reference.area_codes IS
'U.S. states, DC, and territories from user area_codes.pdf; state-level lookup, not ZIP-level coverage. Phone geography validation remains pending precise mapping.';
