"""Generate one reproducible batch of hotel reservations from the live hotel tables.

The batch is the shared record for the reservation card, confirmation email, and
guest folio. Rendering scripts read it; they never redraw any decision. Profile
and lookup tables are read only. An existing batch directory is never replaced.

    python database/generate_hotel_reservations.py            # create batch
    python database/generate_hotel_reservations.py --check DIR # revalidate
"""
import getpass
import argparse
import hashlib
import json
import os
import random
import uuid
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'hotel_reservations'
EXPORT = ROOT / 'output' / 'hotel_universe' / 'profiles.jsonl'
SCHEMA_VERSION = 'hotel-reservations-v1'
DEFAULT_SEED = 2026102701
COUNT = 150
YEAR = 2025
MEMBER_POOL_PROBABILITY = 0.65
ADDITIONAL_GUEST_PROBABILITY = 0.28
MIN_NIGHTS, MAX_NIGHTS = 1, 7
# IMG_1860 folio's synthetic structure; each tax applies to the room charge.
TAX_RATES = {'city': Decimal('0.03'), 'state': Decimal('0.05'), 'occupancy': Decimal('0.03')}
CENT = Decimal('0.01')
ROOM_NUMBERS = list(range(101, 111)) + list(range(201, 237)) + list(range(301, 339)) + list(range(401, 418))
PROFILE_COLUMNS = [
    'person_id', 'batch_id', 'first_name', 'last_name', 'phone_country_code', 'full_phone_number',
    'street_number', 'street_name', 'street_suffix', 'unit_number', 'passport_country',
    'passport_number', 'passport_issue_date', 'passport_exp_date', 'credit_card_type', 'city',
    'state', 'zip_code', 'email', 'has_car', 'vehicle_make', 'vehicle_model', 'license_plate_state',
    'plate_state_source', 'is_loyalty_member', 'loyalty_number', 'loyalty_tier', 'license_plate_number',
]


def connect_args(args):
    return dict(dbname=args.dbname, user=args.user, host=args.host, port=args.port,
                options='-c default_transaction_read_only=on')


def load_live(args):
    """Read profiles and lookups in one read-only transaction."""
    import psycopg
    with psycopg.connect(**connect_args(args)) as conn, conn.cursor() as cur:
        cur.execute('SELECT row_to_json(h) FROM public.hotel_universe h ORDER BY person_id')
        profiles = [r[0] for r in cur.fetchall()]
        cur.execute('SELECT room_number, room_type_code, room_type_name FROM public.hotel_rooms ORDER BY room_number')
        rooms = [{'room_number': n, 'room_type_code': c, 'room_type_name': d} for n, c, d in cur.fetchall()]
        cur.execute('SELECT rate_code, nightly_room_rate::text FROM public.hotel_rate_codes ORDER BY rate_code')
        rates = [{'rate_code': c, 'nightly_room_rate': p} for c, p in cur.fetchall()]
    return profiles, rooms, rates


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def stay_charges(arrival, nights, nightly_rate):
    """Nightly ledger with each tax rounded per night, then summed."""
    rate = money(nightly_rate)
    rows = []
    for night in range(nights):
        taxes = {k: money(rate * pct) for k, pct in TAX_RATES.items()}
        rows.append({'night': night + 1, 'date': (arrival + timedelta(days=night)).isoformat(),
                     'room_charge': str(rate), **{f'{k}_tax': str(v) for k, v in taxes.items()}})
    totals = {'room_subtotal': rate * nights}
    for k in TAX_RATES:
        totals[f'{k}_tax_total'] = sum((Decimal(r[f'{k}_tax']) for r in rows), Decimal('0.00'))
    totals['tax_total'] = sum(totals[f'{k}_tax_total'] for k in TAX_RATES)
    totals['stay_total'] = totals['room_subtotal'] + totals['tax_total']
    return rows, {k: str(v) for k, v in totals.items()}


def stream(seed, name):
    # Independent named streams, so one decision never shifts another's draws.
    return random.Random(f'{seed}:{name}')


