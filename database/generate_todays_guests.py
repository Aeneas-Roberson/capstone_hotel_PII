"""Generate one reproducible batch of daily Today's Guests report snapshots from the live hotel tables.

Process 2 of the generation guide, independent of the reservation batch: five distinct dates per
month of 2025, an occupied-room count drawn from 30-101 per date, that many distinct profiles from
all 500 and the same number of distinct rooms, and an in-house stay bracketing each report date.
Renderers read the batch and never redraw a decision. Profile and lookup tables are read only.
An existing batch directory is never replaced.

    python database/generate_todays_guests.py            # create batch
    python database/generate_todays_guests.py --check DIR # revalidate
"""
import getpass
import argparse
import calendar
import json
import os
import uuid
from collections import Counter
from datetime import date, time, timedelta
from pathlib import Path

from generate_hotel_reservations import EXPORT, ROOM_NUMBERS, canonical_hash, connect_args, export_matches, file_hash, load_live, stream, write_jsonl

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'hotel_reports'
SCHEMA_VERSION = 'todays-guests-v1'
DATE_SEED = 2026102821      # report dates
OCCUPANT_SEED = 2026102822  # occupancy, occupants, rooms, stays, run details
YEAR = 2025
DATES_PER_MONTH = 5
MIN_OCCUPIED, MAX_OCCUPIED = 30, 101
MIN_NIGHTS, MAX_NIGHTS = 1, 7
# Snapshot convention: the report runs late on the business day (the reference ran at 10:50:20 PM),
# so an in-house stay satisfies arrival_date <= report_date < departure_date.
RUN_WINDOW_SECONDS = (22 * 3600, 24 * 3600)
PROPERTY_CODE = 'SGFOH'  # fictional property code in place of the reference's DENPR
# Fictional front-desk users, printed "Last First" as in the reference; none share a last name with a profile.
RUN_USERS = ['Okafor Denise', 'Lindqvist Paul', 'Hartley Morgan']
# The reference's market segments; each rate code gets one fixed segment, drawn once for the batch.
MARKET_SEGMENTS = ['DISCOUNT AND TRANSIENT DISCOUNT', 'PACKAGE WEEKEND', 'LONG STAY', 'LEISURE OTHER',
                   'WHOLESALE', 'POLICY AND PROCEDURE AND AIRLINE DELAY']
PROFILE_COLUMNS = ['person_id', 'first_name', 'last_name', 'is_loyalty_member', 'loyalty_tier']


