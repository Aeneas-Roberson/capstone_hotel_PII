"""Create a reproducible 500-profile hotel sample; never replace an existing table."""
import getpass
import random
import json
from pathlib import Path
import psycopg
from complete_hotel_profiles import apply, save_metadata

ROOT = Path(__file__).resolve().parents[1]
BATCH = '8194e549-6215-539c-a96e-2a8cd89831c8'
SEED = 2026102601
OUT = ROOT / 'output' / 'hotel_universe'

def main():
    with psycopg.connect(dbname='capstone', user=getpass.getuser(), host=str(ROOT / '.postgres/run'), port=55436) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.hotel_universe')")
            if cur.fetchone()[0]:
                raise SystemExit('hotel_universe already exists; refusing to replace it.')
            cur.execute('SELECT person_id FROM truth.people WHERE batch_id=%s ORDER BY person_id', (BATCH,))
            ids = [r[0] for r in cur.fetchall()]
            assert len(ids) == 100000
            chosen = random.Random(SEED).sample(ids, 500)
            cur.execute('CREATE TABLE public.hotel_universe AS SELECT * FROM truth.people_export WITH NO DATA')
            cur.execute('ALTER TABLE public.hotel_universe ADD PRIMARY KEY (person_id)')
            cur.execute('ALTER TABLE public.hotel_universe ADD FOREIGN KEY (person_id) REFERENCES truth.people(person_id)')
            cur.execute('INSERT INTO public.hotel_universe SELECT * FROM truth.people_export WHERE person_id = ANY(%s)', (chosen,))
            cur.execute('ALTER TABLE public.hotel_universe ADD COLUMN email TEXT UNIQUE, ADD COLUMN has_car BOOLEAN, ADD COLUMN vehicle_make TEXT, ADD COLUMN vehicle_model TEXT, ADD COLUMN license_plate_state TEXT, ADD COLUMN plate_state_source TEXT, ADD COLUMN is_loyalty_member BOOLEAN, ADD COLUMN loyalty_number TEXT UNIQUE, ADD COLUMN loyalty_tier TEXT')
            # Stable hotel attributes; profile completion below persists plate numbers.
            for filename in ['hotel_rate_codes.sql','hotel_rooms.sql','hotel_vehicle_models.sql']:
                sql=(ROOT/'database'/filename).read_text()
                sql=sql.replace('BEGIN;', '').replace('COMMIT;', '')
                cur.execute(sql)
            cur.execute('SELECT make,model FROM public.hotel_vehicle_models ORDER BY make,model')
            vehicles=cur.fetchall()
            rng=random.Random(SEED+1)
            member_ids=set(rng.sample(sorted(chosen),325))
            cur.execute('SELECT person_id, state FROM public.hotel_universe ORDER BY person_id')
            updates=[]
            for i,(pid,state) in enumerate(cur.fetchall(),1):
                has_car=rng.random()<.83
                make,model=rng.choice(vehicles) if has_car else (None,None)
                origin=('ohio' if rng.random()<.65 else 'profile_state') if has_car else None
                plate_state=('OH' if origin=='ohio' else state) if has_car else None
                member=pid in member_ids
                tier=rng.choices(['Club','Silver','Gold','Platinum Elite','Diamond Elite'],weights=[35,30,15,10,10])[0] if member else None
                updates.append((f'guest.{i:04d}@example.com',has_car,make,model,plate_state,origin,member,f'900{i:07d}' if member else None,tier,pid))
            cur.executemany('UPDATE public.hotel_universe SET email=%s,has_car=%s,vehicle_make=%s,vehicle_model=%s,license_plate_state=%s,plate_state_source=%s,is_loyalty_member=%s,loyalty_number=%s,loyalty_tier=%s WHERE person_id=%s',updates)
            cur.execute("ALTER TABLE public.hotel_universe ALTER COLUMN email SET NOT NULL, ALTER COLUMN has_car SET NOT NULL, ALTER COLUMN is_loyalty_member SET NOT NULL")
            cur.execute("ALTER TABLE public.hotel_universe ADD CHECK ((has_car AND vehicle_make IS NOT NULL AND vehicle_model IS NOT NULL AND license_plate_state IS NOT NULL AND plate_state_source IS NOT NULL) OR (NOT has_car AND vehicle_make IS NULL AND vehicle_model IS NULL AND license_plate_state IS NULL AND plate_state_source IS NULL)), ADD CHECK ((is_loyalty_member AND loyalty_number IS NOT NULL AND loyalty_tier IS NOT NULL) OR (NOT is_loyalty_member AND loyalty_number IS NULL AND loyalty_tier IS NULL)), ADD FOREIGN KEY (vehicle_make, vehicle_model) REFERENCES public.hotel_vehicle_models(make,model)")
            cur.execute("GRANT SELECT ON public.hotel_universe, public.hotel_rate_codes, public.hotel_rooms, public.hotel_vehicle_models TO capstone_reader")
            cur.execute("SELECT count(*),count(DISTINCT person_id),count(*) FILTER(WHERE has_car),count(*) FILTER(WHERE is_loyalty_member) FROM public.hotel_universe")
            n,unique,cars,members=cur.fetchone()
            assert (n,unique,members)==(500,500,325)
            cur.execute("SELECT count(*) FROM public.hotel_universe h JOIN truth.people_export p USING(person_id) WHERE to_jsonb(p) <> (SELECT jsonb_object_agg(k,v) FROM jsonb_each(to_jsonb(h)) e(k,v) WHERE to_jsonb(p) ? k)")
            assert cur.fetchone()[0]==0, 'Copied source fields differ'
            cur.execute('SELECT count(*) FROM truth.people WHERE batch_id=%s',(BATCH,))
            assert cur.fetchone()[0]==100000
            cleanup = (ROOT/'database/prune_hotel_universe.sql').read_text().replace('BEGIN;', '').replace('COMMIT;', '')
            cur.execute(cleanup)
            date_changes=apply(cur)
            cur.execute('SELECT row_to_json(h) FROM public.hotel_universe h ORDER BY person_id')
            data=[r[0] for r in cur.fetchall()]
        # Commit only after all integrity checks pass.
    OUT.mkdir(parents=True,exist_ok=True)
    manifest={'source_batch_id':BATCH,'profile_selection_seed':SEED,'attribute_seed':SEED+1,'sample_count':n,'unique_profiles':unique,'car_profiles':cars,'loyalty_profiles':members,'selected_profile_ids_in_draw_order':[str(x) for x in chosen],'source_fields_verified_unchanged':True,'plate_number_status':'not generated; plate state and selection branch only','source_dates':'Original corpus dates preserved; validate passport dates against 2025 stays before rendering.'}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (OUT/'profiles.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in data))
    save_metadata(date_changes,data)
    manifest=json.loads((OUT/'manifest.json').read_text())
    print(json.dumps({k:v for k,v in manifest.items() if k!='selected_profile_ids_in_draw_order'},indent=2))

if __name__=='__main__':main()
