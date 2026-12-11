"""Generate, validate, freeze, and export a reproducible clean adult pilot."""
import csv
from datetime import date
import hashlib
import html
import json
from pathlib import Path
import platform
from random import Random
import re
from uuid import NAMESPACE_URL, uuid5

from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from create_database import connect, migrate_database, inspect_database
from generation_logic import (generate_date_of_birth, generate_passport_dates,
    generate_passport_number, generate_ssn, generate_from_pattern,
    generate_bank_account_number, generate_medical_record_number,
    generate_health_insurance_member_id, generate_street_number,
    make_username, documentation_ipv4, luhn_valid, dob_bounds, add_years)
from generation_settings import DEFAULT_SETTINGS, load_generation_settings, PhoneSettings, generate_phone_for_state

HERE = Path(__file__).resolve().parent
VERSION = 'adult-pilot-1'


def serialize(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(serialize(value).encode()).hexdigest()


def save_rule(db, field, parameters, source=None):
    content = {'field': field, 'parameters': parameters, 'source': source}
    checksum = digest(content)
    key = uuid5(NAMESPACE_URL, 'capstone/pilot-rule/' + checksum)
    db.execute("INSERT INTO reference.format_rules VALUES (%s,%s,'US',%s,%s,%s,'synthetic_design') "
               'ON CONFLICT (rule_id) DO NOTHING',
               [key, field, VERSION + '-' + checksum, Jsonb(parameters), source])
    return str(key)


def card_number(brand, rng):
    if brand == 'visa':
        prefix, length = '4', 16
    elif brand == 'mastercard':
        prefix = str(rng.randint(51,55)) if rng.randrange(2) == 0 else str(rng.randint(2221,2720))
        length = 16
    elif brand == 'amex':
        prefix, length = rng.choice(['34','37']), 15
    elif brand == 'discover':
        prefix, length = rng.choice(['6011','644','645','646','647','648','649','65']), 16
    else:
        raise ValueError('Unknown card brand')
    body = prefix + generate_from_pattern(f'[0-9]{{{length-len(prefix)-1}}}', rng)
    return next(body + str(check) for check in range(10) if luhn_valid(body + str(check)))


def validate_people(people, reference, area_codes, license_rules, probability):
    low, high = dob_bounds(reference)
    states = {code: state for state, codes in area_codes.items() for code in codes}
    unique = set()
    for p in people:
        assert low <= p['date_of_birth'] <= high
        assert p['dl_state'] == p['_state'] and p['_state'] not in {'OR','WV'}
        assert re.fullmatch(license_rules[p['dl_state']]['parameters']['baseline_pattern'], p['dl_number'])
        assert re.fullmatch('[A-Z][0-9]{8}', p['passport_number'])
        assert add_years(p['date_of_birth'],18) <= p['passport_issue_date'] <= reference < p['passport_exp_date']
        assert p['passport_exp_date'] == add_years(p['passport_issue_date'],10)
        assert luhn_valid(p['credit_card_number'])
        assert len(p['credit_card_cvv']) == (4 if p['credit_card_type'] == 'amex' else 3)
        match = states[p['full_phone_number'][:3]] == p['_state']
        assert match == p['_phone']['same_state']
        if probability in (0,1):
            assert match == bool(probability)
        for field, issuer in [('social_security_number',''), ('passport_number',''),
                              ('dl_number',p['dl_state']), ('bank_account_number',p['bank_id']),
                              ('medical_record_number',p['medical_provider_id']),
                              ('health_insurance_member_id',p['health_insurance_company_id'])]:
            key = (field, issuer, p[field])
            if key in unique:
                raise ValueError(f'Duplicate {field}; use another seed or revise uniqueness strategy')
            unique.add(key)


def export_batch(batch_id, output):
    output.mkdir(parents=True, exist_ok=True)
    with connect('capstone', row_factory=dict_row) as db:
        batch = db.execute('SELECT * FROM truth.generation_batches WHERE batch_id=%s', [batch_id]).fetchone()
        records = db.execute('''SELECT p.*, a.state_code AS area_code_state,
            (a.state_code=p.state) AS phone_same_state,
            date_part('year',age(b.reference_date,p.date_of_birth))::int AS age,
            m.display_name AS medical_provider
            FROM truth.people_export p JOIN truth.generation_batches b USING (batch_id)
            JOIN reference.area_codes a USING (area_code)
            JOIN reference.issuers m ON m.issuer_id=p.medical_provider_id
            WHERE p.batch_id=%s ORDER BY p.person_id''', [batch_id]).fetchall()
        if not batch['frozen_at'] or len(records) != batch['settings']['config']['generation']['entries']:
            raise ValueError('Incomplete batch cannot be exported')
    # Export identifier columns as canonical strings; JSON retains their types.
    (output / 'people.json').write_text(json.dumps(records, indent=2, ensure_ascii=False, default=str) + '\n')
    with (output / 'people.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    with (output / 'people.csv').open(newline='') as stream:
        exported = list(csv.DictReader(stream))
    for source, saved in zip(records, exported, strict=True):
        for field in ['full_phone_number','zip_code','social_security_number','bank_account_number','credit_card_number','credit_card_cvv']:
            assert source[field] == saved[field], field
    summary = {'entries':len(records),'reference_date':str(batch['reference_date']),
               'age_min':min(r['age'] for r in records),'age_max':max(r['age'] for r in records),
               'same_state_phones':sum(r['phone_same_state'] for r in records),
               'states_represented':len({r['state'] for r in records}),
               'batch_id':str(batch_id),'frozen':True,'document_variations_applied':0}
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    (output / 'batch.json').write_text(json.dumps(batch, indent=2, ensure_ascii=False, default=str) + '\n')
    # A local inspection page avoids spreadsheet type inference on leading zeros.
    cards = []
    fields = [('Age','age'),('Birth date','date_of_birth'),('Address','full_address'),
              ('Phone','full_phone_number'),('Phone state','area_code_state'),
              ('SSN','social_security_number'),('License state','dl_state'),('License','dl_number'),
              ('Passport','passport_number'),('Passport issued','passport_issue_date'),('Passport expires','passport_exp_date'),
              ('Bank','bank_name'),('Account','bank_account_number'),('Card brand','credit_card_type'),
              ('Card','credit_card_number'),('Card expires','credit_card_exp_date'),('CVV','credit_card_cvv'),
              ('Provider','medical_provider'),('Medical record','medical_record_number'),
              ('Insurer','health_insurance_company'),('Member ID','health_insurance_member_id'),
              ('Username','username'),('IPv4','ip_address')]
    for n, record in enumerate(records,1):
        body = ''.join(f'<dt>{label}</dt><dd>{html.escape(str(record[key]))}</dd>' for label,key in fields)
        cards.append(f'<article><h2>{n}. {html.escape(record["full_name"])}</h2><dl>{body}</dl></article>')
    (output / 'preview.html').write_text('''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Synthetic adult pilot</title>
<style>body{font:16px system-ui;margin:32px;background:#f5f6f8;color:#152238}h1{margin-bottom:8px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(350px,1fr));gap:20px}article{background:white;padding:24px;border:1px solid #dce1e8;border-radius:10px}h2{font-size:19px}dl{display:grid;grid-template-columns:115px 1fr;gap:8px;font-size:13px}dt{color:#526275}dd{margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}input{padding:12px;width:min(90%,450px);margin:20px 0}p{color:#526275}</style>
<h1>100 synthetic adult profiles</h1><p>Clean pilot • fictional people and issuers • reference date '''
        + summary['reference_date'] + '</p><p>' + str(summary['same_state_phones']) +
        ' of ' + str(summary['entries']) + ' phones match the person’s state. Ages ' +
        str(summary['age_min']) + '–' + str(summary['age_max']) + '.</p>' +
        '<input aria-label="Filter profiles" placeholder="Search names, states, or any value" oninput="document.querySelectorAll(\'article\').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(this.value.toLowerCase()))"><main>'
        + ''.join(cards) + '</main></html>')
    return summary


def main():
    settings = load_generation_settings()
    generation = settings['generation']
    count, seed, reference = generation['entries'], generation['seed'], generation['reference_date']
    rng = Random(seed)
    phone_settings = PhoneSettings(**settings['phone'])
    manifest = json.loads((HERE / 'sources/generation_rules_manifest.json').read_text())
    migrate_database()
    with connect('capstone', row_factory=dict_row) as db:
        db.execute('SET ROLE capstone_owner')
        snapshots = {}
        for table in ['boy_names','girl_names','last_names','street_names','street_suffixes','locations','area_codes']:
            snapshots[table] = db.execute(sql.SQL('SELECT * FROM reference.{} ORDER BY 1').format(sql.Identifier(table))).fetchall()
        rules = [db.execute('SELECT * FROM reference.format_rules WHERE rule_id=%s', [r['rule_id']]).fetchone() for r in manifest]
        by_field = {r['field_name']:r for r in rules if r['field_name'] != 'dl_number'}
        license_rules = {r['jurisdiction']:r for r in rules if r['field_name']=='dl_number' and r['parameters']['baseline_pattern']}
        areas = {}
        for a in snapshots['area_codes']:
            areas.setdefault(a['state_code'],[]).append(a['area_code'])
        locations = {}
        for loc in snapshots['locations']:
            if loc['state_code'] in license_rules and loc['state_code'] in areas:
                locations.setdefault(loc['state_code'],[]).append(loc)
        eligible = sorted(locations)
        code_hashes = {name:hashlib.sha256((HERE/name).read_bytes()).hexdigest() for name in
                       ['generate_people.py','generation_logic.py','generation_settings.py']}
        identity = {'config':json.loads(serialize(settings)), 'source_hash':digest(snapshots),
                    'rule_manifest_hash':digest(manifest), 'generator':VERSION,'code_hashes':code_hashes}
        batch_id = uuid5(NAMESPACE_URL, 'capstone/batch/' + digest(identity))
        output = HERE.parent / 'output' / ('pilot_' + str(batch_id)[:8])
        existing = db.execute('SELECT frozen_at FROM truth.generation_batches WHERE batch_id=%s',[batch_id]).fetchone()
        if existing:
            if not existing['frozen_at']:
                raise ValueError('Matching batch exists but is not frozen')
        else:
            custom = {}
            for field, table in [('first_name','boy_names'),('last_name','last_names'),
                                 ('street_name','street_names'),('street_suffix','street_suffixes')]:
                source_tables = ['boy_names','girl_names'] if field=='first_name' else [table]
                custom[field] = save_rule(db,field,{'tables':source_tables,'snapshot_hash':digest({t:snapshots[t] for t in source_tables}),
                    'sampling':'uniform source rows; original spelling preserved'},'local supplied lookup tables')
            custom['date_of_birth'] = save_rule(db,'date_of_birth',{'age_min':18,'age_max':80,'sampling':'uniform calendar day','reference_date':str(reference)})
            custom['full_phone_number'] = save_rule(db,'full_phone_number',{'geography':'state_probability',
                'same_state_probability':phone_settings.same_state_probability,'subscriber_range':'5550100-5550199',
                'area_codes_hash':digest(snapshots['area_codes']),'mapping_scope':'state only, from supplied PDF'},'https://nanpa.com/numbering/555-line-numbers')
            issuer_pools = {}
            for field, kind, stem in [('bank_id','bank','Capstone Sample Bank'),('medical_provider_id','medical_provider','Capstone Sample Medical Center'),
                                      ('health_insurance_company_id','health_insurer','Capstone Sample Health Plan')]:
                issuer_pools[field] = []
                for suffix in ['A','B','C']:
                    issuer = str(uuid5(NAMESPACE_URL, f'capstone/fictional-issuer/{kind}/{suffix}/1'))
                    db.execute('INSERT INTO reference.issuers VALUES (%s,%s,%s,%s,true) ON CONFLICT (issuer_id) DO NOTHING',
                               [issuer,kind,stem+' '+suffix,by_field[field]['rule_id']])
                    issuer_pools[field].append(issuer)
            people, selections = [], []
            for i in range(count):
                state = rng.choice(eligible)
                loc = rng.choice(locations[state])
                gender = rng.choice(['male','female'])
                name = rng.choice(snapshots['boy_names' if gender=='male' else 'girl_names'])
                surname = rng.choice(snapshots['last_names'])
                phone = generate_phone_for_state(state,areas,rng,phone_settings)
                dob = generate_date_of_birth(reference,rng)
                passport_dates = generate_passport_dates(reference,dob,rng)
                brand = rng.choice(['visa','mastercard','amex','discover'])
                expiry = reference.year*12 + reference.month-1 + rng.randint(1,48)
                person = {'person_id':str(uuid5(batch_id,f'person/{i}')), 'batch_id':str(batch_id),
                    'dataset_split':'pilot','first_name':name['name'],'last_name':surname['name'],'gender':gender,
                    'phone_country_code':'1','full_phone_number':phone['full_phone_number'],
                    'street_number':generate_street_number(rng),'street_name':rng.choice(snapshots['street_names'])['name'],
                    'street_suffix':rng.choice(snapshots['street_suffixes'])['suffix'],'unit_number':None,
                    'city_state_zip_id':str(loc['city_state_zip_id']),'date_of_birth':dob,
                    'social_security_number':generate_ssn(rng),'dl_state':state,
                    'dl_number':generate_from_pattern(license_rules[state]['parameters']['baseline_pattern'],rng),
                    'passport_country':'US','passport_number':generate_passport_number(rng),
                    'passport_issue_date':passport_dates.issue_date,'passport_exp_date':passport_dates.expiration_date,
                    'bank_id':rng.choice(issuer_pools['bank_id']),'bank_account_number':generate_bank_account_number(rng,rng.randint(8,17)),
                    'credit_card_number':card_number(brand,rng),'credit_card_type':brand,
                    'credit_card_exp_month':expiry%12+1,'credit_card_exp_year':expiry//12,
                    'credit_card_cvv':generate_from_pattern('[0-9]{4}' if brand=='amex' else '[0-9]{3}',rng),
                    'medical_provider_id':rng.choice(issuer_pools['medical_provider_id']),'medical_record_number':generate_medical_record_number(rng),
                    'health_insurance_company_id':rng.choice(issuer_pools['health_insurance_company_id']),
                    'health_insurance_member_id':generate_health_insurance_member_id(rng),
                    'username':make_username(name['name'],surname['name'],str(i+1)), 'ip_address':documentation_ipv4(rng),
                    '_state':state,'_phone':phone}
                people.append(person)
                selections.append({'person_id':person['person_id'],'name_pool':'boy_names' if gender=='male' else 'girl_names',
                                   'name_id':name['id'],'surname_id':surname['id'],'phone':phone})
            validate_people(people,reference,areas,license_rules,phone_settings.same_state_probability)
            batch_settings = {**identity,'phone_geography_mode':'state_probability','sampling':'uniform eligible state, then uniform ZIP row',
                              'selected_sources':selections,'rules':manifest,'custom_rule_ids':custom,
                              'scope':'48 states + DC; territories omitted until license rules exist',
                              'defaults':{'name_gender_probability':0.5,'unit_number':None,'issuer_selection':'uniform A/B/C',
                                          'card_brand_sampling':'uniform','card_expiry_months':[1,48],'bank_account_lengths':[8,17]}}
            db.execute('INSERT INTO truth.generation_batches (batch_id,reference_date,generation_seed,generator_version,environment_versions,settings) VALUES (%s,%s,%s,%s,%s,%s)',
                       [batch_id,reference,seed,VERSION,Jsonb({'python':platform.python_version(),'postgres':db.execute('SHOW server_version').fetchone()['server_version']}),Jsonb(batch_settings)])
            fields = ['first_name','last_name','full_phone_number','date_of_birth','social_security_number','dl_number','passport_number',
                      'bank_account_number','credit_card_number','medical_record_number','health_insurance_member_id','username','ip_address']
            for person in people:
                clean = {k:v for k,v in person.items() if not k.startswith('_')}
                db.execute(sql.SQL('INSERT INTO truth.people ({}) VALUES ({})').format(
                    sql.SQL(',').join(map(sql.Identifier,clean)),sql.SQL(',').join(sql.Placeholder() for _ in clean)),list(clean.values()))
                for field in fields:
                    rule_id = license_rules[person['dl_state']]['rule_id'] if field=='dl_number' else custom.get(field) or by_field[field]['rule_id']
                    validation = 'reserved_test' if field in {'full_phone_number','ip_address'} else 'format_valid_synthetic'
                    db.execute('INSERT INTO truth.value_provenance VALUES (%s,%s,%s,NULL,%s)',[person['person_id'],field,rule_id,validation])
            db.execute('UPDATE truth.generation_batches SET frozen_at=current_timestamp WHERE batch_id=%s',[batch_id])
    output.mkdir(parents=True,exist_ok=True)
    (output/'generation.toml').write_bytes(DEFAULT_SETTINGS.read_bytes())
    (output/'lookup_snapshot.json').write_text(json.dumps(snapshots,ensure_ascii=False,default=str)+'\n')
    print(json.dumps(export_batch(batch_id,output),indent=2))
    print('Output:',output)
    print(inspect_database())


if __name__ == '__main__':
    main()
