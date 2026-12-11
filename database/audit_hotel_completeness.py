"""Read-only audit of hotel data and its document-generation readiness."""
import getpass
from pathlib import Path
from collections import Counter
from datetime import date
import json,re
import psycopg
from complete_hotel_profiles import plate_matches
from license_plates import RULES, VERSION, generate_profile_plates
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/hotel_universe/completeness'
def main():
 with psycopg.connect(dbname='capstone',user=getpass.getuser(),host=str(ROOT / '.postgres/run'),port=55436,options='-c default_transaction_read_only=on') as c:
  with c.cursor() as q:
   q.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name")
   tables=[r[0] for r in q.fetchall()]
   q.execute('SELECT row_to_json(h) FROM public.hotel_universe h ORDER BY person_id'); rows=[r[0] for r in q.fetchall()]
   q.execute('SELECT room_number,room_type_code,room_type_name FROM public.hotel_rooms ORDER BY room_number');rooms=q.fetchall()
   q.execute('SELECT rate_code,nightly_room_rate FROM public.hotel_rate_codes ORDER BY rate_code');rates=q.fetchall()
   q.execute('SELECT make,model FROM public.hotel_vehicle_models');vehicles=set(q.fetchall())
   q.execute("SELECT column_name,is_nullable,data_type FROM information_schema.columns WHERE table_schema='public' AND table_name='hotel_universe' ORDER BY ordinal_position");columns=q.fetchall()
   q.execute("SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='public.hotel_universe'::regclass"); constraints=q.fetchall()
   q.execute("SELECT count(*) FROM truth.people WHERE batch_id='8194e549-6215-539c-a96e-2a8cd89831c8'");corpus=q.fetchone()[0]
   q.execute("SELECT count(*) FROM public.hotel_universe h LEFT JOIN truth.people p USING(person_id) WHERE p.person_id IS NULL OR h.batch_id<>p.batch_id");orphans=q.fetchone()[0]
   q.execute("SELECT count(*) FROM public.hotel_universe h JOIN truth.people_export p USING(person_id) WHERE EXISTS (SELECT 1 FROM jsonb_each(to_jsonb(h)) e(k,v) WHERE to_jsonb(p) ? k AND k NOT IN ('passport_issue_date','passport_exp_date','full_phone_number') AND to_jsonb(p)->k IS DISTINCT FROM v)");mismatches=q.fetchone()[0]
 required=['person_id','batch_id','first_name','last_name','phone_country_code','full_phone_number','street_number','street_name','street_suffix','city','state','zip_code','email','passport_country','passport_number','passport_issue_date','passport_exp_date','credit_card_type','has_car','is_loyalty_member']
 missing={k:sum(x[k] is None or isinstance(x[k],str) and not x[k].strip() for x in rows) for k in required}
 cars=[x for x in rows if x['has_car']];members=[x for x in rows if x['is_loyalty_member']]
 def duplicates(k):return sum(v-1 for v in Counter(x[k] for x in rows if x[k] is not None).values() if v>1)
 checks={
 'row_count':len(rows),'column_count':len(columns),'source_main_corpus_count':corpus,'source_orphans':orphans,'source_value_mismatches':mismatches,
 'required_missing':missing,'duplicate_excess':{k:duplicates(k) for k in ['person_id','email','passport_number','loyalty_number','full_phone_number']},
 'duplicate_name_excess':len(rows)-len({(x['first_name'],x['last_name']) for x in rows}),
 'invalid_email':sum(not re.fullmatch(r'[a-z][a-z0-9._-]{0,63}@(?:[a-z0-9-]+\.)+[a-z]{2,}',x['email']) for x in rows),
 'invalid_phone':sum(not re.fullmatch(r'\d{10}',x['full_phone_number']) for x in rows),
 'invalid_zip':sum(not re.fullmatch(r'\d{5}(?:-\d{4})?',x['zip_code']) for x in rows),
 'passport_invalid_order':sum(x['passport_issue_date']>=x['passport_exp_date'] for x in rows),
 'passports_issued_after_2025':sum(x['passport_issue_date']>'2025-12-31' for x in rows),
 'passports_issued_during_2025':sum('2025-01-01'<=x['passport_issue_date']<='2025-12-31' for x in rows),
 'passports_expired_before_2025_end':sum(x['passport_exp_date']<'2025-12-31' for x in rows),
 'passport_issue_range':[min(x['passport_issue_date'] for x in rows),max(x['passport_issue_date'] for x in rows)],
 'has_car_count':len(cars),'car_attribute_missing':sum(any(x[k] is None for k in ['vehicle_make','vehicle_model','license_plate_state','plate_state_source','license_plate_number']) for x in cars),
 'car_lookup_orphans':sum((x['vehicle_make'],x['vehicle_model']) not in vehicles for x in cars),
 'noncar_values_present':sum(any(x[k] is not None for k in ['vehicle_make','vehicle_model','license_plate_state','plate_state_source','license_plate_number']) for x in rows if not x['has_car']),
 'invalid_plate_formats':sum(not plate_matches(x['license_plate_state'],x['license_plate_number']) for x in cars),
 'duplicate_state_plate_pairs':len(cars)-len({(x['license_plate_state'],x['license_plate_number']) for x in cars}),
 'plate_branch_counts':dict(Counter(x['plate_state_source'] for x in cars)),
 'plate_ohio_count':sum(x['license_plate_state']=='OH' for x in cars),
 'plate_state_inconsistent':sum(x['license_plate_state']!=('OH' if x['plate_state_source']=='ohio' else x['state']) for x in cars),
 'loyalty_count':len(members),'tier_counts':dict(Counter(x['loyalty_tier'] for x in members)),
 'member_missing':sum(not x['loyalty_number'] or not x['loyalty_tier'] for x in members),
 'nonmember_values_present':sum(x['loyalty_number'] is not None or x['loyalty_tier'] is not None for x in rows if not x['is_loyalty_member']),
 'unexpected_tiers':sorted({x['loyalty_tier'] for x in members}-{'Club','Silver','Gold','Platinum Elite','Diamond Elite'}),
 'room_count':len(rooms),'room_inventory_matches':{x[0] for x in rooms}==set(list(range(101,111))+list(range(201,237))+list(range(301,339))+list(range(401,418))),
 'room_code_counts':dict(Counter(x[1] for x in rooms)), 'missing_room_descriptions':sum(not x[2] for x in rooms),
 'rate_count':len(rates),'rate_range':[str(min(x[1] for x in rates)),str(max(x[1] for x in rates))], 'nonpositive_rates':sum(x[1]<=0 for x in rates),'vehicle_model_count':len(vehicles),
 'nullable_required_columns':[name for name,nullable,typ in columns if name in required and nullable=='YES'],
 'hotel_tables':[t for t in tables if t.startswith('hotel_')],
 'constraints':constraints,'null_counts':{k:sum(x[k] is None for x in rows) for k in rows[0]},
 }
 export=[json.loads(s) for s in (ROOT/'output/hotel_universe/profiles.jsonl').read_text().splitlines()]
 checks['export_matches_live']=export==rows
 overrides=json.loads((ROOT/'output/hotel_universe/passport_date_overrides.json').read_text())
 by_id={x['person_id']:x for x in rows}
 checks['documented_passport_overrides']=len(overrides)
 checks['passport_override_mismatches']=sum(by_id[x['person_id']]['passport_issue_date']!=x['scenario_issue'] or by_id[x['person_id']]['passport_exp_date']!=x['scenario_expiry'] for x in overrides)
 with psycopg.connect(dbname='capstone',user=getpass.getuser(),host=str(ROOT / '.postgres/run'),port=55436,options='-c default_transaction_read_only=on') as c:
  with c.cursor() as q:
   q.execute('SELECT h.person_id FROM hotel_universe h JOIN truth.people_export p USING(person_id) WHERE h.passport_issue_date IS DISTINCT FROM p.passport_issue_date OR h.passport_exp_date IS DISTINCT FROM p.passport_exp_date')
   checks['passport_changed_ids_match_overrides']={str(x[0]) for x in q.fetchall()}=={x['person_id'] for x in overrides}
 manifest=json.loads((ROOT/'output/hotel_universe/manifest.json').read_text())
 checks['manifest_ids_match']=set(manifest['selected_profile_ids_in_draw_order'])=={x['person_id'] for x in rows}
 checks['manifest_draw_count']=len(manifest['selected_profile_ids_in_draw_order'])
 checks['blank_string_counts']={k:sum(isinstance(x[k],str) and not x[k].strip() for x in rows) for k in rows[0]}
 checks['padded_string_counts']={k:sum(isinstance(x[k],str) and x[k]!=x[k].strip() for x in rows) for k in rows[0]}
 checks['invalid_profile_states']=sum(x['state'] not in RULES for x in rows)
 checks['unexpected_plate_branches']=sum(x['plate_state_source'] not in {'ohio','profile_state'} for x in cars)
 checks['passports_expiring_before_latest_checkout']=sum(x['passport_exp_date']<'2026-01-07' for x in rows)
 generated=generate_profile_plates(rows)
 checks['stored_plate_regeneration_mismatches']=sum(x['license_plate_number']!=generated[x['person_id']][0] for x in cars)
 provenance=json.loads((ROOT/'output/hotel_universe/license_plate_generation.json').read_text())
 expected=[{'person_id':x['person_id'],'state':x['license_plate_state'],'plate':generated[x['person_id']][0],**generated[x['person_id']][1]} for x in cars]
 checks['plate_provenance_matches']=provenance==expected
 checks['plate_rule_version']=VERSION
 phone_path=ROOT/'output/hotel_universe/phone_number_overrides.json'
 phone_overrides=json.loads(phone_path.read_text()) if phone_path.exists() else []
 with psycopg.connect(dbname='capstone',user=getpass.getuser(),host=str(ROOT / '.postgres/run'),port=55436,options='-c default_transaction_read_only=on') as c:
  with c.cursor() as q:
   q.execute('SELECT h.person_id,p.full_phone_number,h.full_phone_number FROM hotel_universe h JOIN truth.people_export p USING(person_id) WHERE h.full_phone_number IS DISTINCT FROM p.full_phone_number')
   phone_diffs={str(pid):(old,new) for pid,old,new in q.fetchall()}
 checks['documented_phone_overrides']=len(phone_overrides)
 checks['phone_overrides_match_source_and_live']=phone_diffs=={r['person_id']:(r['original_phone'],r['hotel_phone']) for r in phone_overrides}
 OUT.mkdir(parents=True,exist_ok=True)
 (OUT/'audit.json').write_text(json.dumps(checks,indent=2,default=str)+'\n')
 print(json.dumps({k:v for k,v in checks.items() if k not in ['constraints','null_counts']},indent=2))
if __name__=='__main__':main()
