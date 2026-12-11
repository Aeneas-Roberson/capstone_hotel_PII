"""Build a validated, reproducible 100k adult corpus with bulk PostgreSQL loading."""
import argparse
import csv
from collections import Counter
from datetime import date
import hashlib
import html
import json
from pathlib import Path
import platform
from random import Random
import re
import shutil
import time
from uuid import NAMESPACE_URL,uuid5

from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from create_database import connect,migrate_database,inspect_database
from generate_people import save_rule,card_number,serialize,digest
from generation_logic import (generate_date_of_birth,generate_passport_dates,generate_passport_number,
    generate_ssn,generate_from_pattern,generate_bank_account_number,generate_street_number,documentation_ipv4,luhn_valid,dob_bounds)
from generation_settings import DEFAULT_SETTINGS,load_generation_settings,PhoneSettings,generate_phone_for_state
from population_logic import clean_case,jurisdiction_sequence,varied_identifier,varied_username,check_probability_counts

HERE=Path(__file__).resolve().parent
VERSION='adult-corpus-2'
PROVENANCE_FIELDS=['first_name','last_name','full_phone_number','date_of_birth','social_security_number','dl_number',
                   'passport_number','bank_account_number','credit_card_number','medical_record_number',
                   'health_insurance_member_id','username','ip_address','street_name','street_suffix']


def unique_value(seen,key,make,limit=1000):
    for _ in range(limit):
        value=make()
        text=value[0] if isinstance(value,tuple) else value
        token=(key,text)
        if token not in seen:
            seen.add(token)
            return value
    raise ValueError(f'Exhausted generation attempts for {key}; enlarge the eligible pool')


def validate_row(p,reference,license_rules,areas,probability,metadata,config):
    low,high=dob_bounds(reference)
    if not low<=p['date_of_birth']<=high: raise ValueError('Age outside18..80')
    if not re.fullmatch(license_rules[p['dl_state']]['parameters']['baseline_pattern'],p['dl_number']): raise ValueError('DL shape')
    if not re.fullmatch('[A-Z][0-9]{8}',p['passport_number']): raise ValueError('Passport shape')
    if not p['passport_issue_date']<=reference<p['passport_exp_date']: raise ValueError('Passport dates')
    if not luhn_valid(p['credit_card_number']): raise ValueError('Card checksum')
    if p['dl_state'] not in areas or p['dl_state'] in {'OR','WV'}: raise ValueError('Excluded geography')
    match=p['full_phone_number'][:3] in areas[p['dl_state']]
    if match!=metadata['phone']['same_state'] or (probability in (0,1) and match!=bool(probability)):
        raise ValueError('Phone policy mismatch')
    for field,key in [('medical_record_number','medical_records'),('health_insurance_member_id','insurance_members')]:
        if not any(re.fullmatch(pattern,p[field]) for pattern in config[key]['patterns']): raise ValueError(field+' pattern mismatch')
    if not re.fullmatch('[A-Za-z0-9_.]{6,24}',p['username']): raise ValueError('Username shape')


