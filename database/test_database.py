"""Integration checks use temporary databases only; no fixtures enter the study file."""

from copy import deepcopy
import hashlib
import json
import unittest
from uuid import UUID, uuid4

import psycopg
from psycopg import sql

from create_database import create_database, inspect_database, connect


def uid(n):
    return str(UUID(int=n))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = 'capstone_test_' + uuid4().hex
        create_database(cls.name)

    @classmethod
    def tearDownClass(cls):
        with connect(autocommit=True) as db:
            db.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(cls.name)))

    def setUp(self):
        self.db = connect(self.name, autocommit=True)
        self.addCleanup(self.db.close)
        self.db.execute('BEGIN')
        self.db.execute('SET ROLE capstone_owner')
        self.db.execute('INSERT INTO reference.locations VALUES (%s, %s, %s, %s, %s, %s)',
                        [uid(1), 'Fixture City', 'MA', '02108', 'fixture', '1'])
        for n, kind in [(3, 'bank'), (4, 'medical_provider'), (5, 'health_insurer')]:
            self.db.execute('INSERT INTO reference.format_rules VALUES (%s, %s, NULL, %s, %s, NULL, %s)',
                            [uid(n), kind, '1', '{}', 'synthetic_design'])
            self.db.execute('INSERT INTO reference.issuers VALUES (%s, %s, %s, %s, true)',
                            [uid(n), kind, f'Fixture {kind}', uid(n)])
        self.db.execute('INSERT INTO truth.generation_batches '
                        '(batch_id, reference_date, generation_seed, generator_version, environment_versions, settings) '
                        "VALUES (%s, '2026-09-05', 42, 'fixture', '{}', '{\"match_phone_region\":false}')", [uid(6)])
        self.person = dict(
            person_id=uid(7), batch_id=uid(6), dataset_split='pilot', first_name='Zoë', last_name="O'Neil",
            gender='fixture', full_phone_number='6175550100', street_number='001', street_name='Example',
            street_suffix='Street', city_state_zip_id=uid(1), date_of_birth='1990-02-28',
            social_security_number='123450001', dl_state='MA', dl_number='S12345678',
            passport_number='A12345678', passport_issue_date='2024-01-01', passport_exp_date='2034-01-01',
            bank_id=uid(3), bank_account_number='000012345678', credit_card_number='4242424242424242',
            credit_card_type='visa', credit_card_exp_month=1, credit_card_exp_year=2028, credit_card_cvv='007',
            medical_provider_id=uid(4), medical_record_number='MR0001',
            health_insurance_company_id=uid(5), health_insurance_member_id='HM0001',
            username='zoe.oneil', ip_address='192.0.2.1')
        self.insert_person(self.person)
        self.provenance_fields = ['first_name','last_name','full_phone_number','date_of_birth','social_security_number',
                                 'dl_number','passport_number','bank_account_number','credit_card_number',
                                 'medical_record_number','health_insurance_member_id','username','ip_address']
        for n, field in enumerate(self.provenance_fields, 100):
            self.db.execute("INSERT INTO reference.format_rules VALUES (%s, %s, NULL, '1', '{}', NULL, 'synthetic_design')", [uid(n), field])
            self.db.execute("INSERT INTO truth.value_provenance VALUES (%s, %s, %s, NULL, 'format_valid_synthetic')", [uid(7), field, uid(n)])
        self.db.execute('UPDATE truth.generation_batches SET frozen_at=current_timestamp WHERE batch_id=%s', [uid(6)])
        self.db.execute('INSERT INTO experiment.templates VALUES (%s, %s, %s, %s, %s, %s)',
                        [uid(8), 'fixture_form', '1', 'Name: {{full_name}}', '{}', digest('Name: {{full_name}}')])
        self.db.execute("INSERT INTO experiment.conditions VALUES (%s, 'fixture_baseline', '1', 0, '[]', false)", [uid(9)])
        self.text = "Name: Zoë O'Neil"
        self.add_document(uid(10))
        self.add_annotation(uid(11), uid(10))
        self.db.execute("INSERT INTO evaluation.policies VALUES (%s, '1', '{}', '{}', '{}', '{}')", [uid(12)])
        self.db.execute("INSERT INTO evaluation.runs VALUES (%s, %s, 'fixture', NULL, NULL, current_timestamp, '{}', 'detect')",
                        [uid(13), uid(12)])
        self.db.execute('INSERT INTO evaluation.document_results '
                        '(run_id, document_id, status, submitted_text, submitted_text_sha256) VALUES (%s, %s, %s, %s, %s)',
                        [uid(13), uid(10), 'succeeded', self.text, digest(self.text)])
        self.db.execute('INSERT INTO evaluation.findings VALUES (%s, %s, %s, %s, %s, 6, 16, %s, .9)',
                        [uid(14), uid(13), uid(10), 'PERSON', 'PERSON', "Zoë O'Neil"])

    def tearDown(self):
        self.db.execute('ROLLBACK')
        self.db.close()

    def insert_person(self, person):
        columns = ', '.join(person)
        markers = ', '.join('%s' for _ in person)
        self.db.execute(f'INSERT INTO truth.people ({columns}) VALUES ({markers})', list(person.values()))

    def add_document(self, doc_id, baseline=None, condition=None, text=None):
        text = self.text if text is None else text
        self.db.execute('INSERT INTO experiment.documents '
                        '(document_id, person_id, template_id, condition_id, baseline_document_id, variation_seed, '
                        'document_date, document_text, applied_operations, text_sha256) '
                        "VALUES (%s, %s, %s, %s, %s, 42, '2026-09-05', %s, '[]', %s)",
                        [doc_id, uid(7), uid(8), condition or uid(9), baseline, text, digest(text)])

    def add_annotation(self, annotation_id, document_id, displayed="Zoë O'Neil", start=6):
        self.db.execute('INSERT INTO experiment.annotations VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, true, false, %s)',
                        [annotation_id, document_id, uid(7), 'full_name', 'PERSON', "Zoë O'Neil", displayed,
                         start, start + len(displayed), uid(15), 'verified'])

    def add_match(self, match_id, annotation=uid(11), finding=uid(14), outcome='exact'):
        self.db.execute('INSERT INTO evaluation.matches VALUES (%s, %s, %s, %s, %s, %s, NULL)',
                        [match_id, uid(13), uid(10), annotation, finding, outcome])

    def test_export_preserves_zeros_and_derives_fields(self):
        row = self.db.execute('SELECT zip_code, bank_account_number, credit_card_cvv, area_code, '
                              'dob_month, dob_day, dob_year, credit_card_exp_date FROM truth.people_export').fetchone()
        self.assertEqual(row, ('02108', '000012345678', '007', '617', 2, 28, 1990, '2028-01'))

    def test_unicode_answer_key_and_clean_audits(self):
        for view in ['truth.integrity_issues', 'experiment.integrity_issues', 'evaluation.integrity_issues']:
            self.assertEqual(self.db.execute(f'SELECT * FROM {view}').fetchall(), [])

    def test_rejects_malformed_canonical_values(self):
        self.db.execute("INSERT INTO truth.generation_batches (batch_id, reference_date, generation_seed, generator_version, environment_versions, settings) VALUES (%s, '2026-09-05', 42, 'fixture', '{}', '{\"match_phone_region\":false}')", [uid(60)])
        for field, value in [('full_phone_number', '(617) 555-0100'), ('social_security_number', '000450001'),
                             ('credit_card_cvv', '12'), ('credit_card_exp_month', 13), ('ip_address', '999.1.2.3'),
                             ('passport_number', '123456789'), ('passport_number', 'a12345678'),
                             ('passport_number', 'AA1234567'), ('passport_number', 'A1234567'),
                             ('date_of_birth', '2008-09-06'), ('date_of_birth', '1945-09-05')]:
            person = deepcopy(self.person)
            person.update(person_id=uid(50), batch_id=uid(60), medical_record_number='MR2', health_insurance_member_id='HM2')
            person[field] = value
            with self.subTest(field=field), self.assertRaises(psycopg.Error), self.db.transaction():
                self.insert_person(person)

    def test_accepts_adult_age_boundaries(self):
        self.db.execute("INSERT INTO truth.generation_batches (batch_id, reference_date, generation_seed, generator_version, environment_versions, settings) VALUES (%s, '2026-09-05', 42, 'fixture', '{}', '{\"match_phone_region\":false}')", [uid(60)])
        for n, dob in enumerate(['2008-09-05', '1946-09-05', '1945-09-06'], 70):
            person = deepcopy(self.person)
            person.update(person_id=uid(n), batch_id=uid(60), date_of_birth=dob,
                          medical_record_number=f'MR{n}', health_insurance_member_id=f'HM{n}')
            self.insert_person(person)

    def test_state_phone_probability_audit(self):
        self.db.execute("INSERT INTO reference.area_codes VALUES (%s,'617','MA','Massachusetts','fixture','1')", [uid(81)])
        self.db.execute("INSERT INTO reference.area_codes VALUES (%s,'212','NY','New York','fixture','1')", [uid(82)])
        for n, (probability, phone, expected_issue) in enumerate([
            (1,'2125550101',True), (1,'6175550101',False),
            (0,'6175550101',True), (0,'2125550101',False),
            (0.8,'2125550101',False), (0.8,'6175550101',False)], 90):
            with self.db.transaction(force_rollback=True):
                settings = {'phone_geography_mode':'state_probability', 'config':{'phone':{'same_state_probability':probability}}}
                self.db.execute("INSERT INTO truth.generation_batches (batch_id,reference_date,generation_seed,generator_version,environment_versions,settings) VALUES (%s,'2026-09-05',42,'fixture','{}',%s)", [uid(n),json.dumps(settings)])
                person = deepcopy(self.person)
                person.update(person_id=uid(n+100),batch_id=uid(n),full_phone_number=phone,
                              medical_record_number=f'MR{n}',health_insurance_member_id=f'HM{n}')
                self.insert_person(person)
                issues = self.db.execute("SELECT issue FROM truth.integrity_issues WHERE record_id=%s",[uid(n+100)]).fetchall()
                self.assertEqual(('phone_geography',) in issues,expected_issue)

    def test_wrong_person_answer_key_rejected(self):
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.db.execute('UPDATE experiment.annotations SET person_id=%s WHERE annotation_id=%s', [uid(999), uid(11)])

    def test_wrong_document_match_rejected(self):
        self.add_document(uid(30))
        self.add_annotation(uid(31), uid(30))
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.add_match(uid(32), annotation=uid(31))

    def test_duplicate_match_rejected(self):
        self.add_match(uid(20))
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.add_match(uid(21))

    def test_invalid_outcome_shape_rejected(self):
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.add_match(uid(20), outcome='false_positive')

    def test_bad_hash_rejected(self):
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.db.execute("UPDATE experiment.documents SET text_sha256=repeat('0', 64) WHERE document_id=%s", [uid(10)])

    def test_wrong_annotation_text_rejected(self):
        self.add_document(uid(30))
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.add_annotation(uid(31), uid(30), displayed='123456789')

    def test_missing_baseline_rejected(self):
        self.db.execute("INSERT INTO experiment.conditions VALUES (%s, 'spacing', '1', 1, '[]', false)", [uid(40)])
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.add_document(uid(41), condition=uid(40))

    def test_score_completion_requires_accounting(self):
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.db.execute("UPDATE evaluation.document_results SET scoring_status='complete'")
        self.add_match(uid(20))
        self.db.execute("UPDATE evaluation.document_results SET scoring_status='complete'")
        self.assertEqual(self.db.execute('SELECT * FROM evaluation.integrity_issues').fetchall(), [])

    def test_different_submitted_text_rejected(self):
        self.add_document(uid(30))
        alternate = self.text + '!'
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.db.execute('INSERT INTO evaluation.document_results '
                            '(run_id, document_id, status, submitted_text, submitted_text_sha256) VALUES (%s,%s,%s,%s,%s)',
                            [uid(13), uid(30), 'succeeded', alternate, digest(alternate)])

    def test_frozen_truth_cannot_change(self):
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.db.execute("UPDATE truth.people SET first_name='Changed'")
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.db.execute('UPDATE truth.generation_batches SET frozen_at=NULL')
        person = deepcopy(self.person)
        person.update(person_id=uid(50), medical_record_number='MR2', health_insurance_member_id='HM2')
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.insert_person(person)

    def test_roles_separate_writes(self):
        self.db.execute('RESET ROLE')
        self.db.execute('SET ROLE capstone_evaluator')
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute('SELECT * FROM truth.people')
        self.add_match(uid(20))
        self.db.execute("UPDATE evaluation.document_results SET scoring_status='complete'")
        self.db.execute('RESET ROLE')
        self.db.execute('SET ROLE capstone_reader')
        self.assertEqual(self.db.execute('SELECT count(*) FROM truth.people').fetchone()[0], 1)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("INSERT INTO experiment.conditions VALUES (%s, 'forbidden', '1', 0, '[]', false)", [uid(90)])

    def test_document_writer_can_build_and_annotate(self):
        self.db.execute('RESET ROLE')
        self.db.execute('SET ROLE capstone_document_writer')
        self.add_document(uid(30))
        self.add_annotation(uid(31), uid(30))
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("UPDATE truth.people SET first_name='Changed'")

    def test_generator_can_insert_and_freeze(self):
        self.db.execute('RESET ROLE')
        self.db.execute('SET ROLE capstone_generator')
        self.db.execute("INSERT INTO truth.generation_batches (batch_id, reference_date, generation_seed, generator_version, environment_versions, settings) VALUES (%s, '2026-09-05', 42, 'fixture', '{}', '{\"match_phone_region\":false}')", [uid(60)])
        person = deepcopy(self.person)
        person.update(person_id=uid(61), batch_id=uid(60))
        self.insert_person(person)
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.db.execute('UPDATE truth.generation_batches SET frozen_at=current_timestamp WHERE batch_id=%s', [uid(60)])
        for n, field in enumerate(self.provenance_fields, 100):
            self.db.execute("INSERT INTO truth.value_provenance VALUES (%s, %s, %s, NULL, 'format_valid_synthetic')", [uid(61), field, uid(n)])
        self.db.execute('UPDATE truth.generation_batches SET frozen_at=current_timestamp WHERE batch_id=%s', [uid(60)])

    def test_false_exact_match_rejected(self):
        self.db.execute('INSERT INTO evaluation.findings VALUES (%s, %s, %s, %s, %s, 6, 9, %s, .9)',
                        [uid(50), uid(13), uid(10), 'PERSON', 'PERSON', 'Zoë'])
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.transaction():
            self.add_match(uid(51), finding=uid(50), outcome='exact')
        self.add_match(uid(52), finding=uid(50), outcome='partial')

    def test_variation_keeps_truth_unchanged(self):
        before = self.db.execute('SELECT * FROM truth.people').fetchall()
        self.db.execute("INSERT INTO experiment.conditions VALUES (%s, 'phone_spacing', '1', 1, '[{\"field\":\"phone\"}]', false)", [uid(40)])
        self.add_document(uid(41), baseline=uid(10), condition=uid(40), text='Phone: (617) 555-0100')
        self.assertEqual(before, self.db.execute('SELECT * FROM truth.people').fetchall())
        self.assertEqual(self.db.execute('SELECT document_text FROM experiment.documents WHERE document_id=%s', [uid(10)]).fetchone()[0], self.text)


class CreationTests(unittest.TestCase):
    def test_persistent_database_is_empty_and_never_overwritten(self):
        name = 'capstone_test_' + uuid4().hex
        try:
            create_database(name)
            report = inspect_database(name)
            self.assertEqual((report['tables'], report['views'], report['people'], report['documents'], report['runs']), (24, 4, 0, 0, 0))
            with self.assertRaises(FileExistsError):
                create_database(name)
            self.assertEqual(report, inspect_database(name))
        finally:
            with connect(autocommit=True) as db:
                db.execute(sql.SQL('DROP DATABASE IF EXISTS {}').format(sql.Identifier(name)))


if __name__ == '__main__':
    unittest.main()
