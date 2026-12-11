"""Configurable clean profile conventions and balanced pilot allocation."""
import math
import re
import unicodedata
from random import Random

try:
    from .generation_logic import generate_from_pattern
except ImportError:
    from generation_logic import generate_from_pattern


def check_weights(values, weights, name):
    if not isinstance(values,list) or not values or len(values)!=len(set(values)) or not all(isinstance(v,str) and v for v in values):
        raise ValueError(f'{name}: choices must be unique nonempty strings')
    if not isinstance(weights,list) or len(weights)!=len(values) or any(type(w) not in (int,float) or not math.isfinite(w) or w<0 for w in weights) or not 0<sum(weights)<float('inf'):
        raise ValueError(f'{name}: invalid weights')


def validate_population(p):
    required={'jurisdiction_sampling','minimum_per_jurisdiction','female_name_probability','unit_probability',
              'unit_patterns','unit_pattern_weights','name_case','street_case','name_overrides',
              'medical_records','insurance_members','usernames','finance','issuers'}
    if not isinstance(p,dict) or set(p)!=required:
        raise ValueError('Missing or unknown population settings')
    if p['jurisdiction_sampling'] not in {'balanced','uniform_random'}:
        raise ValueError('Unknown jurisdiction_sampling')
    if type(p['minimum_per_jurisdiction']) is not int or p['minimum_per_jurisdiction']<0:
        raise ValueError('minimum_per_jurisdiction must be a nonnegative integer')
    for field in ['female_name_probability','unit_probability']:
        if type(p[field]) not in (int,float) or not 0<=p[field]<=1:
            raise ValueError(f'{field} must be 0..1')
    if p['name_case'] not in {'conventional','source'} or p['street_case'] not in {'conventional','source'}:
        raise ValueError('Unknown clean case convention')
    if not isinstance(p['name_overrides'],dict) or not all(isinstance(k,str) and isinstance(v,str) and k and v for k,v in p['name_overrides'].items()):
        raise ValueError('name_overrides must map strings to strings')
    check_weights(p['unit_patterns'],p['unit_pattern_weights'],'units')
    for pattern in p['unit_patterns']:
        generate_from_pattern(pattern,Random(0))
    for family in ['medical_records','insurance_members']:
        spec=p[family]
        if set(spec)!={'patterns','weights'}: raise ValueError(f'Unexpected {family} settings')
        check_weights(spec['patterns'],spec['weights'],family)
        for pattern in spec['patterns']:
            value=generate_from_pattern(pattern,Random(0))
            if not value: raise ValueError('Empty identifier pattern')
    u=p['usernames']
    if set(u)!={'styles','weights','minimum_length','maximum_length','suffix_digits','name_suffix_probability','words'}:
        raise ValueError('Unexpected username settings')
    check_weights(u['styles'],u['weights'],'usernames')
    if type(u['name_suffix_probability']) not in (int,float) or not 0<=u['name_suffix_probability']<=1:
        raise ValueError('name_suffix_probability must be0..1')
    if set(u['styles'])-{'first_last','initial_last','name_digits','random_alphanumeric','word_pair'}:
        raise ValueError('Unknown username style')
    for field in ['minimum_length','maximum_length','suffix_digits']:
        if type(u[field]) is not int: raise ValueError('Username lengths must be integers')
    if not 6<=u['minimum_length']<=u['maximum_length']<=24 or not 1<=u['suffix_digits']<=8:
        raise ValueError('Username lengths outside schema bounds')
    if not isinstance(u['words'],list) or len(u['words'])<2 or not all(isinstance(w,str) and re.fullmatch('[a-z]+',w) for w in u['words']):
        raise ValueError('Username words require at least two lowercase ASCII entries')
    f=p['finance']
    if set(f)!={'brands','brand_weights','account_min_digits','account_max_digits','expiry_min_months','expiry_max_months'}:
        raise ValueError('Unexpected finance settings')
    check_weights(f['brands'],f['brand_weights'],'card brands')
    if set(f['brands'])-{'visa','mastercard','amex','discover'}: raise ValueError('Unknown card brand')
    for field in ['account_min_digits','account_max_digits','expiry_min_months','expiry_max_months']:
        if type(f[field]) is not int: raise ValueError('Finance lengths must be integers')
    if not 8<=f['account_min_digits']<=f['account_max_digits']<=17 or not 1<=f['expiry_min_months']<=f['expiry_max_months']<=120:
        raise ValueError('Finance lengths or expiry window outside bounds')
    if set(p['issuers'])!={'banks','medical_providers','health_insurers'}:
        raise ValueError('Unexpected issuer categories')
    for values in p['issuers'].values():
        if not isinstance(values,list) or not values or len(set(values))!=len(values) or not all(isinstance(x,str) and x.strip() for x in values):
            raise ValueError('Issuer names must be unique nonempty strings')


