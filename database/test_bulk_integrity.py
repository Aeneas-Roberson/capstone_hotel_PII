"""Checks for migration 009's bulk-load integrity path."""

from pathlib import Path
from uuid import uuid4
import unittest

from psycopg import sql

from create_database import connect, create_database


ROOT = Path(__file__).resolve().parent


class BulkIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = "capstone_bulk_test_" + uuid4().hex
        create_database(cls.name)
        with connect(cls.name) as db:
            db.execute("SET ROLE capstone_owner")
            db.execute((ROOT / "migrations" / "009_bulk_integrity.sql").read_text())
            db.execute((ROOT / "migrations" / "010_freeze_batch_checks.sql").read_text())

    @classmethod
    def tearDownClass(cls):
        with connect(autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(cls.name)))

    def setUp(self):
        self.db = connect(self.name, autocommit=True)
        self.db.execute("SET ROLE capstone_owner")
        self.addCleanup(self.db.close)

    def test_catalog_helper_matches_people_columns(self):
        self.assertTrue(self.db.execute("SELECT truth.people_field_exists('first_name')").fetchone()[0])
        self.assertTrue(self.db.execute("SELECT truth.people_field_exists('batch_id')").fetchone()[0])
        self.assertFalse(self.db.execute("SELECT truth.people_field_exists('not_a_people_field')").fetchone()[0])

    def test_catalog_helper_has_role_scoped_execution(self):
        self.assertFalse(self.db.execute(
            "SELECT has_function_privilege('public', 'truth.people_field_exists(varchar)', 'EXECUTE')"
        ).fetchone()[0])
        self.assertTrue(self.db.execute(
            "SELECT has_function_privilege('capstone_generator', 'truth.people_field_exists(varchar)', 'EXECUTE')"
        ).fetchone()[0])

    def test_bulk_support_indexes_exist(self):
        rows = self.db.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname IN ('truth', 'reference')"
        ).fetchall()
        names = {row[0] for row in rows}
        self.assertTrue({'people_batch_id_idx', 'people_city_state_zip_id_idx',
                         'value_provenance_field_person_idx', 'format_rules_field_rule_idx'} <= names)

    def test_truth_audit_uses_catalog_helper(self):
        self.assertEqual(
            self.db.execute("SELECT * FROM truth.integrity_issues WHERE issue='provenance_field'").fetchall(), []
        )
        definition = self.db.execute(
            "SELECT pg_get_viewdef('truth.integrity_issues'::regclass, true)"
        ).fetchone()[0]
        self.assertIn("pg_attribute", definition)


if __name__ == "__main__":
    unittest.main()
