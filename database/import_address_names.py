"""Load user-supplied street/surname lists; the withdrawn area-code file is not imported."""
import hashlib
import json
from pathlib import Path
import re
from uuid import uuid5, NAMESPACE_URL

from psycopg import sql
from create_database import connect, migrate_database, inspect_database

SOURCE = Path(__file__).resolve().parent / 'sources'


def read_source(name):
    return [line.strip() for line in (SOURCE/name).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def main():
    lists = {
        'street_names': ('street-names.txt', 'name', read_source('street-names.txt')),
        'street_suffixes': ('street-types.txt', 'suffix', read_source('street-types.txt')),
        'last_names': ('last-name.txt', 'name', []),
    }
    for line in read_source('last-name.txt'):
        match = re.fullmatch(r'(.+?)\s+\d+\.\d+\s+\d+\.\d+\s+\d+', line)
        if not match:
            raise ValueError('Unexpected surname source layout.')
        lists['last_names'][2].append(match.group(1))
    migrate_database()
    report = {}
    with connect('capstone') as db:
        db.execute('SET ROLE capstone_owner')
        for table, (filename, field, values) in lists.items():
            names = sorted(set(values))
            query = sql.SQL('INSERT INTO reference.{} ({}) VALUES (%s) ON CONFLICT ({}) DO NOTHING').format(
                sql.Identifier(table), sql.Identifier(field), sql.Identifier(field))
            existing = {r[0] for r in db.execute(sql.SQL('SELECT {} FROM reference.{}').format(sql.Identifier(field), sql.Identifier(table)))}
            with db.cursor() as cursor:
                cursor.executemany(query, [(name,) for name in names if name not in existing])
            stored = {r[0] for r in db.execute(sql.SQL('SELECT {} FROM reference.{}').format(sql.Identifier(field), sql.Identifier(table)))}
            if not set(names).issubset(stored):
                raise ValueError(f'Import mismatch: {table}')
            report[table] = {'source': filename, 'sha256': hashlib.sha256((SOURCE/filename).read_bytes()).hexdigest(),
                             'unique_values': len(names), 'duplicates_removed': len(values)-len(names)}
        db.execute("INSERT INTO reference.format_rules VALUES (%s,'street_number','US','1',%s,%s,'synthetic_design') ON CONFLICT (rule_id) DO NOTHING",
                   [uuid5(NAMESPACE_URL,'capstone/street_number/1-10999/v1'),
                    json.dumps({'minimum':1,'maximum':10999,'inclusive':True,'distribution':'uniform_integer','canonical_render':'decimal_no_padding'}),
                    'user-specified'])
        report['area_codes'] = 'Withdrawn by user; awaiting replacement. Not imported.'
        report['street_number'] = {'minimum':1,'maximum':10999,'inclusive':True}
    (SOURCE/'address_names_import.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    print(inspect_database())


if __name__ == '__main__':
    main()
