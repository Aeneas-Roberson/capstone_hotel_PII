"""Research-backed synthetic passenger plate families for the 2025 scenario.

Rules describe a documented subset, not every possible plate in each jurisdiction.
County and renewal month describe the fictional registration, not hotel stay dates.
"""
from pathlib import Path
import json, random, re, string
CONFIG=json.loads(Path(__file__).with_name('license_plate_rules_2025.json').read_text())
RULES=CONFIG['states']
VERSION=CONFIG['version']
PLATE_SEED=2026102604
A=string.ascii_uppercase
D=string.digits

def letters(excluded): return ''.join(c for c in A if c not in excluded)

def layouts(state):
    r=RULES[state]
    kind=r.get('kind')
    if not kind:return [(r['positions'],{})]
    result=[]
    if kind=='county':
        for county in r['counties']:
            code=str(county); base=list(code); style=r['county_style']
            if style=='AL': p=base+['A']+[D]*(6-len(code))
            elif style=='ID': p=base+[' ']+[D]*4+['U']
            elif style=='MT': p=base+['-']+[D]*(6-len(code))+['A']
            elif style=='NE':
                p=['Y',letters('IOQ'),letters('IOQ'),' ']+[D]*3 if county in (1,2,59) else base+['-','ABC']+[D]*(5-len(code))
            elif style=='WY':p=base+['P','1']+[D]*3
            else:raise ValueError(style)
            result.append((p,{'county_code':code}))
    elif kind=='hawaii':
        for county,prefix,middle in [('Hawaii','H','ABCDEFGHJKLM'),('Honolulu','N',letters('AEUIOQ')),('Maui','L',letters('IOQ')),('Kauai','K','ABCD')]:
            result.append(([prefix,middle,letters('IOQ'),' ']+['123456789',D,D],{'registration_county':county}))
    elif kind=='missouri':
        for month,first in enumerate(['AB','C','DE','FG','HJ','KL','MN','PR','ST','UV','WX','YZ'],1):
            result.append(([first,letters('IOQ'),D,' ',letters('IOQ'),D,letters('IOQ')],{'renewal_month':month}))
    elif kind=='mississippi':
        for county,prefix in [('Adams','AD'),('Amite','AM'),('Benton','BE'),('Clay','CY'),('Clarke','CK'),('Leake','LJ')]:
            result.append((list(prefix)+[letters('O'),' ']+[D]*3,{'registration_county':county}))
    elif kind=='south_dakota':
        for code,county,p in [('1','Minnehaha',['1','F','EFGHJKLMNPRSTUVWXYZ',' ',D,D,D]),('30','Gregory',['3','0','S',' ',D,D,D]),('35','Harding',['3','5','H',' ',D,D,D])]:
            result.append((p,{'county_code':code,'registration_county':county}))
    elif kind=='west_virginia':
        for month,code in enumerate('123456789OND',1):
            result.append(([code,'BCDEFGH',letters('IOQ'),' ']+['123456789',D,D],{'renewal_month':month}))
    else:raise ValueError(kind)
    return result

def _extra_valid(state,plate):
    r=RULES[state]
    if 'number_slice' in r:
        start,end=r['number_slice']
        if int(plate[start:end])<r['number_min']:return False
    if state=='MO' and plate[2]+plate[5]=='00':return False
    if state=='MS' and plate[-3:]=='666':return False
    if state=='AL' and int(plate.split('A')[1])==0:return False
    if state=='MT' and int(plate.split('-')[1][:-1])==0:return False
    if state=='ID' and int(plate.split(' ')[1][:-1])==0:return False
    return True

def plate_matches(state,value):
    if state not in RULES or not isinstance(value,str):return False
    for pools,_ in layouts(state):
        if len(pools)==len(value) and all(c in allowed for c,allowed in zip(value,pools)):
            return _extra_valid(state,value)
    return False

def generate_plate(state,rng):
    if state not in RULES:raise ValueError(f'Unsupported plate state: {state}')
    for _ in range(1000):
        pools,context=rng.choice(layouts(state))
        plate=''.join(rng.choice(pool) for pool in pools)
        if _extra_valid(state,plate):
            meta={'rule_version':VERSION,**context}
            if state=='MA':meta['renewal_month']=int(plate[-1]) or 10
            return plate,meta
    raise RuntimeError(f'Could not generate plate for {state}')

def generate_profile_plates(rows):
    used=set(); result={}
    for row in sorted(rows,key=lambda r:str(r['person_id'])):
        if not row['has_car']:continue
        state=row['license_plate_state']
        rng=random.Random(f'{PLATE_SEED}:{row["person_id"]}:plate')
        for _ in range(10000):
            plate,meta=generate_plate(state,rng)
            if (state,plate) not in used:break
        else:raise RuntimeError(f'Plate namespace exhausted: {state}')
        used.add((state,plate));result[str(row['person_id'])]=(plate,meta)
    return result