def build_reservations(profiles, rooms, rates, seed, batch_id, count=COUNT):
    by_id = {p['person_id']: p for p in profiles}
    ids = sorted(by_id)
    members = [i for i in ids if by_id[i]['is_loyalty_member']]
    nonmembers = [i for i in ids if not by_id[i]['is_loyalty_member']]
    room_list = sorted(rooms, key=lambda r: r['room_number'])
    rate_list = sorted(rates, key=lambda r: r['rate_code'])
    days = [date(YEAR, 1, 1) + timedelta(days=d) for d in range((date(YEAR + 1, 1, 1) - date(YEAR, 1, 1)).days)]
    pool_rng, primary_rng = stream(seed, 'pool'), stream(seed, 'primary')
    date_rng, night_rng = stream(seed, 'arrival'), stream(seed, 'nights')
    room_rng, rate_rng = stream(seed, 'room'), stream(seed, 'rate')
    confirmations = stream(seed, 'confirmation').sample(range(10_000_000, 100_000_000), count)
    short = batch_id.split('-')[0]
    records = []
    # Stage 1: every primary draw and its stay details.
    for i in range(count):
        pool = 'member' if pool_rng.random() < MEMBER_POOL_PROBABILITY else 'nonmember'
        pid = primary_rng.choice(members if pool == 'member' else nonmembers)
        arrival = date_rng.choice(days)
        nights = night_rng.randint(MIN_NIGHTS, MAX_NIGHTS)
        room = room_rng.choice(room_list)
        rate = rate_rng.choice(rate_list)
        nightly, totals = stay_charges(arrival, nights, rate['nightly_room_rate'])
        records.append({
            'schema_version': SCHEMA_VERSION, 'batch_id': batch_id, 'sequence': i + 1,
            'reservation_id': f'RSV-{short}-{i + 1:03d}', 'confirmation_number': str(confirmations[i]),
            'primary_pool': pool, 'primary_person_id': pid,
            'primary_profile': {k: by_id[pid][k] for k in PROFILE_COLUMNS},
            'arrival_date': arrival.isoformat(), 'departure_date': (arrival + timedelta(days=nights)).isoformat(),
            'stay_nights': nights, 'room': dict(room),
            'rate': {'rate_code': rate['rate_code'], 'nightly_room_rate': str(money(rate['nightly_room_rate']))},
            'nightly_charges': nightly, **totals,
            # Card's "Total Room Rate includes fees and taxes" = full-stay total with taxes.
            'total_room_rate': totals['stay_total'],
        })
    # Stage 2: additional guests, only after all primaries are fixed.
    primaries = {r['primary_person_id'] for r in records}
    eligible = [i for i in ids if i not in primaries]
    extra_rng, extra_pick = stream(seed, 'additional'), stream(seed, 'additional_profile')
    for r in records:
        chosen = extra_rng.random() < ADDITIONAL_GUEST_PROBABILITY
        guest = extra_pick.choice(eligible) if chosen else None
        r['additional_guest_selected'] = chosen
        r['additional_guest'] = ({'person_id': guest, 'first_name': by_id[guest]['first_name'],
                                  'last_name': by_id[guest]['last_name']} if chosen else None)
        r['adults'], r['children'] = (2 if chosen else 1), 0
    return records, eligible


