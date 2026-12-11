"""Import the supplied SimpleMaps city/state/ZIP lookup without altering existing rows."""
import csv
import hashlib
import io
import json
from pathlib import Path
import re
from uuid import uuid5, NAMESPACE_URL
from zipfile import ZipFile

from create_database import connect, migrate_database

SOURCE = Path(__file__).resolve().parent / 'sources' / 'simplemaps_uszips_basicv1.95.1.zip'
VERSION = 'simplemaps_uszips_basicv1.95.1'


def main():
    with ZipFile(SOURCE) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read('uszips.csv').decode('utf-8-sig'))))
    if not rows or len({r['zip'] for r in rows}) != len(rows):
        raise ValueError('ZIP codes must be present and unique in this source.')
    values = []
    for row in rows:
        zipcode, city, state = row['zip'], row['city'].strip(), row['state_id']
        if not re.fullmatch(r'[0-9]{5}', zipcode) or not re.fullmatch(r'[A-Z]{2}', state) or not city:
            raise ValueError(f'Invalid location: {row}')
        if state in {"OR", "WV"} or re.search(r"\b(Oregon|West Virginia)\b", city, re.I):
            continue
        key = uuid5(NAMESPACE_URL, f'{VERSION}/{zipcode}/{state}/{city}')
        values.append((key, city, state, zipcode, SOURCE.as_uri(), VERSION))

    migrate_database()
    with connect('capstone') as db:
        db.execute('SET ROLE capstone_owner')
        db.execute('CREATE TEMP TABLE location_import (LIKE reference.locations) ON COMMIT DROP')
        with db.cursor() as cursor:
            with cursor.copy('COPY location_import FROM STDIN') as writer:
                for row in values:
                    writer.write_row(row)
        inserted = db.execute('INSERT INTO reference.locations SELECT * FROM location_import '
                              'ON CONFLICT (city, state_code, zip_code, source_version) DO NOTHING').rowcount
        missing = db.execute('SELECT count(*) FROM (SELECT * FROM location_import EXCEPT '
                             'SELECT * FROM reference.locations) differences').fetchone()[0]
        if missing:
            raise ValueError(f'{missing} source records do not match the database.')
        total = db.execute('SELECT count(*) FROM reference.locations WHERE source_version=%s', [VERSION]).fetchone()[0]
    metadata = {
        'source_file': SOURCE.name, 'source_version': VERSION,
        'archive_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        'source_rows': len(rows), 'imported_rows': total,
        'mapping': {'zip': 'zip_code', 'city': 'city', 'state_id': 'state_code'},
        'notes': 'User-supplied SimpleMaps lookup. Other source columns and license retained in original archive. Not independently certified against USPS.',
    }
    SOURCE.with_suffix('.metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(f'reference.locations: {inserted} inserted; {total} source records verified.')


if __name__ == '__main__':
    main()
