"""Persist scenario passport dates and synthetic plates; safe to rerun."""
import getpass
from pathlib import Path
from datetime import date, timedelta
import json, random, re
import psycopg
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/hotel_universe'
SEED = 2026102603
from license_plates import plate_matches, generate_profile_plates, VERSION, PLATE_SEED

def apply(cur):
    cur.execute('ALTER TABLE public.hotel_universe ADD COLUMN IF NOT EXISTS license_plate_number TEXT')
    cur.execute('SELECT h.person_id,h.has_car,h.license_plate_state,h.license_plate_number,h.passport_issue_date,h.passport_exp_date,p.passport_issue_date,p.passport_exp_date FROM public.hotel_universe h JOIN truth.people_export p USING(person_id) ORDER BY h.person_id')
    rows=cur.fetchall()
    generated=generate_profile_plates([{'person_id':r[0],'has_car':r[1],'license_plate_state':r[2]} for r in rows])
    changes=[]
    for pid,car,state,plate,issue,expiry,source_issue,source_expiry in rows:
        rng=random.Random(f'{SEED}:{pid}:passport')
        target={2026:2024,2025:2023}.get(source_issue.year)
        if target:
            start=date(target,1,1)
            issue=start+timedelta(days=rng.randrange((date(target+1,1,1)-start).days))
            try: expiry=issue.replace(year=issue.year+10)
            except ValueError: expiry=issue.replace(year=issue.year+10,day=28)
            changes.append({'person_id':str(pid),'original_issue':str(source_issue),'original_expiry':str(source_expiry),'scenario_issue':str(issue),'scenario_expiry':str(expiry)})
        if car and not plate:
            plate=generated[str(pid)][0]
        assert (car and plate_matches(state,plate)) or (not car and plate is None)
        assert issue < date(2025,1,1) and expiry > date(2026,1,7)
        cur.execute('UPDATE public.hotel_universe SET passport_issue_date=%s,passport_exp_date=%s,license_plate_number=%s WHERE person_id=%s',(issue,expiry,plate,pid))
    cur.execute("SELECT conname FROM pg_constraint WHERE conrelid='public.hotel_universe'::regclass")
    existing={r[0] for r in cur.fetchall()}
    constraints={
      'hotel_plate_presence':"CHECK ((has_car AND license_plate_number IS NOT NULL AND length(trim(license_plate_number))>0) OR (NOT has_car AND license_plate_number IS NULL))",
      'hotel_plate_unique':'UNIQUE (license_plate_state,license_plate_number)',
      'hotel_passport_date_order':'CHECK (passport_issue_date < passport_exp_date)',
    }
    for name,sql in constraints.items():
        if name not in existing: cur.execute(f'ALTER TABLE public.hotel_universe ADD CONSTRAINT {name} {sql}')
    phone_path=OUT/'phone_number_overrides.json'
    if phone_path.exists():
        for item in json.loads(phone_path.read_text()):
            cur.execute('UPDATE public.hotel_universe SET full_phone_number=%s WHERE person_id=%s AND full_phone_number=%s',
                        (item['hotel_phone'],item['person_id'],item['original_phone']))
    return changes

def save_metadata(changes, data):
    (OUT/'passport_date_overrides.json').write_text(json.dumps(changes,indent=2)+'\n')
    (OUT/'profiles.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in data))
    generated=generate_profile_plates(data)
    evidence=[{'person_id':r['person_id'],'state':r['license_plate_state'],'plate':r['license_plate_number'],**generated[r['person_id']][1]} for r in data if r['has_car']]
    # Prevent stale registration context if stored numbers were edited externally.
    assert all(generated[r['person_id']][0]==r['license_plate_number'] for r in data if r['has_car'])
    (OUT/'license_plate_generation.json').write_text(json.dumps(evidence,indent=2)+'\n')
    path=OUT/'manifest.json'
    manifest=json.loads(path.read_text())
    manifest.update(profile_completion_seed=SEED,plate_number_status='Stored using researched 2025 passenger plate rules.',plate_generator_version=VERSION,plate_generation_seed=PLATE_SEED,source_fields_verified_unchanged=False,source_dates='2026 issue dates randomized into 2024; 2025 into 2023; ten-year expiry recalculated. Original corpus unchanged.',passport_date_overrides=len(changes),plate_profiles=sum(r['license_plate_number'] is not None for r in data),current_columns=list(data[0]))
    path.write_text(json.dumps(manifest,indent=2)+'\n')

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with psycopg.connect(dbname='capstone',user=getpass.getuser(),host=str(ROOT / '.postgres/run'),port=55436) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT row_to_json(h) FROM public.hotel_universe h ORDER BY person_id')
            before=[r[0] for r in cur.fetchall()]
            backup=OUT/'profiles_before_dates_and_plates.jsonl'
            if not backup.exists(): backup.write_text(''.join(json.dumps(r)+'\n' for r in before))
            changes=apply(cur)
            cur.execute('SELECT row_to_json(h) FROM public.hotel_universe h ORDER BY person_id')
            data=[r[0] for r in cur.fetchall()]
    save_metadata(changes,data)
    print(json.dumps({'passport_overrides':len(changes),'stored_plates':sum(r['license_plate_number'] is not None for r in data),'rows':len(data)}))
if __name__=='__main__':main()