def export_corpus(batch_id,out):
    counts=Counter(); genders=Counter();brands=Counter();age_counts=Counter()
    preview=[]; rows_count=0;units=matches=0
    with connect('capstone',row_factory=dict_row) as db:
        batch=db.execute('SELECT reference_date,frozen_at,settings FROM truth.generation_batches WHERE batch_id=%s',[batch_id]).fetchone()
        if not batch or not batch['frozen_at']: raise ValueError('Cannot export an unfrozen corpus')
        with db.cursor(name='export_corpus',row_factory=dict_row) as cur:
            cur.itersize=5000
            cur.execute('''SELECT p.*,a.state_code AS area_code_state,(a.state_code=p.state) AS phone_same_state,
                date_part('year',age(%s,p.date_of_birth))::int AS age,m.display_name AS medical_provider
                FROM truth.people_export p JOIN reference.area_codes a USING(area_code)
                JOIN reference.issuers m ON m.issuer_id=p.medical_provider_id WHERE p.batch_id=%s ORDER BY p.person_id''',
                [batch['reference_date'],batch_id])
            with (out/'people.csv').open('w',newline='') as csvfile,(out/'people.jsonl').open('w') as jsonfile:
                writer=None
                for p in cur:
                    if writer is None:
                        writer=csv.DictWriter(csvfile,fieldnames=list(p));writer.writeheader()
                    writer.writerow(p);jsonfile.write(serialize(p)+'\n')
                    rows_count+=1;counts[p['state']]+=1;genders[p['gender']]+=1;brands[p['credit_card_type']]+=1;age_counts[p['age']]+=1
                    units+=p['unit_number'] is not None;matches+=p['phone_same_state']
                    if len(preview)<100:preview.append(p)
    summary={'batch_id':str(batch_id),'entries':rows_count,'frozen':True,'reference_date':str(batch['reference_date']),
        'ages':{'minimum':min(age_counts),'maximum':max(age_counts)},'state_counts':dict(sorted(counts.items())),
        'gender_counts':dict(genders),'card_brand_counts':dict(brands),'with_units':units,'same_state_phones':matches,
        'seed':batch['settings']['config']['generation']['seed'],'dataset_split':'evaluation','preview_entries':len(preview)}
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    (out/'preview_people.json').write_text(json.dumps(preview,indent=2,ensure_ascii=False,default=str)+'\n')
    cards=[]
    labels=[('Age','age'),('DOB','date_of_birth'),('Address','full_address'),('Phone','full_phone_number'),
            ('SSN','social_security_number'),('License state','dl_state'),('License','dl_number'),('Passport','passport_number'),
            ('Passport issued','passport_issue_date'),('Passport expires','passport_exp_date'),('Bank','bank_name'),
            ('Account','bank_account_number'),('Card brand','credit_card_type'),('Card','credit_card_number'),
            ('Card expires','credit_card_exp_date'),('CVV','credit_card_cvv'),('Provider','medical_provider'),
            ('MRN','medical_record_number'),('Insurer','health_insurance_company'),('Member ID','health_insurance_member_id'),
            ('Username','username'),('IPv4','ip_address')]
    for p in preview:
        cards.append('<article><h2>'+html.escape(p['full_name'])+'</h2><dl>'+''.join('<dt>'+label+'</dt><dd>'+html.escape(str(p[key]))+'</dd>' for label,key in labels)+'</dl></article>')
    markup='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Clean synthetic adults</title><style>body{font:16px system-ui;margin:32px;background:#f5f6f8;color:#152238}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:18px}article{background:white;padding:22px;border:1px solid #d9e0ea;border-radius:10px}h2{font-size:19px}dl{display:grid;grid-template-columns:110px 1fr;gap:7px;font-size:13px}dt{color:#526275}dd{margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}input{padding:12px;width:400px;max-width:90%;margin:20px 0}</style>'''
    markup+=f'<h1>{rows_count:,} clean synthetic adults</h1><p>First100 profiles for inspection • Ages {min(age_counts)}–{max(age_counts)} • {len(counts)} included jurisdictions</p><p>Fictional profiles and issuers. State-level phone matching: {matches:,}/{rows_count:,}. Units: {units:,}.</p>'
    markup+='<input aria-label="Filter preview" placeholder="Search the100 preview profiles" oninput="document.querySelectorAll(\'article\').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(this.value.toLowerCase()))"><main>'+''.join(cards)+'</main></html>'
    (out/'preview.html').write_text(markup)
    # Typed JSONL and CSV must reproduce exactly the same string identifiers.
    with (out/'people.csv').open(newline='') as c,(out/'people.jsonl').open() as j:
        checked=0
        for x,line in zip(csv.DictReader(c),j,strict=True):
            y=json.loads(line)
            for field in ['full_phone_number','zip_code','social_security_number','bank_account_number','credit_card_number','credit_card_cvv']:
                if x[field]!=y[field]:raise ValueError('Export changed '+field)
            checked+=1
        if checked!=rows_count:raise ValueError('Export row count')
    return summary


