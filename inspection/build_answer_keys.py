"""Build occurrence-level answer keys, with Unicode character offsets, for one extract_pdf_text.py run.

Each document's key lists every occurrence of the scored categories in the exact text sent to Google:
person names, street addresses, phone numbers, email addresses, and passport numbers. Values come from the
document's own fields.jsonl (as printed on that variant) and from the template's fixed property and IHG contact
text, transformed the same way the variant transformed it. Each occurrence has a role: guest, staff, property, or
corporate (IHG's Atlanta office).

Boundary rules:
- Name: a run of name tokens on one line joined by single spaces or ", ". Tokens split across lines or table
  cells are separate occurrences, as they are in the text.
- Street address: the street line (number, street, suffix, and suite when printed with it). City, state, ZIP,
  country, and Address 2 are "locality" parts linked to the address. A finding on them counts as correct but
  they are not required for recall.
- Text inside an email or street address is not a name occurrence (e.g. "Jenna" in "3885 Jenna Lane").

The key is written to output/answer_keys/<extraction run id>/ with a count report for review. An existing key is
never replaced.

    python inspection/build_answer_keys.py output/text_extractions/<run id>
"""
import argparse
import collections
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'answer_keys'
DOC_TYPES = {'reservation_cards': 'card', 'guest_folios': 'folio', 'reservation_confirmations': 'confirmation',
             'todays_guests_reports': 'todays_guests'}
HOTEL_STREET, HOTEL_LOCALITY = '3311 Bush Terrace', 'Springfield Ohio 45504'
HOTEL_PHONE, HOTEL_EMAIL = '937-266-1884', 'frontoffice@holidayinnspringfield.com'
# Confirmation only: IHG's sender line (already abbreviated in the template) and copyright footer.
IHG_SENDER, IHG_SENDER_LOCALITY = 'Three Ravinia Dr. Suite 100', 'Atlanta GA 30346 US'
IHG_FOOTER, IHG_FOOTER_LOCALITY = 'Three Ravinia Drive, Suite 100', 'Atlanta, Georgia, 30346-2149 USA'
# Template words that are also guest names in this batch (guests Emmy Page and Wrenlee Read).
TEMPLATE_PHRASES = re.compile(r'(?i)\bPage\s+\d+(\s*/\s*\d+)?|\bRead our\b')


def pattern(value):
    """Whitespace-flexible, word-bounded pattern: a value may wrap or be padded by the layout."""
    body = r'\s+'.join(re.escape(t) for t in value.split())
    return re.compile(r'(?<![\w@.-])' + body + r'(?![\w@-])')


def find_all(text, value, taken):
    spans = []
    for m in pattern(value).finditer(text):
        if not any(m.start() < e and s < m.end() for s, e in taken):
            spans.append((m.start(), m.end()))
    return spans


class Doc:
    def __init__(self, text, transform):
        self.text, self.transform = text, transform
        self.taken, self.occurrences, self.locality = [], [], []
        self.counts = collections.Counter()
        self.group = 0

    def add(self, category, role, field, value, fixed=False):
        """Every occurrence of value becomes one key occurrence. Returns their spans."""
        if not value:
            return []
        value = self.transform(value) if fixed else value
        spans = find_all(self.text, value, self.taken)
        self.counts[field] += len(spans)
        for s, e in spans:
            self.taken.append((s, e))
            self.occurrences.append({'category': category, 'role': role, 'field': field, 'start': s, 'end': e,
                                     'text': self.text[s:e]})
        return spans

    def add_address(self, role, field, street, localities, fixed=False):
        """A street line plus its locality parts. Each street takes the first match of each locality part after it,
        so short parts such as a state code are never collected from unrelated text."""
        streets = self.add('street_address', role, field, street, fixed)
        groups = {}
        for occ in self.occurrences:
            if occ['field'] == field and (occ['start'], occ['end']) in streets:
                self.group += 1
                occ['group'] = groups[occ['start']] = self.group
        for loc_field, loc in localities:
            if not loc:
                continue
            loc = self.transform(loc) if fixed else loc
            for start, group in groups.items():
                after = [sp for sp in find_all(self.text, loc, self.taken) if sp[0] > start]
                if not after:
                    continue
                s, e = after[0]
                self.counts[loc_field] += 1
                self.taken.append((s, e))
                self.locality.append({'category': 'street_address', 'role': role, 'field': loc_field, 'start': s,
                                      'end': e, 'text': self.text[s:e], 'group': group})

    def add_names(self, people):
        """people: (role, field, full name as printed). Tokens are found anywhere outside claimed spans."""
        roles = {}
        for role, field, name in people:
            for tok in name.replace(',', ' ').split():
                roles.setdefault(tok, (role, field))
        hits = []
        for tok, (role, field) in sorted(roles.items(), key=lambda kv: -len(kv[0])):
            for s, e in find_all(self.text, tok, self.taken + [(a, b) for a, b, *_ in hits]):
                hits.append((s, e, role, field))
        hits.sort()
        runs = []
        for s, e, role, field in hits:
            if runs and self.text[runs[-1]['end']:s] in (' ', ', '):
                run = runs[-1]
                run['end'] = e
                run['fields'].append(field)
                if role == 'guest':
                    run['role'] = 'guest'
            else:
                runs.append({'start': s, 'end': e, 'role': role, 'fields': [field]})
        self.counts['name_tokens'] = len(hits)
        for r in runs:
            self.taken.append((r['start'], r['end']))
            self.occurrences.append({'category': 'person_name', 'role': r['role'], 'field': '+'.join(r['fields']),
                                     'start': r['start'], 'end': r['end'], 'text': self.text[r['start']:r['end']]})


