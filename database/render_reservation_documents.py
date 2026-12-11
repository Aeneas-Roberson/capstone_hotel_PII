"""Render guest folios and reservation confirmation emails from a saved reservation batch.

Companion to render_reservation_cards.py: reads output/hotel_reservations/<batch>/reservations.jsonl
and never redraws a stored decision. The few printed details the batch does not hold (email send
time, check-in/out clock times) come from a separate recorded seed keyed by reservation ID, so
re-renders are identical. Neither template has a signature spot, so no signatures are placed.
Folios are paginated from the rendered layout and carry real Page X / Y counters. Writes fitted
HTML and text-based PDFs, a per-document field file, and validation results (including checks
against the registration cards' fields.jsonl when present). Re-rendering requires --replace. --variant
renders one of the controlled text variants (see document_variants.py) into output/document_variants/<variant>/.

    python database/render_reservation_documents.py BATCH_DIR --pilot
    python database/render_reservation_documents.py BATCH_DIR
    python database/render_reservation_documents.py BATCH_DIR --variant lowercase
"""
import argparse
import hashlib
import html
import json
import random
import re
import shutil
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

import document_variants as variants
from render_reservation_cards import CARD_LABELS, MIN_FONT_PT, FIT_JS as CARD_FIT_JS, sha, pdf_check

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = {'folio': ROOT / 'html_templates' / 'guest_folio.html',
             'confirmation': ROOT / 'html_templates' / 'reservation_confirmation.html'}
OUTS = {'folio': ROOT / 'output' / 'guest_folios', 'confirmation': ROOT / 'output' / 'reservation_confirmations'}
CARDS = ROOT / 'output' / 'reservation_cards'
RENDER_VERSION = 'reservation-documents-render-v2'
# Printed details absent from the batch, drawn per reservation as random.Random(f"{seed}:{stream}:{reservation_id}").
DETAIL_SEED = 2026102811
EMAIL_LEAD_DAYS = (1, 90)            # confirmation sent this many days before arrival
EMAIL_HOURS = (7, 23)                # local send time window [start, end)
CHECK_IN_WINDOW = (16 * 60, 23 * 60)  # minutes after midnight, [start, end); hotel check-in is 4:00 pm
CHECK_OUT_WINDOW = (6 * 60, 12 * 60)  # hotel check-out is 12:00 pm
HOTEL_TZ = ZoneInfo('America/New_York')  # Springfield, Ohio
# IHG One Rewards: 10 base points per USD of room charge, plus the elite tier bonus.
POINTS_PER_USD = 10
TIER_BONUS = {'Club': Decimal('0'), 'Silver': Decimal('0.2'), 'Gold': Decimal('0.4'),
              'Platinum Elite': Decimal('0.6'), 'Diamond Elite': Decimal('1.0')}
RATE_PLAN = 'Best Flexible Rate'
# The registration card's early-departure fee; the confirmation template's inherited 25.00 USD is replaced to match.
EARLY_DEPARTURE_FEE = 50
CARD_FEE_TEXT = f'Early departure will be subject to a ${EARLY_DEPARTURE_FEE} Departure fee.'
FOLIO_SOURCE = 'RO'  # as printed on the reference folio (IMG_1860)
FOLIO_BLANK = ['company_name', 'company_tax_id', 'po_number', 'account_name', 'tax_fee_exempt_date',
               'travel_agent_iata', 'travel_agent_name']
STATE_NAMES = {
    'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California', 'CO': 'Colorado',
    'CT': 'Connecticut', 'DE': 'Delaware', 'DC': 'District of Columbia', 'FL': 'Florida', 'GA': 'Georgia',
    'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois', 'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas',
    'KY': 'Kentucky', 'LA': 'Louisiana', 'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts',
    'MI': 'Michigan', 'MN': 'Minnesota', 'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana',
    'NE': 'Nebraska', 'NV': 'Nevada', 'NH': 'New Hampshire', 'NJ': 'New Jersey', 'NM': 'New Mexico',
    'NY': 'New York', 'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma',
    'OR': 'Oregon', 'PA': 'Pennsylvania', 'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota',
    'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah', 'VT': 'Vermont', 'VA': 'Virginia', 'WA': 'Washington',
    'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming'}