def build_reports(profiles, rooms, rates, batch_id):
    by_id = {p['person_id']: p for p in profiles}
    ids = sorted(by_id)
    room_list = sorted(rooms, key=lambda r: r['room_number'])
    rate_list = sorted(rates, key=lambda r: r['rate_code'])
    segment_rng = stream(OCCUPANT_SEED, 'market_segment')
    segments = {r['rate_code']: segment_rng.choice(MARKET_SEGMENTS) for r in rate_list}

    date_rng = stream(DATE_SEED, 'dates')
    report_dates = []
    for month in range(1, 13):
        days = [date(YEAR, month, d) for d in range(1, calendar.monthrange(YEAR, month)[1] + 1)]
        report_dates += sorted(date_rng.sample(days, DATES_PER_MONTH))

    occ_rng, profile_rng, room_rng = stream(OCCUPANT_SEED, 'occupancy'), stream(OCCUPANT_SEED, 'profiles'), stream(OCCUPANT_SEED, 'rooms')
    night_rng, offset_rng, rate_rng = stream(OCCUPANT_SEED, 'nights'), stream(OCCUPANT_SEED, 'arrival_offset'), stream(OCCUPANT_SEED, 'rate')
    run_rng, user_rng = stream(OCCUPANT_SEED, 'run_time'), stream(OCCUPANT_SEED, 'run_user')
    short = batch_id.split('-')[0]
    reports = []
    for i, day in enumerate(report_dates, 1):
        occupied = occ_rng.randint(MIN_OCCUPIED, MAX_OCCUPIED)
        people = profile_rng.sample(ids, occupied)
        assigned = room_rng.sample(room_list, occupied)
        guests = []
        for pid, room in zip(people, assigned):
            nights = night_rng.randint(MIN_NIGHTS, MAX_NIGHTS)
            arrival = day - timedelta(days=offset_rng.randrange(nights))  # report night is one of the stay's nights
            rate = rate_rng.choice(rate_list)
            guests.append({'person_id': pid, 'profile': {k: by_id[pid][k] for k in PROFILE_COLUMNS}, 'room': dict(room),
                           'arrival_date': arrival.isoformat(), 'departure_date': (arrival + timedelta(days=nights)).isoformat(),
                           'stay_nights': nights, 'rate_code': rate['rate_code'], 'market_segment': segments[rate['rate_code']],
                           'reservation_status': 'In House'})
        seconds = run_rng.randrange(*RUN_WINDOW_SECONDS)
        reports.append({'schema_version': SCHEMA_VERSION, 'batch_id': batch_id, 'sequence': i,
                        'report_id': f'TGR-{short}-{i:02d}', 'report_date': day.isoformat(), 'occupied_rooms': occupied,
                        'run_time': time(seconds // 3600, seconds % 3600 // 60, seconds % 60).isoformat(),
                        'run_user': user_rng.choice(RUN_USERS), 'property_code': PROPERTY_CODE, 'guests': guests})
    return reports, segments


def validate(reports, profiles, rooms, rates, segments):
    by_id = {p['person_id']: p for p in profiles}
    room_map = {r['room_number']: r for r in rooms}
    rate_codes = {r['rate_code'] for r in rates}
    months = Counter(r['report_date'][:7] for r in reports)
    guests = [g for r in reports for g in r['guests']]
    checks = {
        'report_count': len(reports) == 12 * DATES_PER_MONTH,
        'unique_report_ids': len({r['report_id'] for r in reports}) == len(reports),
        'five_distinct_dates_each_month': sorted(months) == [f'{YEAR}-{m:02d}' for m in range(1, 13)]
            and set(months.values()) == {DATES_PER_MONTH} and len({r['report_date'] for r in reports}) == len(reports),
        'occupancy_in_range': all(MIN_OCCUPIED <= r['occupied_rooms'] <= MAX_OCCUPIED for r in reports),
        'row_count_equals_occupancy': all(len(r['guests']) == r['occupied_rooms'] for r in reports),
        'profiles_unique_within_report': all(len({g['person_id'] for g in r['guests']}) == len(r['guests']) for r in reports),
        'rooms_unique_within_report': all(len({g['room']['room_number'] for g in r['guests']}) == len(r['guests']) for r in reports),
        'profiles_resolve_and_match_live': all(g['profile'] == {k: by_id[g['person_id']][k] for k in PROFILE_COLUMNS} for g in guests),
        'rooms_match_inventory': sorted(room_map) == sorted(ROOM_NUMBERS) and all(g['room'] == room_map[g['room']['room_number']] for g in guests),
        'rates_and_segments_match_lookup': all(g['rate_code'] in rate_codes and g['market_segment'] == segments[g['rate_code']] for g in guests),
        'nights_in_range': all(MIN_NIGHTS <= g['stay_nights'] <= MAX_NIGHTS for g in guests),
        'departure_matches_nights': all(date.fromisoformat(g['departure_date']) - date.fromisoformat(g['arrival_date'])
                                        == timedelta(days=g['stay_nights']) for g in guests),
        'stays_cover_report_date': all(g['arrival_date'] <= r['report_date'] < g['departure_date'] for r in reports for g in r['guests']),
        'all_in_house': all(g['reservation_status'] == 'In House' for g in guests),
        'run_time_in_window': all(RUN_WINDOW_SECONDS[0] <= sum(int(x) * m for x, m in zip(r['run_time'].split(':'), (3600, 60, 1))) < RUN_WINDOW_SECONDS[1]
                                  for r in reports),
        'run_users_not_profiles': not ({u.split()[0].lower() for u in RUN_USERS} & {p['last_name'].lower() for p in profiles}),
    }
    occupancy = [r['occupied_rooms'] for r in reports]
    counts = {'reports': len(reports), 'guest_rows': len(guests), 'occupancy_min': min(occupancy), 'occupancy_max': max(occupancy),
              'occupancy_mean': round(sum(occupancy) / len(occupancy), 2), 'distinct_profiles_used': len({g['person_id'] for g in guests}),
              'stay_nights_distribution': dict(sorted(Counter(str(g['stay_nights']) for g in guests).items())),
              'stays_crossing_year': sum(g['arrival_date'][:4] != g['departure_date'][:4] for g in guests),
              'loyalty_member_rows': sum(g['profile']['is_loyalty_member'] for g in guests)}
    return checks, counts


def create(args):
    profiles, rooms, rates = load_live(args)
    if not export_matches(profiles) and not args.allow_export_mismatch:
        raise SystemExit(f'{EXPORT} differs from live public.hotel_universe; refusing to continue.')
    profile_hash, lookup_hash = canonical_hash(profiles), canonical_hash({'rooms': rooms, 'rates': rates})
    batch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'capstone:{SCHEMA_VERSION}:{DATE_SEED}:{OCCUPANT_SEED}:{profile_hash}:{lookup_hash}'))
    out = OUT / f"todays_guests_{batch_id.split('-')[0]}"
    reports, segments = build_reports(profiles, rooms, rates, batch_id)
    if out.exists():
        saved = [json.loads(line) for line in (out / 'reports.jsonl').read_text().splitlines()]
        if saved == json.loads(json.dumps(reports, sort_keys=True)):
            print(f'Identical batch already exists at {out}; nothing written.')
            return
        raise SystemExit(f'{out} exists with different contents; refusing to overwrite.')
    checks, counts = validate(reports, profiles, rooms, rates, segments)
    if not all(checks.values()):
        raise SystemExit('Validation failed: ' + ', '.join(k for k, v in checks.items() if not v))
    out.mkdir(parents=True)
    write_jsonl(out / 'reports.jsonl', reports)
    (out / 'lookup_snapshot.json').write_text(json.dumps({'rooms': rooms, 'rates': rates, 'market_segments': segments}, indent=2) + '\n')
    manifest = {
        'schema_version': SCHEMA_VERSION, 'batch_id': batch_id, 'report_count': len(reports),
        'report_dates': [r['report_date'] for r in reports],
        'settings': {
            'date_seed': DATE_SEED, 'occupant_seed': OCCUPANT_SEED,
            'random_streams': {'date_seed': ['dates'], 'occupant_seed': ['market_segment', 'occupancy', 'profiles', 'rooms', 'nights',
                                                                         'arrival_offset', 'rate', 'run_time', 'run_user']},
            'stream_seed_format': 'random.Random(f"{seed}:{stream}")', 'year': YEAR, 'dates_per_month': DATES_PER_MONTH,
            'date_rule': 'random.sample without replacement within each month, months in order',
            'occupied_rooms': [MIN_OCCUPIED, MAX_OCCUPIED], 'profile_rule': 'sample without replacement from all 500 sorted profile IDs',
            'room_rule': 'sample without replacement from the sorted 101-room inventory', 'stay_nights': [MIN_NIGHTS, MAX_NIGHTS],
            'arrival_rule': 'report night is a uniformly chosen night of the stay', 'snapshot_convention':
                'report runs late on the business day; in house means arrival_date <= report_date < departure_date',
            'run_time_window': '22:00:00-23:59:59 local', 'run_users': RUN_USERS, 'property_code': PROPERTY_CODE,
            'rate_rule': 'uniform over sorted 50 rate codes', 'market_segment_rule': 'one reference segment per rate code, drawn once',
            'reservation_status': 'In House for every row (in-house-only version of the reference layout)',
            'blank_columns': ['pending_status', 'additional_guests', 'company_name', 'add_on'],
        },
        'counts': counts, 'checks': checks,
        'sources': {'live_profiles_sha256': profile_hash, 'live_lookups_sha256': lookup_hash,
                    'profiles_export_sha256': file_hash(EXPORT), 'profiles_export_matches_live': export_matches(profiles),
                    'generator_sha256': file_hash(__file__),
                    'database': {k: v for k, v in connect_args(args).items() if k != 'options'}},
        'files': {'reports': 'reports.jsonl', 'lookup_snapshot': 'lookup_snapshot.json'},
        'reports_sha256': file_hash(out / 'reports.jsonl'),
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'batch_dir': str(out.relative_to(ROOT)), 'counts': counts, 'checks_passed': all(checks.values())}, indent=2))


def check(args):
    out = Path(args.check)
    profiles, rooms, rates = load_live(args)
    reports = [json.loads(line) for line in (out / 'reports.jsonl').read_text().splitlines()]
    manifest = json.loads((out / 'manifest.json').read_text())
    segments = json.loads((out / 'lookup_snapshot.json').read_text())['market_segments']
    checks, counts = validate(reports, profiles, rooms, rates, segments)
    checks['reports_hash_matches_manifest'] = file_hash(out / 'reports.jsonl') == manifest['reports_sha256']
    checks['live_profiles_unchanged'] = canonical_hash(profiles) == manifest['sources']['live_profiles_sha256']
    checks['live_lookups_unchanged'] = canonical_hash({'rooms': rooms, 'rates': rates}) == manifest['sources']['live_lookups_sha256']
    print(json.dumps({'checks': checks, 'counts': counts}, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
