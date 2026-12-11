CREATE TABLE reference.boy_names (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0 AND name = trim(name))
);
CREATE TABLE reference.girl_names (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0 AND name = trim(name))
);
CREATE TRIGGER reject_mutation BEFORE UPDATE OR DELETE ON reference.boy_names
FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER reject_truncate BEFORE TRUNCATE ON reference.boy_names
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER reject_mutation BEFORE UPDATE OR DELETE ON reference.girl_names
FOR EACH ROW EXECUTE FUNCTION truth.reject_mutation();
CREATE TRIGGER reject_truncate BEFORE TRUNCATE ON reference.girl_names
FOR EACH STATEMENT EXECUTE FUNCTION truth.reject_mutation();
GRANT SELECT ON reference.boy_names, reference.girl_names
TO capstone_generator, capstone_document_writer, capstone_reader;
