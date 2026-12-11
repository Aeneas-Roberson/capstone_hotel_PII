-- Read-only selection of the accepted main corpus; excludes the original pilot.
SELECT *
FROM truth.people_export
WHERE batch_id = '8194e549-6215-539c-a96e-2a8cd89831c8'::uuid
ORDER BY person_id;
