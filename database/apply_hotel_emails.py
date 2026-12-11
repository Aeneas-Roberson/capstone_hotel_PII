"""Replace hotel_universe emails with varied, pattern-weighted synthetic addresses.

Each address is built from the guest's own profile (name, birth year, phone area
code, city, username) plus a seeded colour, hobby or industry word. Patterns and
separators are weighted so the pool looks like a mix of real consumer addresses.

Usage:
    python database/apply_hotel_emails.py            # preview only
    python database/apply_hotel_emails.py --apply    # write to the DB
"""
import argparse
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'hotel_universe'
SEED = 2026102801

# Domains. Set at the top so the provider mix can be swapped in one place.
DOMAINS = [('gmail.com', 40), ('yahoo.com', 14), ('outlook.com', 12), ('hotmail.com', 10),
           ('icloud.com', 10), ('aol.com', 5), ('comcast.net', 4), ('protonmail.com', 3), ('att.net', 2)]
COLORS = ['blue', 'red', 'green', 'silver', 'gold', 'black', 'purple', 'orange', 'teal', 'gray']
HOBBIES = ['golf', 'runs', 'hikes', 'cooks', 'reads', 'travels', 'fishing', 'music', 'photo', 'skis']
INDUSTRIES = ['law', 'realty', 'design', 'tech', 'consulting', 'sales', 'nurse', 'cpa', 'media', 'build']

# (fields, weight). Larger weights make a pattern more common.
PATTERNS = [
    (('first_name', 'last_name'), 22),
    (('first_initial', 'last_name'), 12),
    (('first_initial', 'last_name', 'birth_year'), 12),
    (('first_name', 'last_name', 'birth_year'), 8),
    (('first_name', 'last_initial'), 7),
    (('last_name', 'first_name'), 5),
    (('last_name', 'first_initial', 'area_code'), 5),
    (('first_name', 'last_name', 'number'), 6),
    (('first_name', 'color'), 3),
    (('first_name', 'hobby'), 3),
    (('first_name', 'industry'), 3),
    (('industry', 'last_name'), 2),
    (('first_initial', 'last_initial', 'city'), 2),
    (('first_name', 'city', 'area_code'), 2),
    (('username',), 4),
    (('first_name', 'birth_year'), 4),
]
SEPARATORS = [('', 55), ('.', 30), ('_', 10), ('-', 5)]


def normalize(value):
    text = unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]', '', text)


def pick(rng, weighted):
    return rng.choices([v for v, _ in weighted], weights=[w for _, w in weighted])[0]


def generate(rows, seed=SEED):
    rng, used, out = random.Random(seed), set(), {}
    for row in rows:
        v = {k: normalize(row[k]) for k in ('first_name', 'last_name', 'city', 'username')}
        v['birth_year'] = str(row['date_of_birth'].year)
        v['area_code'] = row['full_phone_number'][:3]
        v['first_initial'], v['last_initial'] = v['first_name'][0], v['last_name'][0]
        v['color'], v['hobby'], v['industry'] = rng.choice(COLORS), rng.choice(HOBBIES), rng.choice(INDUSTRIES)
        available = [(f, w) for f, w in PATTERNS if all(v.get(x) or x == 'number' for x in f)]
        for _ in range(1000):
            fields = pick(rng, available)
            parts = [str(rng.randint(1, 99)) if f == 'number' else v[f] for f in fields]
            if 'birth_year' in fields and rng.random() < 0.4:
                parts[fields.index('birth_year')] = v['birth_year'][-2:]
            sep = '' if fields == ('username',) else pick(rng, SEPARATORS)
            local = sep.join(parts)
            domain = pick(rng, DOMAINS)
            if len(local) > 64 or not local[0].isalpha():
                continue
            key = (local.replace('.', '') if domain == 'gmail.com' else local, domain)
            if key not in used:
                used.add(key)
                out[row['person_id']] = {'email': f'{local}@{domain}', 'pattern': '+'.join(fields), 'separator': sep}
                break
        else:
            raise RuntimeError(f"no unique address for {row['person_id']}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    with psycopg.connect(dbname='capstone', host=str(ROOT / '.postgres/run'), port=55436) as conn:
        with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute('SELECT h.person_id, h.first_name, h.last_name, h.city, h.full_phone_number, h.email, p.date_of_birth, p.username '
                        'FROM public.hotel_universe h JOIN truth.people_export p USING(person_id) ORDER BY h.person_id')
            rows = cur.fetchall()
            assert len(rows) == 500
            emails = generate(rows)
            assert len({e['email'] for e in emails.values()}) == 500
            for r in rows[:15]:
                print(f"{r['first_name']} {r['last_name']:<14} {emails[r['person_id']]['email']}")
            print(Counter(e['pattern'] for e in emails.values()).most_common())
            print(Counter(e['email'].split('@')[1] for e in emails.values()).most_common())
            if not args.apply:
                print('Preview only; pass --apply to write.')
                return
            cur.executemany('UPDATE public.hotel_universe SET email=%s WHERE person_id=%s',
                            [(e['email'], pid) for pid, e in emails.items()])
            cur.execute('SELECT count(DISTINCT email) FROM public.hotel_universe')
            assert cur.fetchone()['count'] == 500
            cur.execute('SELECT row_to_json(h) AS r FROM public.hotel_universe h ORDER BY person_id')
            data = [r['r'] for r in cur.fetchall()]
    backup = OUT / 'profiles_before_varied_emails.jsonl'
    if not backup.exists():
        backup.write_text((OUT / 'profiles.jsonl').read_text())
    (OUT / 'profiles.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in data))
    path = OUT / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest.update(email_generation_seed=SEED, email_status='Varied synthetic consumer-style addresses; see email_generation.json.')
    path.write_text(json.dumps(manifest, indent=2) + '\n')
    record = {'seed': SEED, 'domains': DOMAINS, 'patterns': [['+'.join(f), w] for f, w in PATTERNS],
              'separators': SEPARATORS, 'previous_format': 'guest.NNNN@example.com',
              'emails': {str(k): v for k, v in sorted(emails.items(), key=lambda x: str(x[0]))}}
    (OUT / 'email_generation.json').write_text(json.dumps(record, indent=2) + '\n')
    print('Wrote 500 emails, profiles.jsonl, manifest.json and email_generation.json')


if __name__ == '__main__':
    main()
