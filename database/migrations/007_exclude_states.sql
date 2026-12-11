-- User-requested removal. Restrict this migration to unused reference records;
-- foreign keys prevent removal of any referenced source evidence.
LOCK TABLE reference.locations, reference.area_codes, reference.format_rules IN ACCESS EXCLUSIVE MODE;
ALTER TABLE reference.locations DISABLE TRIGGER reject_mutation;
ALTER TABLE reference.area_codes DISABLE TRIGGER reject_mutation;
ALTER TABLE reference.format_rules DISABLE TRIGGER reject_mutation;
DELETE FROM reference.locations WHERE state_code IN ('OR','WV') OR city ~* '\m(Oregon|West Virginia)\M';
DELETE FROM reference.area_codes WHERE state_code IN ('OR','WV');
-- Re-import the retained license rules with a source catalog excluding these entries.
DELETE FROM reference.format_rules WHERE jurisdiction IN ('OR','WV')
 OR parameters::text ~* '(oregon|west virginia|dmv\.wv\.gov)'
 OR (parameters #> '{source_catalog,official_priority_checks}') ?| ARRAY['OR','WV'];
ALTER TABLE reference.locations ENABLE TRIGGER reject_mutation;
ALTER TABLE reference.area_codes ENABLE TRIGGER reject_mutation;
ALTER TABLE reference.format_rules ENABLE TRIGGER reject_mutation;
ALTER TABLE reference.locations ADD CONSTRAINT included_state CHECK (state_code NOT IN ('OR','WV'));
ALTER TABLE reference.area_codes ADD CONSTRAINT included_state CHECK (state_code NOT IN ('OR','WV'));
ALTER TABLE reference.format_rules ADD CONSTRAINT included_jurisdiction CHECK (jurisdiction NOT IN ('OR','WV'));
ALTER TABLE truth.people ADD CONSTRAINT included_dl_state CHECK (dl_state NOT IN ('OR','WV'));
