"""Apply the user's 500 phone suffixes in file order to profiles sorted by person_id."""
from pathlib import Path
import hashlib,json,re
import psycopg
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/hotel_universe'
def main():
 source=ROOT/'data/phone_suffixes.txt';raw=source.read_bytes()
 lines=raw.decode().splitlines()
 assert len(lines)==500 and all(re.fullmatch(r'\d{3}-\d{4}',s) for s in lines),'Expected 500 XXX-XXXX lines'
 suffixes=[s.replace('-','') for s in lines]
 with psycopg.connect(dbname='capstone',host=str(ROOT / '.postgres/run'),port=55436) as c:
  with c.cursor() as q:
   q.execute('LOCK TABLE public.hotel_universe IN EXCLUSIVE MODE')
   q.execute('SELECT row_to_json(h),p.full_phone_number FROM hotel_universe h JOIN truth.people_export p USING(person_id) ORDER BY h.person_id')
   fetched=q.fetchall();before=[r[0] for r in fetched]
   assert len(before)==500
   assigned=[r['full_phone_number'][:3]+suffix for r,suffix in zip(before,suffixes)]
   assert len(set(assigned))==500,'Assignment would introduce duplicate phone numbers'
   backup=OUT/'profiles_before_supplied_phone_numbers.jsonl'
   if not backup.exists():backup.write_text(''.join(json.dumps(r)+'\n' for r in before))
   old_overrides=OUT/'phone_number_overrides.json'
   previous=OUT/'phone_number_overrides_before_supplied_numbers.json'
   if old_overrides.exists() and not previous.exists():previous.write_bytes(old_overrides.read_bytes())
   provenance=[]
   for index,((r,original),new) in enumerate(zip(fetched,assigned),1):
    q.execute('UPDATE hotel_universe SET full_phone_number=%s WHERE person_id=%s',(new,r['person_id']))
    provenance.append({'person_id':r['person_id'],'city':r['city'],'state':r['state'],'original_phone':original,'hotel_phone':new,'area_code':new[:3],'source_line':index})
   q.execute('SELECT row_to_json(h) FROM hotel_universe h ORDER BY person_id');after=[r[0] for r in q.fetchall()]
   assert all(a['full_phone_number'][:3]==b['full_phone_number'][:3] and {k:v for k,v in a.items() if k!='full_phone_number'}=={k:v for k,v in b.items() if k!='full_phone_number'} for a,b in zip(before,after))
   assert [r['full_phone_number'][3:] for r in after]==suffixes
 (OUT/'profiles.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in after))
 old_overrides.write_text(json.dumps(provenance,indent=2)+'\n')
 mpath=OUT/'manifest.json';m=json.loads(mpath.read_text())
 m.update(phone_number_overrides=sum(r['original_phone']!=r['hotel_phone'] for r in provenance),phone_number_source='data/phone_suffixes.txt',phone_number_source_sha256=hashlib.sha256(raw).hexdigest(),phone_assignment_order='File line order mapped to profiles sorted by person_id',phone_number_policy='Preserve existing area code; use supplied seven-digit suffix exactly; not restricted to reserved fictional numbers')
 mpath.write_text(json.dumps(m,indent=2)+'\n')
 print(json.dumps({'rows':len(after),'changed':sum(a['full_phone_number']!=b['full_phone_number'] for a,b in zip(before,after)),'unique_phones':len(set(assigned)),'all_suffixes_match_file':True,'area_codes_and_other_fields_unchanged':True}))
if __name__=='__main__':main()
