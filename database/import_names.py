"""Import the saved What to Expect name lists, without rankings."""
import json
from pathlib import Path
from psycopg import sql
from create_database import connect, migrate_database, inspect_database


def main():
    migrate_database()
    source = Path(__file__).resolve().parent / 'sources'
    with connect('capstone') as db:
        db.execute('SET ROLE capstone_owner')
        for kind in ('boy', 'girl'):
            names = json.loads((source / f'{kind}_names.json').read_text())
            if len(names) != 1000 or len(set(names)) != 1000:
                raise ValueError(f'Expected 1,000 distinct {kind} names.')
            table = sql.Identifier('reference', f'{kind}_names')
            # Re-importing is harmless and does not consume IDs for existing names.
            existing = {row[0] for row in db.execute(sql.SQL('SELECT name FROM {}').format(table))}
            with db.cursor() as cursor:
                cursor.executemany(sql.SQL('INSERT INTO {} (name) VALUES (%s) ON CONFLICT (name) DO NOTHING').format(table),
                                   [(name,) for name in sorted(names) if name not in existing])
            saved = {row[0] for row in db.execute(sql.SQL('SELECT name FROM {}').format(table))}
            if not set(names).issubset(saved):
                raise ValueError('Database names do not match the extracted source.')
            print(f'reference.{kind}_names: {len(saved)} names')
    print(inspect_database())


if __name__ == '__main__':
    main()