def validate(records, profiles, rooms, rates, eligible, count=COUNT):
    """Batch-level checks; returns {name: bool} plus counts."""
    by_id = {p['person_id']: p for p in profiles}
    room_map = {r['room_number']: r for r in rooms}
    rate_map = {r['rate_code']: money(r['nightly_room_rate']) for r in rates}
    primaries = {r['primary_person_id'] for r in records}
    checks = {
        'reservation_count': len(records) == count,
        'unique_reservation_ids': len({r['reservation_id'] for r in records}) == len(records),
        'unique_confirmation_numbers': len({r['confirmation_number'] for r in records}) == len(records),
        'confirmation_numbers_8_digits': all(r['confirmation_number'].isdigit() and len(r['confirmation_number']) == 8 for r in records),
        'primary_profiles_resolve': all(r['primary_person_id'] in by_id for r in records),
        'primary_snapshots_match_live': all(r['primary_profile'] == {k: by_id[r['primary_person_id']][k] for k in PROFILE_COLUMNS} for r in records),
        'pool_matches_membership': all(r['primary_profile']['is_loyalty_member'] == (r['primary_pool'] == 'member') for r in records),
        'arrivals_in_year': all(r['arrival_date'].startswith(f'{YEAR}-') for r in records),
        'nights_in_range': all(MIN_NIGHTS <= r['stay_nights'] <= MAX_NIGHTS for r in records),
        'departure_matches_nights': all((date.fromisoformat(r['departure_date']) - date.fromisoformat(r['arrival_date'])).days == r['stay_nights'] for r in records),
        'room_inventory_matches': sorted(room_map) == ROOM_NUMBERS,
        'rooms_match_lookup': all(r['room'] == room_map.get(r['room']['room_number']) for r in records),
        'rates_match_lookup': all(rate_map.get(r['rate']['rate_code']) == Decimal(r['rate']['nightly_room_rate']) for r in records),
        'eligible_pool_excludes_primaries': not (set(eligible) & primaries) and set(eligible) | primaries == set(by_id),
        'additional_guests_eligible': all(r['additional_guest'] is None or r['additional_guest']['person_id'] in eligible for r in records),
        'additional_guest_names_match': all(r['additional_guest'] is None or
                                            (r['additional_guest']['first_name'], r['additional_guest']['last_name']) ==
                                            (by_id[r['additional_guest']['person_id']]['first_name'], by_id[r['additional_guest']['person_id']]['last_name'])
                                            for r in records),
        'occupancy_matches_additional_guest': all((r['adults'], r['children']) == ((2, 0) if r['additional_guest_selected'] else (1, 0))
                                                  and r['additional_guest_selected'] == (r['additional_guest'] is not None) for r in records),
    }
    arithmetic = True
    for r in records:
        nightly, totals = stay_charges(date.fromisoformat(r['arrival_date']), r['stay_nights'], r['rate']['nightly_room_rate'])
        arithmetic &= nightly == r['nightly_charges'] and all(r[k] == v for k, v in totals.items())
        arithmetic &= len(r['nightly_charges']) == r['stay_nights'] and r['total_room_rate'] == r['stay_total']
        arithmetic &= Decimal(r['stay_total']) == Decimal(r['room_subtotal']) + sum(Decimal(r[f'{k}_tax_total']) for k in TAX_RATES)
    checks['tax_arithmetic_reconciles'] = bool(arithmetic)
    counts = {
        'unique_primary_profiles': len(primaries),
        'repeat_primary_reservations': len(records) - len(primaries),
        'member_pool_reservations': sum(r['primary_pool'] == 'member' for r in records),
        'additional_guest_reservations': sum(r['additional_guest_selected'] for r in records),
        'unique_additional_guest_profiles': len({r['additional_guest']['person_id'] for r in records if r['additional_guest']}),
        'eligible_additional_pool_size': len(eligible),
        'stay_nights_distribution': dict(sorted(Counter(r['stay_nights'] for r in records).items())),
        'departures_in_next_year': sum(r['departure_date'].startswith(f'{YEAR + 1}-') for r in records),
        'primaries_with_car': sum(r['primary_profile']['has_car'] for r in records),
    }
    return checks, counts


def export_matches(profiles):
    if not EXPORT.exists():
        return False
    return [json.loads(line) for line in EXPORT.read_text().splitlines()] == profiles


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows))


