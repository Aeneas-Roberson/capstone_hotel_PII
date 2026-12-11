REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA reference, truth, experiment, evaluation FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA reference, truth, experiment, evaluation FROM PUBLIC;

GRANT USAGE ON SCHEMA reference, truth, experiment, evaluation TO capstone_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA reference, truth, experiment, evaluation TO capstone_reader;

GRANT USAGE ON SCHEMA reference, truth TO capstone_generator;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA reference, truth TO capstone_generator;
GRANT UPDATE (frozen_at) ON truth.generation_batches TO capstone_generator;

GRANT USAGE ON SCHEMA reference, truth, experiment, evaluation TO capstone_document_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA reference, truth, experiment TO capstone_document_writer;
GRANT INSERT ON experiment.templates, experiment.conditions, experiment.documents, experiment.annotations TO capstone_document_writer;
GRANT UPDATE (review_status) ON experiment.annotations TO capstone_document_writer;
GRANT SELECT ON evaluation.document_results TO capstone_document_writer;
-- PostgreSQL row locks require update privilege. Triggers reject actual evidence changes.
GRANT UPDATE (document_id) ON experiment.documents TO capstone_document_writer;

GRANT USAGE ON SCHEMA reference, truth, experiment, evaluation TO capstone_evaluator;
GRANT SELECT ON ALL TABLES IN SCHEMA experiment, evaluation TO capstone_evaluator;
GRANT INSERT ON ALL TABLES IN SCHEMA evaluation TO capstone_evaluator;
GRANT UPDATE (scoring_status) ON evaluation.document_results TO capstone_evaluator;
GRANT UPDATE (document_id) ON experiment.documents TO capstone_evaluator;
-- No canonical truth table read or write privileges for the evaluator.

GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA reference, truth, experiment, evaluation
    TO capstone_generator, capstone_document_writer, capstone_evaluator, capstone_reader;
