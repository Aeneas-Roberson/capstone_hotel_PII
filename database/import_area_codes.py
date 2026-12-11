"""Import U.S. entries from the text extracted from the supplied area-code PDF."""
import csv
import hashlib
import json
import re
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from create_database import connect, inspect_database, migrate_database

SOURCE = Path(__file__).resolve().parent / 'sources'
REGIONS = dict(line.split('|') for line in '''Alabama|AL
Alaska|AK
Arizona|AZ
Arkansas|AR
California|CA
Colorado|CO
Connecticut|CT
Delaware|DE
Florida|FL
Georgia|GA
Hawaii|HI
Idaho|ID
Illinois|IL
Indiana|IN
Iowa|IA
Kansas|KS
Kentucky|KY
Louisiana|LA
Maine|ME
Maryland|MD
Massachusetts|MA
Michigan|MI
Minnesota|MN
Mississippi|MS
Missouri|MO
Montana|MT
Nebraska|NE
Nevada|NV
New Hampshire|NH
New Jersey|NJ
New Mexico|NM
New York|NY
North Carolina|NC
North Dakota|ND
Ohio|OH
Oklahoma|OK
Oregon|OR
Pennsylvania|PA
Rhode Island|RI
South Carolina|SC
South Dakota|SD
Tennessee|TN
Texas|TX
Utah|UT
Vermont|VT
Virginia|VA
Washington|WA
West Virginia|WV
Wisconsin|WI
Wyoming|WY
Washington, DC|DC
Puerto Rico|PR
Virgin Islands|VI
Guam|GU
Northern Mariana Islands|MP
American Samoa|AS'''.splitlines())


def main():
    raw = (SOURCE / 'area_codes_extracted.txt').read_text()
    entries = []
    for line in raw.splitlines():
        starts = list(re.finditer(r'(?<!\d)([2-9]\d{2})\s+', line))
        for i, match in enumerate(starts):
            end = starts[i + 1].start() if i + 1 < len(starts) else len(line)
            value = line[match.end():end].strip()
            region = re.split(r'\s+(?:EDT|CDT|MDT|PDT|ADT|\(UTC|Newfoundland(?=\s*/))', value, maxsplit=1)[0].strip()
            entries.append((match[1], region))
    if len({code for code, _ in entries}) != len(entries):
        raise ValueError('Repeated source code; inspect extraction.')
    kept = sorted((code, REGIONS[region], region) for code, region in entries if region in REGIONS and REGIONS[region] not in {"OR", "WV"})
    excluded = sorted((code, region) for code, region in entries if region not in REGIONS or REGIONS[region] in {"OR", "WV"})
    known_excluded = {'Oregon', 'West Virginia', 'Alberta', 'Manitoba', 'Saskatchewan', 'Ontario', 'Quebec',
                      'British Columbia', 'New Brunswick', 'Newfoundland',
                      'Nova Scotia / Prince Edward Island', 'Yukon / Nunavut / NW Territories'}
    if any(region not in known_excluded for _, region in excluded):
        raise ValueError(f'Unrecognized region: {excluded}')
    if set(REGIONS.values()) - {"OR", "WV"} != {state for _, state, _ in kept}:
        raise ValueError('Missing expected U.S. region.')
    digest = hashlib.sha256((SOURCE / 'area_codes.pdf').read_bytes()).hexdigest()
    migrate_database()
    with connect('capstone') as db:
        db.execute('SET ROLE capstone_owner')
        with db.cursor() as cur:
            cur.executemany('''INSERT INTO reference.area_codes
                (area_code_id, area_code, state_code, region_name, source_url, source_version)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (area_code) DO NOTHING''',
                [(uuid5(NAMESPACE_URL, 'capstone/us-area-code/' + code), code, state, region,
                  (SOURCE / 'area_codes.pdf').as_uri(), digest) for code, state, region in kept])
        stored = db.execute('SELECT area_code, state_code, region_name FROM reference.area_codes ORDER BY area_code').fetchall()
        if stored != kept:
            raise ValueError('Database does not exactly match filtered source.')
    with (SOURCE / 'us_area_codes.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['area_code', 'state_code', 'region_name'])
        writer.writerows(kept)
    report = {'source': 'area_codes.pdf', 'sha256': digest, 'source_entries': len(entries),
              'imported': len(kept), 'excluded_count': len(excluded), 'excluded_entries': excluded,
              'scope': '48 included U.S. states, District of Columbia, and U.S. territories',
              'territory_codes': [row for row in kept if row[1] in {'PR','VI','GU','MP','AS'}],
              'currency': 'Imported as supplied; no independent currency check.',
              'geography': 'State/territory only; precise location mapping remains pending.'}
    (SOURCE / 'area_codes_import.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    print(inspect_database())


if __name__ == '__main__':
    main()