# The template's inherited IHG employee-rate prose, replaced line for line with text for an
# ordinary public rate (the rate codes carry no description of their own).
RATE_PROSE = [
    ('Enjoy a discounted rate plus a 50 percent Food and Beverage discount when dining during your stay. Identification',
     'Flexible rate for your selected dates, quoted per room per night in USD. Taxes are not included in the'),
    ('required at check in. Maximum of 2 rooms per stay for no more than 7 nights. This booking will be deducted from the',
     'nightly rate and are listed separately in the summary of charges. The rate applies to the room type and'),
    ('annual allotment of 30 nights available to the employee.', 'number of guests shown in this confirmation.'),
    ('Exclusive rate for IHG Colleagues or their nominated Plus One.', 'Rate code {rate_code}: {nightly} USD per night.'),
    ('Enjoy a discounted rate plus a 50% Food &amp; Beverage discount when dining during your stay. Restrictions apply.',
     'Free cancellation until the deadline shown under Additional Hotel Information. Changes to dates, room type'),
    ('Identification required at check-in. Maximum of 2 rooms per stay for no more than 7 nights.',
     'or occupancy may change the rate.'),
    ('This booking will be deducted from the annual allotment of 30 nights available to the employee. For full details,',
     'Photo ID and the card used to guarantee this reservation are required at check-in. For full details,'),
    ('please refer to the IHG One Pass program terms.', 'please refer to the IHG One Rewards program terms.'),
]

FOLIO_CSS = (
    '.value{display:block;width:100%;min-width:0;padding:0 4px;min-height:19px;line-height:19px;color:#242b2e;'
    'font:inherit;white-space:nowrap;overflow:visible}'
    '.row{align-items:baseline}.row .value{flex:1}.date-range .value{display:inline-block;width:125px;font-weight:normal;text-align:left;vertical-align:baseline}'
    '.confirmation .value{display:inline-block;width:150px;text-align:left;vertical-align:baseline}'
    '.rewards .value{margin-bottom:5px}.value.additional{white-space:pre-wrap;height:70px}'
    '.transactions .value{min-height:21px;line-height:21px}'
    '.transactions td:last-child .value,.summary td:last-child .value{text-align:right}'
    '.footer-grid .value{width:74px;flex:0 0 74px}')
# The card's shrink-to-fit pass; the folio's page element is .page rather than the card's .sheet.
FIT_JS = CARD_FIT_JS.replace("querySelector('.sheet')", "querySelector('.page')")
CONFIRMATION_CSS = '.line .value{font:inherit;color:inherit}'

# Moves transaction rows that would reach the footer onto continuation pages (header, title and
# column headings repeated), keeps the summary after the last row, then writes Page X / Y.
PAGINATE_JS = """() => {
  const first = document.querySelector('.page');
  const blank = first.cloneNode(true);
  blank.querySelectorAll('.details').forEach(e => e.remove());
  blank.querySelector('.summary').remove();
  blank.querySelector('.transactions tbody').replaceChildren();
  const limit = p => p.querySelector('.bottom').getBoundingClientRect().top - 10;
  let page = first;
  for (let guard = 0; guard < 20; guard++) {
    const lim = limit(page), rows = [...page.querySelectorAll('.transactions tbody tr')];
    const summary = page.querySelector('.summary');
    let cut = rows.findIndex(r => r.getBoundingClientRect().bottom > lim);
    if (cut === -1) {
      if (summary.getBoundingClientRect().bottom <= lim) break;
      cut = Math.max(rows.length - 2, 1);  // never leave the summary alone on a page
    }
    const next = blank.cloneNode(true);
    page.after(next);
    const body = next.querySelector('.transactions tbody');
    rows.slice(cut).forEach(r => body.appendChild(r));
    next.querySelector('.transactions').after(summary);
    page = next;
  }
  const pages = [...document.querySelectorAll('.page')];
  pages.forEach((p, i) => { p.querySelector('.page-count').textContent = `Page ${i + 1} / ${pages.length}`; });
  return pages.map(p => {
    const lim = p.querySelector('.bottom').getBoundingClientRect().top, s = p.querySelector('.summary');
    const rows = [...p.querySelectorAll('.transactions tbody tr')];
    return {rows: rows.length, has_headings: p.querySelectorAll('.transactions thead th').length === 4,
            content_clear_of_footer: rows.every(r => r.getBoundingClientRect().bottom <= lim) &&
                                     (!s || s.getBoundingClientRect().bottom <= lim),
            has_summary: !!s, indicator: p.querySelector('.page-count').textContent};
  });
}"""