def create(args):
    profiles, rooms, rates = load_live(args)
    if not export_matches(profiles) and not args.allow_export_mismatch:
        raise SystemExit(f'{EXPORT} differs from live public.hotel_universe; refusing to continue. '
                         'Investigate, or pass --allow-export-mismatch to use the live table anyway.')
    profile_hash, lookup_hash = canonical_hash(profiles), canonical_hash({'rooms': rooms, 'rates': rates})
    batch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'capstone:{SCHEMA_VERSION}:{args.seed}:{args.count}:{profile_hash}:{lookup_hash}'))
    out = OUT / f"reservations_{batch_id.split('-')[0]}"
    records, eligible = build_reservations(profiles, rooms, rates, args.seed, batch_id, args.count)
    if out.exists():
        saved = [json.loads(line) for line in (out / 'reservations.jsonl').read_text().splitlines()]
        if saved == json.loads(json.dumps(records, sort_keys=True)):
            print(f'Identical batch already exists at {out}; nothing written.')
            return
        raise SystemExit(f'{out} exists with different contents; refusing to overwrite.')
    checks, counts = validate(records, profiles, rooms, rates, eligible, args.count)
    if not all(checks.values()):
        raise SystemExit('Validation failed: ' + ', '.join(k for k, v in checks.items() if not v))
    out.mkdir(parents=True)
    write_jsonl(out / 'reservations.jsonl', records)
    (out / 'lookup_snapshot.json').write_text(json.dumps({'rooms': rooms, 'rates': rates}, indent=2) + '\n')
    manifest = {
        'schema_version': SCHEMA_VERSION, 'batch_id': batch_id, 'reservation_count': args.count,
        'settings': {
            'seed': args.seed, 'random_streams': ['pool', 'primary', 'arrival', 'nights', 'room', 'rate',
                                                 'confirmation', 'additional', 'additional_profile'],
            'stream_seed_format': 'random.Random(f"{seed}:{stream}")', 'arrival_year': YEAR,
            'arrival_rule': 'uniform over every calendar date of the year', 'stay_nights': [MIN_NIGHTS, MAX_NIGHTS],
            'member_pool_probability': MEMBER_POOL_PROBABILITY, 'additional_guest_probability': ADDITIONAL_GUEST_PROBABILITY,
            'room_rule': 'uniform over sorted 101-room inventory', 'rate_rule': 'uniform over sorted 50 rate codes',
            'confirmation_number_rule': 'distinct uniform 8-digit integers 10000000-99999999',
            'tax_rates': {k: str(v) for k, v in TAX_RATES.items()},
            'rounding': 'Decimal ROUND_HALF_UP to cents, each tax per night, then summed',
            'total_room_rate_interpretation': 'full-stay total including the separately rounded taxes (implementation default)',
            'occupancy_rule': '1 adult / 0 children; 2 adults / 0 children with an additional guest',
        },
        'counts': counts, 'checks': checks,
        'eligible_additional_pool': eligible,
        'sources': {
            'live_profiles_sha256': profile_hash, 'live_lookups_sha256': lookup_hash,
            'profiles_export_sha256': file_hash(EXPORT), 'profiles_export_matches_live': export_matches(profiles),
            'generator_sha256': file_hash(__file__),
            'database': {k: v for k, v in connect_args(args).items() if k != 'options'},
        },
        'files': {'reservations': 'reservations.jsonl', 'lookup_snapshot': 'lookup_snapshot.json'},
        'reservations_sha256': file_hash(out / 'reservations.jsonl'),
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'batch_dir': str(out.relative_to(ROOT)), 'counts': counts, 'checks_passed': all(checks.values())}, indent=2))


def check(args):
    out = Path(args.check)
    profiles, rooms, rates = load_live(args)
    records = [json.loads(line) for line in (out / 'reservations.jsonl').read_text().splitlines()]
    manifest = json.loads((out / 'manifest.json').read_text())
    checks, counts = validate(records, profiles, rooms, rates, manifest['eligible_additional_pool'], manifest['reservation_count'])
    checks['reservations_hash_matches_manifest'] = file_hash(out / 'reservations.jsonl') == manifest['reservations_sha256']
    checks['live_profiles_unchanged'] = canonical_hash(profiles) == manifest['sources']['live_profiles_sha256']
    checks['live_lookups_unchanged'] = canonical_hash({'rooms': rooms, 'rates': rates}) == manifest['sources']['live_lookups_sha256']
    print(json.dumps({'checks': checks, 'counts': counts}, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seed', type=int, default=DEFAULT_SEED)
    p.add_argument('--count', type=int, default=COUNT)
    p.add_argument('--check', metavar='BATCH_DIR', help='revalidate an existing batch against the live tables')
    p.add_argument('--allow-export-mismatch', action='store_true')
    p.add_argument('--dbname', default=os.environ.get('CAPSTONE_DB', 'capstone'))
    p.add_argument('--user', default=os.environ.get('CAPSTONE_DB_USER', getpass.getuser()))
    p.add_argument('--host', default=os.environ.get('CAPSTONE_DB_HOST', str(ROOT / '.postgres/run')))
    p.add_argument('--port', type=int, default=int(os.environ.get('CAPSTONE_DB_PORT', 55436)))
    args = p.parse_args()
    check(args) if args.check else create(args)


if __name__ == '__main__':
    main()
