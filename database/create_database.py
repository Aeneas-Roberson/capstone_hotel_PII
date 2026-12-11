"""Create or inspect the capstone database in the isolated project PostgreSQL instance."""
import argparse
import getpass
import hashlib
from pathlib import Path
import psycopg
from psycopg import sql

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOCKET = ROOT / '.postgres' / 'run'
PORT = 55436
DDL = HERE / 'schema.sql'
SCRIPTS = [DDL, HERE / 'guards.sql', HERE / 'permissions.sql']
BASELINE_ID = '00000000-0000-4000-8000-000000000001'
ROLES = ['capstone_owner', 'capstone_generator', 'capstone_document_writer', 'capstone_evaluator', 'capstone_reader']
MIGRATIONS = [(2, HERE / 'migrations' / '002_name_tables.sql'),
              (3, HERE / 'migrations' / '003_address_name_lookups.sql'),
              (4, HERE / 'migrations' / '004_remove_area_codes.sql'),
              (5, HERE / 'migrations' / '005_us_area_codes.sql'),
              (6, HERE / 'migrations' / '006_passport_format.sql'),
              (7, HERE / 'migrations' / '007_exclude_states.sql'),
              (8, HERE / 'migrations' / '008_phone_state_probability.sql'),
              (9, HERE / 'migrations' / '009_bulk_integrity.sql'),
              (10, HERE / 'migrations' / '010_freeze_batch_checks.sql')]


def connect(database='postgres', **kwargs):
    return psycopg.connect(dbname=database, host=str(SOCKET), port=PORT, user=getpass.getuser(), **kwargs)


def schema_hash():
    return hashlib.sha256(b'\n'.join(p.read_bytes() for p in SCRIPTS)).hexdigest()


def create_database(name='capstone'):
    with connect(autocommit=True) as admin:
        if admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', [name]).fetchone():
            raise FileExistsError(f'Refusing to replace existing database: {name}')
        for role in ROLES:
            if not admin.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', [role]).fetchone():
                admin.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(role)))
        admin.execute(sql.SQL("CREATE DATABASE {} OWNER capstone_owner TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    # A failed install leaves an identifiable, empty database for inspection, never deletes user data.
    with connect(name) as db:
        db.execute('SET ROLE capstone_owner')
        for script in SCRIPTS:
            db.execute(script.read_text())
        db.execute('INSERT INTO public.schema_versions(version, postgres_version, ddl_sha256) VALUES (1, %s, %s)',
                   [db.execute('SHOW server_version').fetchone()[0], schema_hash()])
        db.execute("INSERT INTO experiment.conditions VALUES (%s, 'clean_baseline', '1', 0, '[]', false)", [BASELINE_ID])
    migrate_database(name)
    return inspect_database(name)


def migrate_database(name='capstone'):
    with connect(name) as db:
        db.execute('SET ROLE capstone_owner')
        db.execute('LOCK TABLE public.schema_versions IN EXCLUSIVE MODE')
        for version, path in MIGRATIONS:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            existing = db.execute('SELECT ddl_sha256 FROM public.schema_versions WHERE version=%s', [version]).fetchone()
            if existing:
                if existing[0] != digest:
                    raise ValueError(f'Migration {version} differs from the installed version.')
                continue
            db.execute(path.read_text())
            db.execute('INSERT INTO public.schema_versions(version, postgres_version, ddl_sha256) VALUES (%s,%s,%s)',
                       [version, db.execute('SHOW server_version').fetchone()[0], digest])


def inspect_database(name='capstone'):
    with connect(name) as db:
        db.execute('SET TRANSACTION READ ONLY')
        rows = db.execute('SELECT version, postgres_version, ddl_sha256 FROM public.schema_versions ORDER BY version').fetchall()
        expected = [(1, schema_hash())] + [(v, hashlib.sha256(p.read_bytes()).hexdigest()) for v, p in MIGRATIONS]
        if [(r[0], r[2]) for r in rows] != expected:
            raise ValueError('Database metadata differs from the saved schema scripts.')
        counts = dict(db.execute("SELECT table_type, count(*) FROM information_schema.tables WHERE table_schema IN ('reference','truth','experiment','evaluation','public') GROUP BY table_type").fetchall())
        if counts != {'BASE TABLE': 24, 'VIEW': 4}:
            raise ValueError(f'Unexpected database objects: {counts}')
        issues = []
        for group in ['truth', 'experiment', 'evaluation']:
            issues.extend(db.execute(sql.SQL('SELECT * FROM {}.integrity_issues').format(sql.Identifier(group))).fetchall())
        if issues:
            raise ValueError(f'Integrity issues: {issues}')
        return dict(tables=24, views=4, schema_version=rows[-1][0], postgres_version=rows[-1][1],
                    people=db.execute('SELECT count(*) FROM truth.people').fetchone()[0],
                    documents=db.execute('SELECT count(*) FROM experiment.documents').fetchone()[0],
                    runs=db.execute('SELECT count(*) FROM evaluation.runs').fetchone()[0])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', default='capstone')
    parser.add_argument('--check', action='store_true')
    args=parser.parse_args()
    print(inspect_database(args.name) if args.check else create_database(args.name))


if __name__ == '__main__':
    main()