CONFIRMATION_LAYOUT_JS = """() => [...document.querySelectorAll('.page')].map(p => {
  const b = p.getBoundingClientRect(), right = b.right - 40;
  return {lines_past_margin: [...p.querySelectorAll('.line')].filter(l => l.getBoundingClientRect().right > right)
                               .map(l => l.textContent)};
})"""


def d(iso):
    return date.fromisoformat(iso)


def usd_folio(amount):
    amount = Decimal(amount)
    return f"{'-' if amount < 0 else ''}USD{abs(amount):,.2f}"


def usd_email(amount):
    return f'{Decimal(amount):,.2f} USD'


def short_date(day):  # 14 Nov 2025, as in the reference email
    return f'{day.day} {day:%b %Y}'


def long_date(day):  # 14 November, 2025
    return f'{day.day} {day:%B}, {day.year}'


def clock(minutes):
    return time(minutes // 60, minutes % 60).strftime('%I:%M %p')


def stream(name, r):
    return random.Random(f"{DETAIL_SEED}:{name}:{r['reservation_id']}")


def details(r):
    """Printed values not stored on the reservation record, reproducible from DETAIL_SEED."""
    rng = stream('email_sent', r)
    lead = rng.randint(*EMAIL_LEAD_DAYS)
    seconds = rng.randrange(EMAIL_HOURS[0] * 3600, EMAIL_HOURS[1] * 3600)
    sent = datetime.combine(d(r['arrival_date']) - timedelta(days=lead), time()) + timedelta(seconds=seconds)
    return {'email_sent': sent.replace(tzinfo=HOTEL_TZ), 'email_lead_days': lead,
            'check_in_minutes': stream('check_in_time', r).randrange(*CHECK_IN_WINDOW),
            'check_out_minutes': stream('check_out_time', r).randrange(*CHECK_OUT_WINDOW)}


def estimated_points(r):
    tier = r['primary_profile']['loyalty_tier']
    if not tier:
        return ''
    points = (Decimal(r['room_subtotal']) * POINTS_PER_USD * (1 + TIER_BONUS[tier])).quantize(Decimal(1), ROUND_HALF_UP)
    return f'{points:,}'


def confirmation_fields(r):
    p, x = r['primary_profile'], details(r)
    arrival, departure = d(r['arrival_date']), d(r['departure_date'])
    deadline = arrival - timedelta(days=1)
    return {
        'guest_email': p['email'], 'guest_email_2': p['email'],
        'email_date': x['email_sent'].strftime('%a, %d %b %Y %H:%M:%S %z'),
        'email_subject': f"Your reservation at Holiday Inn-Springfield is confirmed. #{r['confirmation_number']} - {short_date(arrival)}",
        'loyalty_tier': p['loyalty_tier'] or '', 'guest_first_name': p['first_name'],
        'confirmation_number_2': r['confirmation_number'],
        'arrival_date_2': short_date(arrival), 'departure_date': short_date(departure),
        'room_count': '1', 'adult_count': str(r['adults']), 'guest_full_name': f"{p['first_name']} {p['last_name']}",
        'room_type': f"1 {r['room']['room_type_name']}", 'rate_plan': RATE_PLAN, 'nights': str(r['stay_nights']),
        'room_subtotal': usd_email(r['room_subtotal']), 'tax_total': usd_email(r['tax_total']),
        'total_charges': usd_email(r['stay_total']),
        'tax_start_date': long_date(arrival), 'tax_end_date': long_date(departure),
        'estimated_points': estimated_points(r),
        'cancellation_deadline': f'{deadline:%A}, {long_date(deadline)}', 'cancellation_deadline_repeat_2': long_date(deadline),
    }


def folio_transactions(r):
    rows = []
    for n in r['nightly_charges']:
        day = d(n['date']).strftime('%b %d, %Y')
        rows += [(day, 'Charge', 'Accommodation', n['room_charge']), (day, 'Tax', 'City Tax', n['city_tax']),
                 (day, 'Tax', 'State Tax', n['state_tax']), (day, 'Tax', 'Occupancy Tax', n['occupancy_tax'])]
    card = r['primary_profile']['credit_card_type']
    rows.append((d(r['departure_date']).strftime('%b %d, %Y'), 'Payment', CARD_LABELS.get(card, card),
                 str(-Decimal(r['stay_total']))))
    return rows


def folio_fields(r):
    p, x, a = r['primary_profile'], details(r), r['additional_guest']
    street = ' '.join(v for v in (p['street_number'], p['street_name'], p['street_suffix']) if v)
    fields = {
        'date_range': f"{r['arrival_date']} - {r['departure_date']}", 'confirmation_number': r['confirmation_number'],
        'guest_name': f"{p['last_name']} {p['first_name']}",
        'address': f"{street} #{p['unit_number']}" if p['unit_number'] else street,
        'city_state_zip': f"{p['city']} {STATE_NAMES[p['state']]} {p['zip_code']}", 'country': 'US',
        'additional_guests': f"{a['last_name']} {a['first_name']}" if a else '',
        'loyalty_tier': p['loyalty_tier'] or '', 'loyalty_number': p['loyalty_number'] or '',
        'check_in_date': d(r['arrival_date']).strftime('%b %d, %Y'), 'check_out_date': d(r['departure_date']).strftime('%b %d, %Y'),
        'room': f"{r['room']['room_type_code']} - {r['room']['room_number']}", 'source': FOLIO_SOURCE,
        'guests': f"{r['adults']}/{r['children']}", 'tax_fee_exemption': 'NO',
        'accommodation': usd_folio(r['room_subtotal']), 'city_tax': usd_folio(r['city_tax_total']),
        'state_tax': usd_folio(r['state_tax_total']), 'occupancy_tax': usd_folio(r['occupancy_tax_total']),
        'payments': usd_folio(-Decimal(r['stay_total'])), 'folio_balance': usd_folio('0'),
        'check_in_time': clock(x['check_in_minutes']), 'check_out_time': clock(x['check_out_minutes']),
    }
    fields.update({k: '' for k in FOLIO_BLANK})
    for i, (day, kind, desc, amount) in enumerate(folio_transactions(r), 1):
        fields.update({f'charge_{i}_date': day, f'charge_{i}_type': kind, f'charge_{i}_description': desc,
                       f'charge_{i}_amount': usd_folio(amount)})
    return fields


def must_replace(doc, old, new, count=1):
    if doc.count(old) != count:
        raise ValueError(f'Expected {count} occurrence(s) of template text: {old[:60]}')
    return doc.replace(old, new)


def fill_inputs(doc, fields, tag):
    seen = set()

    def replace(m):
        name = re.search(r'name="([^"]+)"', m.group(0)).group(1)
        if name not in fields:
            raise ValueError(f'Unmapped template input: {name}')
        seen.add(name)
        extra = ' additional' if m.group(0).startswith('<textarea') else ''
        return f'<{tag} class="value{extra}" data-field="{name}">{html.escape(fields[name])}</{tag}>'

    doc = re.sub(r'<input type="text"[^>]*>|<textarea[^>]*>\s*</textarea>', replace, doc)
    if seen != set(fields):
        raise ValueError(f'Template fields missing: {sorted(set(fields) - seen)}')
    return doc


def label(doc, r, title):
    doc = re.sub(r'<title>.*?</title>', f"<title>{title} {html.escape(r['reservation_id'])}</title>", doc, count=1)
    note = f"<!-- Populated from {html.escape(r['reservation_id'])} ({html.escape(r['batch_id'])}) by {RENDER_VERSION}. Fictional data. -->"
    return doc.replace('<body>', '<body>' + note, 1)


def populate_folio(template, r, variant=None):
    fields = variants.fields('folio', folio_fields(r), variant)
    cells = lambda i: ''.join(f'<td><input type="text" name="charge_{i}_{c}"></td>' for c in ('date', 'type', 'description', 'amount'))
    rows = ''.join(f'<tr>{cells(i)}</tr>' for i in range(1, len(folio_transactions(r)) + 1))
    doc, n = re.subn(r'(<table class="transactions">.*?<tbody>).*?(</tbody>)', rf'\g<1>{rows}\g<2>', template, count=1, flags=re.S)
    if n != 1:
        raise ValueError('Transaction table not found')
    doc = must_replace(doc, '<tr class="total">', '<tr class=""><td>Payments</td><td><input type="text" name="payments"></td></tr><tr class="total">')
    doc = fill_inputs(doc, fields, 'output')
    doc = doc.replace('</style>', FOLIO_CSS + '</style>', 1)
    return label(doc, r, 'Guest Folio'), fields


def populate_confirmation(template, r, variant=None):
    fields = variants.fields('confirmation', confirmation_fields(r), variant)
    doc = must_replace(template, 'Holiday Inn confirmation | Blank template', 'Holiday Inn confirmation', count=4)
    for old, new in RATE_PROSE:
        doc = must_replace(doc, f'>{old}</div>', '>' + html.escape(new.format(
            rate_code=r['rate']['rate_code'], nightly=f"{Decimal(r['rate']['nightly_room_rate']):,.2f}"), quote=False) + '</div>')
    # Copyright follows the send year; the promotion follows the stay year so it never ends before the stay's year.
    doc = must_replace(doc, '>31, 2026.</div>', f">31, {r['arrival_date'][:4]}.</div>")
    doc = must_replace(doc, '>(c) 2026 IHG,', f">(c) {details(r)['email_sent'].year} IHG,")
    doc = must_replace(doc, '>25.00 USD</div>', f'>{EARLY_DEPARTURE_FEE:.2f} USD</div>')
    doc = must_replace(doc, '>Privacy Statement .</div>', '>Privacy Statement.</div>')
    if r['stay_nights'] == 1:
        doc = must_replace(doc, 'style="width:28pt"> nights stay', 'style="width:28pt"> night stay')
    doc = fill_inputs(doc, fields, 'output')
    doc = doc.replace('</style>', CONFIRMATION_CSS + '</style>', 1)
    return label(doc, r, 'Reservation Confirmation'), fields


def pilot_subset(records):
    """Covers every stay length, both branches of each varying field, each tier and card brand."""
    picks = []

    def take(pred):
        hit = next((r for r in records if pred(r)), None)
        if hit and hit not in picks:
            picks.append(hit)

    p = lambda r: r['primary_profile']
    for n in range(1, 8):
        take(lambda r: r['stay_nights'] == n)
    for tier in [None, *TIER_BONUS]:
        take(lambda r: p(r)['loyalty_tier'] == tier)
    for brand in CARD_LABELS:
        take(lambda r: p(r)['credit_card_type'] == brand)
    for pred in [lambda r: r['additional_guest_selected'], lambda r: not r['additional_guest_selected'],
                 lambda r: r['departure_date'][:4] != r['arrival_date'][:4], lambda r: bool(p(r)['unit_number']),
                 lambda r: details(r)['email_sent'].year != int(r['arrival_date'][:4])]:
        take(pred)
    for key, fn in [('address', folio_fields), ('city_state_zip', folio_fields), ('guest_name', folio_fields),
                    ('guest_email', confirmation_fields), ('room_type', confirmation_fields)]:
        longest = max(len(fn(r)[key]) for r in records)
        take(lambda r: len(fn(r)[key]) == longest)
    return sorted(picks, key=lambda r: r['sequence'])


def money_checks(r, fields):
    rows = [Decimal(re.sub(r'[^\d.-]', '', fields[k])) for k in fields if re.fullmatch(r'charge_\d+_amount', k)]
    charges, payments = sum(x for x in rows if x > 0), sum(x for x in rows if x < 0)
    parse = lambda k: Decimal(re.sub(r'[^\d.-]', '', fields[k]))
    summary = sum(parse(k) for k in ('accommodation', 'city_tax', 'state_tax', 'occupancy_tax'))
    return (charges == summary == Decimal(r['stay_total']) and -payments == charges
            and parse('payments') == payments and parse('folio_balance') == summary + payments == 0
            and len(rows) == 4 * r['stay_nights'] + 1)


def cross_checks(kind, records, field_rows, batch_name):
    """Shared values against the registration cards rendered from the same batch."""
    rows = {}
    for folder in (CARDS / batch_name, CARDS / f'{batch_name}_pilot'):
        if (folder / 'fields.jsonl').exists():
            for line in (folder / 'fields.jsonl').read_text().splitlines():
                row = json.loads(line)
                rows.setdefault(row['reservation_id'], row['fields'])
    pairs = [(rows.get(r['reservation_id']), f['fields']) for r, f in zip(records, field_rows)]
    if any(c is None for c, _ in pairs):
        return {'cards_available': False}
    mdy = lambda s: datetime.strptime(s, '%m/%d/%Y').date()
    if kind == 'folio':
        same = lambda c, f: (c['confirmation_number'] == f['confirmation_number']
                             and mdy(c['arrival_date']) == datetime.strptime(f['check_in_date'], '%b %d, %Y').date()
                             and mdy(c['departure_date']) == datetime.strptime(f['check_out_date'], '%b %d, %Y').date()
                             and f['room'] == f"{c['room_type']} - {c['room_number']}"
                             and f['guest_name'] == f"{c['last_name']} {c['first_name']}"
                             and f['guests'] == c['adult_child'].replace(' ', '')
                             and (c['loyalty_number'], c['loyalty_tier']) == (f['loyalty_number'], f['loyalty_tier'])
                             and '-' + c['total_room_rate'].replace('$', 'USD') == f['payments']
                             and c['payment_method'] == f[f"charge_{4 * int(c['nights']) + 1}_description"])
    else:
        same = lambda c, f: (c['confirmation_number'] == f['confirmation_number_2']
                             and mdy(c['arrival_date']) == datetime.strptime(f['arrival_date_2'], '%d %b %Y').date()
                             and mdy(c['departure_date']) == datetime.strptime(f['departure_date'], '%d %b %Y').date()
                             and c['email'] == f['guest_email'] == f['guest_email_2'] and c['nights'] == f['nights']
                             and f['guest_full_name'] == f"{c['first_name']} {c['last_name']}"
                             and c['adult_child'].split(' / ')[0] == f['adult_count'] and c['loyalty_tier'] == f['loyalty_tier']
                             and c['total_room_rate'].lstrip('$') + ' USD' == f['total_charges'])
    return {'cards_available': True, 'shared_fields_match_cards': all(same(c, f) for c, f in pairs)}


def render(kind, records, args, manifest, batch, subset, browser):
    out = variants.out_dir(OUTS[kind], args.variant) / (batch.name if subset == 'full' else f'{batch.name}_{subset}')
    previous_fields = {}
    if out.exists():
        if not args.replace:
            raise SystemExit(f'{out} exists; pass --replace to re-render it.')
        if (out / 'fields.jsonl').exists():
            previous_fields = {json.loads(l)['reservation_id']: json.loads(l)['fields'] for l in (out / 'fields.jsonl').read_text().splitlines()}
        shutil.rmtree(out)
    (out / 'html').mkdir(parents=True)
    (out / 'pdf').mkdir()
    template = TEMPLATES[kind].read_text()
    populate = populate_folio if kind == 'folio' else populate_confirmation
    clean_fields = folio_fields if kind == 'folio' else confirmation_fields
    v = lambda s: variants.text(s, args.variant)
    page = browser.new_page()
    # field_rows hold the printed values (written out); clean_rows the record's values, for the logic checks.
    results, field_rows, clean_rows, changes = [], [], [], []
    for r in records:
        doc, fields = populate(template, r, args.variant)
        doc, static = variants.template(doc, args.variant)
        change = variants.change_record(r['reservation_id'], kind, args.variant, clean_fields(r), fields, static)
        page.set_content(doc, wait_until='load')
        page.emulate_media(media='print')
        shrunk_labels = variants.apply_case(page, args.variant)
        fit = page.evaluate(FIT_JS, variants.min_font(MIN_FONT_PT, args.variant)) if kind == 'folio' else None
        shrunk_lines = variants.shrink_lines(page, args.variant, 40) if kind == 'confirmation' else []
        layout = page.evaluate(PAGINATE_JS if kind == 'folio' else CONFIRMATION_LAYOUT_JS)
        variants.apply_case(page, args.variant)  # page counters written by pagination
        html_path, pdf_path = out / 'html' / f"{r['reservation_id']}.html", out / 'pdf' / f"{r['reservation_id']}.pdf"
        html_path.write_text(page.content())
        page.pdf(path=str(pdf_path), format='Letter', print_background=True, prefer_css_page_size=True)
        pdf = pdf_check(pdf_path, fields)
        from pypdf import PdfReader
        page_texts = [re.sub(r'\s+', ' ', pg.extract_text() or '') for pg in PdfReader(pdf_path).pages]
        row = {'reservation_id': r['reservation_id'], 'html': str(html_path.relative_to(ROOT)), 'pdf': str(pdf_path.relative_to(ROOT)),
               'html_sha256': sha(html_path), 'pdf_sha256': sha(pdf_path), 'pdf_pages': pdf['pages'],
               'pdf_missing_values': pdf['missing_values'], 'placeholder_hits': pdf['placeholder_hits'],
               'variant_shrunk_fixed_text': shrunk_labels, 'variant_leftovers': variants.pdf_leftovers(pdf_path, args.variant, change)}
        if kind == 'folio':
            dom = {}
            for f in fit['fields']:
                dom.setdefault(f['name'], f)
            row.update({'stay_nights': r['stay_nights'], 'transaction_rows': 4 * r['stay_nights'] + 1, 'pages': layout,
                        'pdf_page_indicators_ok': len(page_texts) == len(layout) and all(
                            v(f'Page {i} / {len(layout)}') in t for i, t in enumerate(page_texts, 1)),
                        'overflowing_fields': sorted(n for n, f in dom.items() if f['overflow']),
                        'shrunk_fields': {n: f['font_pt'] for n, f in dom.items() if f['shrunk']},
                        'dom_text_mismatches': [n for n in fields if dom[n]['text'] != fields[n]],
                        'money_reconciles': money_checks(r, clean_fields(r))})
        else:
            x = details(r)
            row['pdf_text'] = ' '.join(page_texts)
            row.update({'variant_shrunk_lines': shrunk_lines, 'lines_past_margin': [l for pg in layout for l in pg['lines_past_margin']],
                        'email_sent': x['email_sent'].isoformat(), 'email_lead_days': x['email_lead_days']})
        results.append(row)
        field_rows.append({'reservation_id': r['reservation_id'], 'fields': fields})
        clean_rows.append({'reservation_id': r['reservation_id'], 'fields': clean_fields(r)})
        changes.append(change)
    page.close()

    with (out / 'fields.jsonl').open('w') as f:
        f.writelines(json.dumps(row, sort_keys=True) + '\n' for row in field_rows)
    if args.variant:
        with (out / 'changes.jsonl').open('w') as f:
            f.writelines(json.dumps(row) + '\n' for row in changes)
    printed_rows, field_rows = field_rows, clean_rows
    checks = {
        'all_requested_rendered': len(results) == len(records) and all((ROOT / x['html']).exists() and (ROOT / x['pdf']).exists() for x in results),
        'printed_values_extractable_from_pdf': not any(x['pdf_missing_values'] for x in results),
        'no_placeholder_text': not any(x['placeholder_hits'] for x in results),
        'filenames_match_reservation_ids': all(Path(x['pdf']).stem == r['reservation_id'] for x, r in zip(results, records)),
        'confirmation_number_matches_record': all(
            f['fields']['confirmation_number' if kind == 'folio' else 'confirmation_number_2'] == r['confirmation_number']
            for f, r in zip(field_rows, records)),
        'nonmember_loyalty_blank': all(bool(f['fields']['loyalty_tier']) == r['primary_profile']['is_loyalty_member']
                                       for f, r in zip(field_rows, records)),
    }
    if kind == 'folio':
        checks.update({
            'pdf_pages_match_layout': all(x['pdf_pages'] == len(x['pages']) for x in results),
            'page_indicators_actual_in_pdf': all(x['pdf_page_indicators_ok'] for x in results),
            'headings_on_every_page': all(p['has_headings'] for x in results for p in x['pages']),
            'rows_and_summary_clear_of_footer': all(p['content_clear_of_footer'] for x in results for p in x['pages']),
            'summary_once_on_last_page': all([p['has_summary'] for p in x['pages']] == [False] * (len(x['pages']) - 1) + [True] for x in results),
            'transaction_rows_match_nights': all(sum(p['rows'] for p in x['pages']) == x['transaction_rows'] for x in results),
            'charges_taxes_payment_balance_reconcile': all(x['money_reconciles'] for x in results),
            'no_overflowing_values': not any(x['overflowing_fields'] for x in results),
            'dom_text_matches_record': not any(x['dom_text_mismatches'] for x in results),
            'additional_guest_matches_record': all(bool(f['fields']['additional_guests']) == r['additional_guest_selected']
                                                   for f, r in zip(field_rows, records)),
            'optional_fields_blank': all(not f['fields'][k] for f in field_rows for k in FOLIO_BLANK),
        })
    else:
        checks.update({
            'four_pages_each': all(x['pdf_pages'] == 4 for x in results),
            'early_departure_fee_matches_card': CARD_FEE_TEXT in (ROOT / 'html_templates' / 'registration_card.html').read_text()
                and all(v(f'Early departure fee: {EARLY_DEPARTURE_FEE:.2f} USD') in x['pdf_text'] for x in results),
            'promotion_year_is_stay_year': all(v(f"Dec 31, {r['arrival_date'][:4]}.") in x['pdf_text'] for x, r in zip(results, records)),
            'no_lines_past_right_margin': not any(x['lines_past_margin'] for x in results),
            'email_sent_before_arrival': all(date.fromisoformat(x['email_sent'][:10]) < d(r['arrival_date']) for x, r in zip(results, records)),
            'total_charges_is_subtotal_plus_tax': all(Decimal(r['room_subtotal']) + Decimal(r['tax_total']) == Decimal(r['stay_total'])
                                                      == Decimal(r['total_room_rate']) for r in records),
            'points_only_for_members': all(bool(f['fields']['estimated_points']) == r['primary_profile']['is_loyalty_member']
                                           for f, r in zip(field_rows, records)),
        })
    checks.update({k: v for k, v in cross_checks(kind, records, field_rows, batch.name).items() if k != 'cards_available'})
    if args.variant:
        checks['variant_applied_in_pdf'] = not any(x['variant_leftovers'] for x in results)
    if previous_fields:
        checks['rerender_fields_match_previous'] = all(previous_fields.get(f['reservation_id'], f['fields']) == f['fields'] for f in printed_rows)
    validation = {
        'render_version': RENDER_VERSION, 'variant': args.variant, 'document': kind, 'batch_id': manifest['batch_id'], 'subset': subset,
        'reservations_sha256': manifest['reservations_sha256'], 'template_sha256': sha(TEMPLATES[kind]),
        'renderer_sha256': sha(__file__), 'browser_version': browser.version,
        'settings': {'detail_seed': DETAIL_SEED, 'detail_stream_format': 'random.Random(f"{seed}:{stream}:{reservation_id}")',
                     'email_lead_days': EMAIL_LEAD_DAYS, 'email_hours': EMAIL_HOURS, 'hotel_timezone': str(HOTEL_TZ),
                     'check_in_window_minutes': CHECK_IN_WINDOW, 'check_out_window_minutes': CHECK_OUT_WINDOW,
                     'points_per_usd': POINTS_PER_USD, 'tier_bonus': {k: str(v) for k, v in TIER_BONUS.items()},
                     'rate_plan': RATE_PLAN, 'folio_source': FOLIO_SOURCE, 'card_labels': CARD_LABELS,
                     'signatures': 'none: neither template has a signature spot'},
        'cross_document': cross_checks(kind, records, field_rows, batch.name),
        'checks': checks, 'documents': results,
        'reproducibility': 'Semantic: fields.jsonl is regenerated identically from the batch. PDF bytes may differ (engine metadata).',
    }
    if kind == 'folio':
        validation['page_count_distribution'] = {str(n): sum(len(x['pages']) == n for x in results) for n in sorted({len(x['pages']) for x in results})}
        validation['shrunk_field_counts'] = {k: sum(k in x['shrunk_fields'] for x in results) for k in sorted({k for x in results for k in x['shrunk_fields']})}
    for x in results:
        x.pop('pdf_text', None)
    (out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    summary = {'output': str(out.relative_to(ROOT)), 'rendered': len(results), 'checks': checks}
    if kind == 'folio':
        summary['page_count_distribution'] = validation['page_count_distribution']
    print(json.dumps(summary, indent=2))
    return all(checks.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('batch_dir')
    ap.add_argument('--document', choices=['folio', 'confirmation', 'both'], default='both')
    ap.add_argument('--pilot', action='store_true', help='render a coverage subset into <batch>_pilot')
    ap.add_argument('--only', nargs='*', help='reservation IDs to render (into <batch>_selected)')
    ap.add_argument('--replace', action='store_true', help='allow replacing an existing output folder')
    ap.add_argument('--variant', choices=variants.VARIANTS, help='render a controlled text variant into its own folder')
    ap.add_argument('--chromium', help='Chromium executable path, if Playwright has no bundled browser')
    args = ap.parse_args()

    batch = Path(args.batch_dir).resolve()
    manifest = json.loads((batch / 'manifest.json').read_text())
    if sha(batch / 'reservations.jsonl') != manifest['reservations_sha256']:
        raise SystemExit('reservations.jsonl does not match its manifest hash; refusing to render.')
    records = [json.loads(line) for line in (batch / 'reservations.jsonl').read_text().splitlines()]
    subset = 'full'
    if args.pilot:
        records, subset = pilot_subset(records), 'pilot'
    elif args.only:
        records, subset = [r for r in records if r['reservation_id'] in set(args.only)], 'selected'
    kinds = ['folio', 'confirmation'] if args.document == 'both' else [args.document]

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**({'executable_path': args.chromium} if args.chromium else {}))
        ok = [render(kind, records, args, manifest, batch, subset, browser) for kind in kinds]
        browser.close()
    if not all(ok):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