def build(dry_run=False):
    settings=load_generation_settings();cfg=settings['population'];gen=settings['generation']
    count,seed,reference=gen['entries'],gen['seed'],gen['reference_date']
    rng=Random(seed);phone_config=PhoneSettings(**settings['phone'])
    manifest=json.loads((HERE/'sources/generation_rules_manifest.json').read_text())
    migrate_database()
    with connect('capstone',row_factory=dict_row) as db:
        sources={table:db.execute(sql.SQL('SELECT * FROM reference.{} ORDER BY 1').format(sql.Identifier(table))).fetchall()
                 for table in ['boy_names','girl_names','last_names','street_names','street_suffixes','locations','area_codes']}
        rules=[db.execute('SELECT * FROM reference.format_rules WHERE rule_id=%s',[m['rule_id']]).fetchone() for m in manifest]
    by_field={r['field_name']:r for r in rules if r['field_name']!='dl_number'}
    license_rules={r['jurisdiction']:r for r in rules if r['field_name']=='dl_number' and r['parameters']['baseline_pattern']}
    areas={}
    for row in sources['area_codes']:areas.setdefault(row['state_code'],[]).append(row['area_code'])
    locations={}
    for row in sources['locations']:
        if row['state_code'] in areas and row['state_code'] in license_rules:locations.setdefault(row['state_code'],[]).append(row)
    source_files=['build_corpus.py','generate_people.py','generation_logic.py','population_logic.py','generation_settings.py']
    identity={'config':json.loads(serialize(settings)),'source_hash':digest(sources),'rule_manifest_hash':digest(manifest),
              'generator':VERSION,'code_hashes':{name:hashlib.sha256((HERE/name).read_bytes()).hexdigest() for name in source_files}}
    batch_id=uuid5(NAMESPACE_URL,'capstone/main-corpus/'+digest(identity))
    out=HERE.parent/'output'/('corpus_'+str(batch_id)[:8]);out.mkdir(parents=True,exist_ok=True)
    with connect('capstone',row_factory=dict_row) as db:
        existing=db.execute('SELECT frozen_at FROM truth.generation_batches WHERE batch_id=%s',[batch_id]).fetchone()
    if existing:
        if not existing['frozen_at']:raise ValueError('Existing matching batch is incomplete')
        print(json.dumps(export_corpus(batch_id,out),indent=2),flush=True)
        return batch_id,out
    issuers={};issuer_rows=[]
    for field,kind,key in [('bank_id','bank','banks'),('medical_provider_id','medical_provider','medical_providers'),('health_insurance_company_id','health_insurer','health_insurers')]:
        issuers[field]=[]
        for name in cfg['issuers'][key]:
            issuer=str(uuid5(NAMESPACE_URL,'capstone/fictional-issuer-v2/'+kind+'/'+name))
            issuers[field].append(issuer);issuer_rows.append((issuer,kind,name,by_field[field]['rule_id'],True))
    sequence=jurisdiction_sequence(locations,count,cfg,rng)
    people=[];seen=set();pattern_counts=Counter();username_counts=Counter();unit_count=0
    low,high=dob_bounds(reference)
    with (out/'selected_sources.jsonl').open('w') as selection_file:
        for i,state in enumerate(sequence):
            loc=rng.choice(locations[state]);gender='female' if rng.random()<cfg['female_name_probability'] else 'male'
            pool='girl_names' if gender=='female' else 'boy_names'
            name=rng.choice(sources[pool]);surname=rng.choice(sources['last_names'])
            first=clean_case(name['name'],cfg['name_case'],cfg['name_overrides']);last=clean_case(surname['name'],cfg['name_case'],cfg['name_overrides'])
            phone=generate_phone_for_state(state,areas,rng,phone_config);dob=generate_date_of_birth(reference,rng);pd=generate_passport_dates(reference,dob,rng)
            bank=rng.choice(issuers['bank_id']);provider=rng.choice(issuers['medical_provider_id']);insurer=rng.choice(issuers['health_insurance_company_id'])
            mrn,mrn_pattern=unique_value(seen,('mrn',provider),lambda:varied_identifier(cfg['medical_records'],rng))
            member,member_pattern=unique_value(seen,('member',insurer),lambda:varied_identifier(cfg['insurance_members'],rng))
            username_style=rng.choices(cfg['usernames']['styles'],cfg['usernames']['weights'],k=1)[0]
            username,_=unique_value(seen,'username',lambda:varied_username(first,last,cfg['usernames'],rng,style=username_style))
            def address():
                street=rng.choice(sources['street_names']);suffix=rng.choice(sources['street_suffixes']);number=generate_street_number(rng)
                unit_pattern=rng.choices(cfg['unit_patterns'],cfg['unit_pattern_weights'],k=1)[0] if rng.random()<cfg['unit_probability'] else None
                unit=generate_from_pattern(unit_pattern,rng) if unit_pattern else None
                # Return the complete address string first for collision handling.
                key=serialize([str(loc['city_state_zip_id']),number,street['name'],suffix['suffix'],unit])
                return key,(street,suffix,number,unit,unit_pattern)
            _,(street,suffix,number,unit,unit_pattern)=unique_value(seen,'address',address)
            brand=rng.choices(cfg['finance']['brands'],cfg['finance']['brand_weights'],k=1)[0]
            exp=reference.year*12+reference.month-1+rng.randint(cfg['finance']['expiry_min_months'],cfg['finance']['expiry_max_months'])
            p={'person_id':str(uuid5(batch_id,f'person/{i}')),'batch_id':str(batch_id),'dataset_split':'evaluation',
               'first_name':first,'last_name':last,'gender':gender,'phone_country_code':'1','full_phone_number':phone['full_phone_number'],
               'street_number':number,'street_name':clean_case(street['name'],cfg['street_case']),
               'street_suffix':clean_case(suffix['suffix'],cfg['street_case']),'unit_number':unit,
               'city_state_zip_id':str(loc['city_state_zip_id']),'date_of_birth':dob,
               'social_security_number':unique_value(seen,'ssn',lambda:generate_ssn(rng)),'dl_state':state,
               'dl_number':unique_value(seen,('dl',state),lambda:generate_from_pattern(license_rules[state]['parameters']['baseline_pattern'],rng)),
               'passport_country':'US','passport_number':unique_value(seen,'passport',lambda:generate_passport_number(rng)),
               'passport_issue_date':pd.issue_date,'passport_exp_date':pd.expiration_date,'bank_id':bank,
               'bank_account_number':unique_value(seen,('account',bank),lambda:generate_bank_account_number(rng,rng.randint(cfg['finance']['account_min_digits'],cfg['finance']['account_max_digits']))),
               'credit_card_number':unique_value(seen,'card',lambda:card_number(brand,rng)),'credit_card_type':brand,
               'credit_card_exp_month':exp%12+1,'credit_card_exp_year':exp//12,
               'credit_card_cvv':generate_from_pattern('[0-9]{4}' if brand=='amex' else '[0-9]{3}',rng),
               'medical_provider_id':provider,'medical_record_number':mrn,'health_insurance_company_id':insurer,
               'health_insurance_member_id':member,'username':username,'ip_address':documentation_ipv4(rng)}
            metadata={'person_id':p['person_id'],'name_pool':pool,'name_id':name['id'],'surname_id':surname['id'],
                      'street_name_id':street['id'],'street_suffix_id':suffix['id'],'city_state_zip_id':p['city_state_zip_id'],
                      'phone':phone,'mrn_pattern':mrn_pattern,'member_pattern':member_pattern,'username_style':username_style,'unit_pattern':unit_pattern}
            validate_row(p,reference,license_rules,areas,phone_config.same_state_probability,metadata,cfg)
            people.append(p);selection_file.write(serialize(metadata)+'\n')
            pattern_counts['mrn:'+mrn_pattern]+=1;pattern_counts['member:'+member_pattern]+=1;username_counts[username_style]+=1;unit_count+=unit is not None
            if (i+1)%10000==0:print(f'Generated and checked {i+1:,}/{count:,} adults',flush=True)
    check_probability_counts(username_counts,cfg['usernames']['styles'],cfg['usernames']['weights'],count)
    for prefix,key in [('mrn:','medical_records'),('member:','insurance_members')]:
        check_probability_counts({k[len(prefix):]:v for k,v in pattern_counts.items() if k.startswith(prefix)},
                                 cfg[key]['patterns'],cfg[key]['weights'],count)
    check_probability_counts({True:unit_count,False:count-unit_count},[True,False],
                             [cfg['unit_probability'],1-cfg['unit_probability']],count)
    female_count=sum(p['gender']=='female' for p in people)
    check_probability_counts({True:female_count,False:count-female_count},[True,False],
                             [cfg['female_name_probability'],1-cfg['female_name_probability']],count)
    print('Configured population distributions passed preflight checks',flush=True)
    (out/'generation.toml').write_bytes(DEFAULT_SETTINGS.read_bytes())
    (out/'lookup_snapshot.json').write_text(serialize(sources)+'\n')
    (out/'rules_snapshot.json').write_text(serialize(rules)+'\n')
    (out/'generator_source').mkdir(exist_ok=True)
    for name in source_files:shutil.copy2(HERE/name,out/'generator_source'/name)
    stats={'patterns':dict(pattern_counts),'username_styles':dict(username_counts),'units':unit_count}
    (out/'generation_statistics.json').write_text(json.dumps(stats,indent=2)+'\n')
    if dry_run:
        print('Dry run passed:',count,'records; no people written');return batch_id,out
    with connect('capstone',row_factory=dict_row) as db:
        db.execute('SET ROLE capstone_owner')
        db.execute("SET LOCAL lock_timeout='30s'")
        # Serialize matching corpus creation and prevent duplicate concurrent inserts.
        db.execute('SELECT pg_advisory_xact_lock(%s)',[int.from_bytes(batch_id.bytes[:8],'big',signed=True)])
        if db.execute('SELECT1 FROM truth.generation_batches WHERE batch_id=%s'.replace('SELECT1','SELECT 1'),[batch_id]).fetchone():raise ValueError('Corpus was created concurrently; rerun to export it')
        custom={}
        for field,tables,mode in [('first_name',['boy_names','girl_names'],'name_case'),('last_name',['last_names'],'name_case'),('street_name',['street_names'],'street_case'),('street_suffix',['street_suffixes'],'street_case')]:
            custom[field]=save_rule(db,field,{'tables':tables,'snapshot_hash':digest({t:sources[t] for t in tables}),
                'clean_case':cfg[mode],'name_overrides':cfg['name_overrides'] if mode=='name_case' else {},'population':VERSION},'local supplied lookup tables')
        for field,params in [('date_of_birth',{'min_age':18,'max_age':80,'sampling':'uniform calendar day','reference_date':str(reference)}),
             ('medical_record_number',cfg['medical_records']),('health_insurance_member_id',cfg['insurance_members']),('username',cfg['usernames']),
             ('unit_number',{'probability':cfg['unit_probability'],'patterns':cfg['unit_patterns'],'weights':cfg['unit_pattern_weights']}),
             ('full_phone_number',{'scope':'state_probability','same_state_probability':phone_config.same_state_probability,'subscriber_range':'5550100-5550199','area_codes_hash':digest(sources['area_codes']),'phone_duplicates':'allowed; limited reserved space'})]:
            custom[field]=save_rule(db,field,params)
        for issuer in issuer_rows:db.execute('INSERT INTO reference.issuers VALUES (%s,%s,%s,%s,%s) ON CONFLICT (issuer_id) DO NOTHING',issuer)
        batch_settings={**identity,'dataset_role':'main','phone_geography_mode':'state_probability','rules':manifest,'custom_rule_ids':custom,
                        'selected_sources_sha256':hashlib.sha256((out/'selected_sources.jsonl').read_bytes()).hexdigest(),
                        'artifact_directory':str(out),'scope':'48 states plus DC; supplied territories omitted without license rules',
                        'generation_statistics':stats,'corpus_sha256':digest(people)}
        db.execute('INSERT INTO truth.generation_batches (batch_id,reference_date,generation_seed,generator_version,environment_versions,settings) VALUES (%s,%s,%s,%s,%s,%s)',
             [batch_id,reference,seed,VERSION,Jsonb({'python':platform.python_version(),'postgres':db.execute('SHOW server_version').fetchone()['server_version']}),Jsonb(batch_settings)])
        columns=list(people[0]);total=len(people)
        print('Loading validated adults into PostgreSQL...',flush=True)
        with db.cursor() as cur:
            with cur.copy(sql.SQL('COPY truth.people ({}) FROM STDIN').format(sql.SQL(',').join(map(sql.Identifier,columns)))) as copy:
                for i,p in enumerate(people):
                    copy.write_row(tuple(p[c] for c in columns))
                    if (i+1)%10000==0:print(f'Queued {i+1:,}/{total:,} people',flush=True)
        print('People loaded; loading identifier provenance...',flush=True)
        with db.cursor() as cur:
            with cur.copy('COPY truth.value_provenance FROM STDIN') as copy:
                for i,p in enumerate(people):
                    fields=PROVENANCE_FIELDS+(['unit_number'] if p['unit_number'] else [])
                    for field in fields:
                        rule_id=license_rules[p['dl_state']]['rule_id'] if field=='dl_number' else custom.get(field) or by_field[field]['rule_id']
                        copy.write_row((p['person_id'],field,rule_id,None,'reserved_test' if field in {'full_phone_number','ip_address'} else 'format_valid_synthetic'))
                    if (i+1)%10000==0:print(f'Queued provenance for {i+1:,}/{total:,} adults',flush=True)
        print('Provenance loaded; refreshing statistics before freeze checks...',flush=True)
        db.execute('ANALYZE truth.people')
        db.execute('ANALYZE truth.value_provenance')
        db.execute('ANALYZE reference.format_rules')
        print('Running freeze checks...',flush=True)
        db.execute('UPDATE truth.generation_batches SET frozen_at=current_timestamp WHERE batch_id=%s',[batch_id])
        (out/'batch_settings.json').write_text(json.dumps(batch_settings,indent=2)+'\n')
    del people;seen.clear()
    print('Frozen corpus committed; exporting and checking all rows...',flush=True)
    summary=export_corpus(batch_id,out)
    print(json.dumps(summary,indent=2),flush=True)
    print('Output:',out,flush=True)
    print(inspect_database(),flush=True)
    return batch_id,out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args();build(args.dry_run)