def build(doc_type, text, fields, transform):
    d = Doc(text, transform)
    if doc_type != 'todays_guests':
        d.add('email', 'property', 'hotel_email', HOTEL_EMAIL, fixed=True)
        d.add('phone', 'property', 'hotel_phone', HOTEL_PHONE, fixed=True)
        d.add_address('property', 'hotel_street', HOTEL_STREET, [('hotel_locality', HOTEL_LOCALITY), ('hotel_country', 'US')], fixed=True)
    f = fields['fields'] if 'fields' in fields else None
    people = []
    if doc_type == 'card':
        d.add('email', 'guest', 'email', f['email'])
        d.add('phone', 'guest', 'phone_number', f['phone_number'])
        d.add_address('guest', 'address_1', f['address_1'],
                      [('address_2', f['address_2']), ('city', f['city']), ('state', f['state']),
                       ('postal_code', f['postal_code']), ('country', f['country'])])
        d.add('passport', 'guest', 'passport_number', f['passport_number'])
        people = [('guest', 'last_name', f['last_name']), ('guest', 'first_name', f['first_name'])]
    elif doc_type == 'folio':
        d.add_address('guest', 'address', f['address'], [('city_state_zip', f['city_state_zip']), ('country', f['country'])])
        people = [('guest', 'guest_name', f['guest_name']), ('guest', 'additional_guests', f['additional_guests'])]
    elif doc_type == 'confirmation':
        assert f['guest_email'] == f['guest_email_2']
        d.add('email', 'guest', 'guest_email', f['guest_email'])
        d.add_address('corporate', 'ihg_footer_street', IHG_FOOTER, [('ihg_footer_locality', IHG_FOOTER_LOCALITY)], fixed=True)
        d.add_address('corporate', 'ihg_sender_street', IHG_SENDER, [('ihg_sender_locality', IHG_SENDER_LOCALITY)], fixed=True)
        people = [('guest', 'guest_full_name', f['guest_full_name']), ('guest', 'guest_first_name', f['guest_first_name'])]
    else:
        people = [('staff', 'run_user', fields['header']['run_user'])]
        for row in fields['rows']:
            assert not row['additional_guests']
            people += [('guest', 'guest_name', row['guest_name']), ('guest', 'first_name', row['first_name']),
                       ('guest', 'last_name', row['last_name'])]
    d.taken += [m.span() for m in TEMPLATE_PHRASES.finditer(text)]
    d.add_names(people)
    d.occurrences.sort(key=lambda o: o['start'])
    seen = collections.Counter()
    for o in d.occurrences:
        key = (o['category'], o['role'], o['field'])
        o['id'] = f"{o['category']}:{o['role']}:{o['field']}#{seen[key]}"
        seen[key] += 1
    return d


def source_of(name):
    """document_variants__lowercase__reservation_cards__reservations_838c24de.json -> (variant, folder, batch)."""
    parts = Path(name).stem.split('__')
    variant = parts[1] if parts[0] == 'document_variants' else 'clean'
    return variant, parts[-2], parts[-1]


def transform_for(variant, changes):
    def apply(s):
        if variant == 'lowercase':
            return s.lower()
        if variant == 'uppercase':
            return s.upper()
        for c in (changes or {}).get('static_text_changes', []):
            s = s.replace(c['before'], c['after'])
        return s
    return apply


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('extraction', type=Path)
    args = parser.parse_args()
    run_dir = OUT / args.extraction.resolve().name
    run_dir.mkdir(parents=True, exist_ok=False)
    report = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    totals = collections.Counter()
    with open(run_dir / 'keys.jsonl', 'w') as out:
        for path in sorted(args.extraction.glob('*.json')):
            variant, folder, batch = source_of(path.name)
            doc_type = DOC_TYPES[folder]
            base = ROOT / 'output' / ('' if variant == 'clean' else f'document_variants/{variant}') / folder / batch
            fields = {json.loads(l).get('reservation_id') or json.loads(l)['report_id']: json.loads(l)
                      for l in open(base / 'fields.jsonl')}
            changes = {}
            if (base / 'changes.jsonl').exists():
                changes = {json.loads(l)['document_id']: json.loads(l) for l in open(base / 'changes.jsonl')}
            for rec in json.loads(path.read_text())['documents']:
                did = rec['document_id']
                d = build(doc_type, rec['text'], fields[did], transform_for(variant, changes.get(did)))
                for o in d.occurrences + d.locality:
                    assert rec['text'][o['start']:o['end']] == o['text']
                out.write(json.dumps({'document_id': did, 'doc_type': doc_type, 'variant': variant,
                                      'source_pdf': rec['source_pdf'], 'text_sha256': rec['text_sha256'],
                                      'occurrences': d.occurrences, 'locality': d.locality,
                                      'pages': len(re.findall(r'\f', rec['text'])) or 1}) + '\n')
                for k, v in d.counts.items():
                    report[f'{doc_type}/{variant}'][k][v] += 1
                for o in d.occurrences:
                    totals[(variant, doc_type, o['category'], o['role'])] += 1
    summary = {'created_utc': datetime.now(timezone.utc).isoformat(), 'extraction': str(args.extraction),
               'count_distributions': {g: {k: dict(sorted(c.items())) for k, c in sorted(fs.items())}
                                       for g, fs in sorted(report.items())},
               'occurrence_totals': [{'variant': v, 'doc_type': t, 'category': c, 'role': r, 'n': n}
                                     for (v, t, c, r), n in sorted(totals.items())]}
    (run_dir / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    for g, fs in summary['count_distributions'].items():
        print(g)
        for k, c in fs.items():
            print(f'   {k:<22} {c}')
    print(run_dir)


if __name__ == '__main__':
    main()
