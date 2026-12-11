"""Save reviewed research rules as immutable, content-versioned reference rows."""
import hashlib
import json
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb
from create_database import connect, inspect_database, migrate_database

HERE = Path(__file__).resolve().parent


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def research_rules():
    pii_path = HERE / 'sources/pii_rules.json'
    license_path = HERE / 'sources/license_rules.json'
    pii = json.loads(pii_path.read_text())
    licenses = json.loads(license_path.read_text())
    licenses.get('sources', {}).get('official_priority_checks', {}).pop('OR', None)
    licenses.get('sources', {}).get('official_priority_checks', {}).pop('WV', None)
    rows = []
    for rule in pii:
        parameters = dict(rule['parameters'])
        parameters['research_notes'] = rule.get('notes', '')
        parameters['source_artifact'] = str(pii_path.relative_to(HERE))
        rows.append(dict(rule, parameters=parameters))
    for rule in licenses['rules']:
        jurisdiction = rule['jurisdiction']
        if jurisdiction in {'OR', 'WV'}:
            continue
        passport = jurisdiction == 'US-PASSPORT'
        pattern = rule.get('baseline_pattern')
        if pattern is not None:
            re.compile(pattern)
        sources = rule.get('source_urls', [])
        if isinstance(sources, str):
            sources = [sources]
        # The preserved uploaded artifact is the fallback source, never an invented URL.
        rows.append({
            'field_name': 'passport_number' if passport else 'dl_number',
            'jurisdiction': 'US' if passport else jurisdiction,
            'parameters': {**rule, 'source_artifact': str(license_path.relative_to(HERE)),
                           'source_catalog': licenses.get('sources', {})},
            'verification_status': rule['verification_status'],
            'source_url': sources[0] if sources else license_path.as_uri(),
        })
    return rows


def main():
    rules = research_rules()
    allowed = {'verified_external', 'synthetic_design', 'pending_verification'}
    identities = [(r['field_name'], r['jurisdiction']) for r in rules]
    if len(identities) != len(set(identities)):
        raise ValueError('Duplicate field/jurisdiction research rule')
    for rule in rules:
        if rule['verification_status'] not in allowed:
            raise ValueError('Invalid verification status')
        if rule['verification_status'] == 'verified_external' and not rule['source_url']:
            raise ValueError('Verified rules require a source')
    migrate_database()
    manifest = []
    with connect('capstone') as db:
        db.execute('SET ROLE capstone_owner')
        for rule in rules:
            payload = {key: rule.get(key) for key in ('field_name', 'jurisdiction', 'parameters',
                       'source_url', 'verification_status')}
            digest = hashlib.sha256(canonical(payload).encode()).hexdigest()
            rule_id = uuid5(NAMESPACE_URL, 'capstone/generation-rule/' + digest)
            version = 'research-' + digest
            values = (rule_id, rule['field_name'], rule['jurisdiction'], version,
                      Jsonb(rule['parameters']), rule['source_url'], rule['verification_status'])
            db.execute('INSERT INTO reference.format_rules VALUES (%s,%s,%s,%s,%s,%s,%s) '
                       'ON CONFLICT (rule_id) DO NOTHING', values)
            stored = db.execute('SELECT field_name,jurisdiction,parameters,source_url,verification_status '
                                'FROM reference.format_rules WHERE rule_id=%s', [rule_id]).fetchone()
            expected = tuple(payload[k] for k in ('field_name','jurisdiction','parameters','source_url','verification_status'))
            if stored != expected:
                raise ValueError('Existing rule differs from immutable source content')
            manifest.append({'field_name': rule['field_name'], 'jurisdiction': rule['jurisdiction'],
                             'rule_id': str(rule_id), 'version': version,
                             'verification_status': rule['verification_status']})
    (HERE / 'sources/generation_rules_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'saved_rules':len(manifest), 'statuses': {
        status:sum(r['verification_status'] == status for r in rules) for status in sorted(allowed)}}))
    print(inspect_database())


if __name__ == '__main__':
    main()