def clean_case(value, mode='conventional', overrides=None):
    if mode=='source': return value
    if value.lower() in (overrides or {}): return overrides[value.lower()]
    # Keep supplied mixed-case tokens, accents, apostrophes and hyphens intact.
    def token(match):
        text=match.group()
        if not (text.islower() or text.isupper()): return text
        return text[0].upper()+text[1:].lower()
    result=re.sub(r"[^\W\d_]+",token,value,flags=re.UNICODE)
    return re.sub(r'\bMc([a-z])',lambda m:'Mc'+m[1].upper(),result)


def jurisdiction_sequence(eligible,count,settings,rng):
    eligible=sorted(set(eligible))
    minimum=settings['minimum_per_jurisdiction']
    if not eligible or count<len(eligible)*minimum:
        raise ValueError('Entry count cannot meet the minimum per included jurisdiction')
    if settings['jurisdiction_sampling']=='balanced':
        q,remainder=divmod(count,len(eligible))
        bonus=set(rng.sample(eligible,remainder))
        result=[s for s in eligible for _ in range(q+(s in bonus))]
    else:
        result=[s for s in eligible for _ in range(minimum)]
        result += [rng.choice(eligible) for _ in range(count-len(result))]
    rng.shuffle(result)
    return result


def varied_identifier(spec,rng):
    pattern=rng.choices(spec['patterns'],spec['weights'],k=1)[0]
    return generate_from_pattern(pattern,rng),pattern


def varied_username(first,last,spec,rng,style=None):
    def ascii_name(value):
        value=unicodedata.normalize('NFKD',value)
        return ''.join(c.lower() for c in value if c.isascii() and c.isalnum())
    first,last=ascii_name(first),ascii_name(last)
    style=style or rng.choices(spec['styles'],spec['weights'],k=1)[0]
    if style not in spec['styles']:raise ValueError('Unknown selected username style')
    digits=''.join(rng.choice('0123456789') for _ in range(spec['suffix_digits']))
    if style in {'first_last','initial_last'}:
        value=first+'.'+last if style=='first_last' else first[:1]+'_'+last
        if rng.random()<spec['name_suffix_probability']:
            value=value[:spec['maximum_length']-len(digits)-1]+'_'+digits
    elif style=='name_digits': value=rng.choice([first,last])+digits
    elif style=='word_pair':
        value='_'.join(rng.sample(spec['words'],2))
        value=value[:spec['maximum_length']-len(digits)-1]+'_'+digits
    else:
        value=''.join(rng.choice('abcdefghijklmnopqrstuvwxyz0123456789') for _ in range(rng.randint(spec['minimum_length'],spec['maximum_length'])))
    value=value[:spec['maximum_length']]
    while len(value)<spec['minimum_length']: value+=rng.choice('abcdefghijklmnopqrstuvwxyz0123456789')
    return value,style
def check_probability_counts(counts, choices, weights, total):
    """Reject gross sampling drift before committing a corpus; allow six sigma."""
    from math import sqrt
    expected_weights = {}
    for choice, weight in zip(choices, weights, strict=True):
        expected_weights[choice] = expected_weights.get(choice, 0) + weight
    if sum(counts.values()) != total or set(counts) - set(expected_weights):
        raise ValueError('Sampling counts do not match the configured population')
    denominator = sum(weights)
    for choice, weight in expected_weights.items():
        probability = weight / denominator
        actual = counts.get(choice, 0)
        tolerance = 0 if probability in (0, 1) else 6 * sqrt(total * probability * (1-probability)) + 1
        if abs(actual-total*probability) > tolerance:
            raise ValueError(f'Sampling drift for {choice}: {actual}/{total}, expected probability {probability}')
