"""Render populated registration (reservation) cards from a saved reservation batch.

Reads output/hotel_reservations/<batch>/reservations.jsonl and never redraws a
decision. Each primary guest's signature image from output/guest_signatures/
(keyed by person_id, hash-checked against its manifest) is placed on the Guest
Signature line; --no-signatures leaves the line blank. Writes fitted HTML and text-based PDFs, a per-card field file, and
validation results. Re-rendering an existing output folder requires --replace. --variant renders one
of the controlled text variants (see document_variants.py) into output/document_variants/<variant>/.

    python database/render_reservation_cards.py BATCH_DIR --pilot
    python database/render_reservation_cards.py BATCH_DIR
    python database/render_reservation_cards.py BATCH_DIR --variant lowercase
"""
import argparse
import base64
import hashlib
import html
import json
import re
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import document_variants as variants

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'html_templates' / 'registration_card.html'
OUT = ROOT / 'output' / 'reservation_cards'
SIGNATURES = ROOT / 'output' / 'guest_signatures'
RENDER_VERSION = 'registration-card-render-v2-signatures'
# Display label for the stored card-type code; the stored code is kept in the batch.
CARD_LABELS = {'amex': 'American Express', 'visa': 'Visa', 'mastercard': 'Mastercard', 'discover': 'Discover'}
OPTIONAL_BLANK = ['group', 'company_name', 'passport_place_of_issue', 'nationality', 'next_destination', 'guest_signature']
MIN_FONT_PT = 6.5
PLACEHOLDERS = re.compile(r'\b(None|null|N/A|undefined|nan)\b')

# Inputs become printable text in the same box; values shrink to fit instead of clipping.
VALUE_CSS = ('.field .value{display:block;width:100%;min-width:0;flex:1;padding:3px 0 0;color:#242424;'
             'font-family:Arial,Helvetica,sans-serif;font-size:9pt;font-weight:400;white-space:nowrap;overflow:visible;line-height:1.15}'
             '.signature .value{display:block;height:39px;width:100%;border-bottom:1px solid #555;'
             'font-family:Arial,Helvetica,sans-serif;font-size:12pt;font-weight:400;white-space:nowrap;position:relative}'
             # Ink sits on the line, a little above it, as a hand signature would.
             '.signature .ink{position:absolute;left:10px;bottom:-6px;height:46px;width:auto;max-width:95%;object-fit:contain}')

FIT_JS = """(minPt) => {
  const out = [];
  for (const el of document.querySelectorAll('.value')) {
    let pt = parseFloat(getComputedStyle(el).fontSize) * 0.75;
    while (el.scrollWidth > el.clientWidth + 0.5 && pt > minPt) { pt = Math.round((pt - 0.25) * 100) / 100; el.style.fontSize = pt + 'pt'; }
    out.push({name: el.dataset.field, text: el.textContent, font_pt: pt, overflow: el.scrollWidth > el.clientWidth + 0.5,
              shrunk: !!el.style.fontSize});
  }
  const sheet = document.querySelector('.sheet').getBoundingClientRect();
  return {fields: out, sheet_height_in: sheet.height / 96};
}"""


def us_date(iso):
    return date.fromisoformat(iso).strftime('%m/%d/%Y')


def usd(amount):
    return f'${Decimal(amount):,.2f}'


def phone(digits):
    # Same digits as stored; the hotel's own number uses this AAA-BBB-CCCC style.
    return f'{digits[:3]}-{digits[3:6]}-{digits[6:]}' if len(digits) == 10 else digits


def card_fields(r):
    """Template field name -> printed text. Blank optional fields are empty strings."""
    p = r['primary_profile']
    fields = {
        'confirmation_number': r['confirmation_number'],
        'arrival_date': us_date(r['arrival_date']), 'departure_date': us_date(r['departure_date']),
        'room_number': str(r['room']['room_number']), 'room_type': r['room']['room_type_code'],
        'total_room_rate': usd(r['total_room_rate']),
        'loyalty_number': p['loyalty_number'] or '', 'loyalty_tier': p['loyalty_tier'] or '',
        'nights': str(r['stay_nights']), 'adult_child': f"{r['adults']} / {r['children']}",
        'last_name': p['last_name'], 'first_name': p['first_name'],
        'phone_number': phone(p['full_phone_number']), 'email': p['email'],
        'address_1': ' '.join(x for x in (p['street_number'], p['street_name'], p['street_suffix']) if x),
        'address_2': p['unit_number'] or '', 'postal_code': p['zip_code'], 'city': p['city'], 'state': p['state'],
        'country': 'US', 'payment_method': CARD_LABELS.get(p['credit_card_type'], p['credit_card_type']),
        'passport_number': p['passport_number'],
        'car_license_plate': p['license_plate_number'] if p['has_car'] else '',
        'car_make_model': f"{p['vehicle_make']} {p['vehicle_model']}" if p['has_car'] else '',
    }
    fields.update({k: '' for k in OPTIONAL_BLANK})
    return fields


def signature_tag(png_path):
    data = base64.b64encode(Path(png_path).read_bytes()).decode()
    return f'<img class="ink" data-signature="guest" alt="" src="data:image/png;base64,{data}">'


def load_signatures(folder):
    """person_id -> png path, only for files whose bytes match the manifest hash."""
    rows = [json.loads(l) for l in (folder / 'manifest.jsonl').read_text().splitlines()]
    good, bad = {}, []
    for row in rows:
        path = folder / f"{row['person_id']}.png"
        if path.exists() and sha(path) == row['sha256']:
            good[row['person_id']] = path
        else:
            bad.append(row['person_id'])
    return good, bad


def populate(template, r, signature=None, variant=None):
    fields = variants.fields('card', card_fields(r), variant)
    seen = set()

    def replace(m):
        name = re.search(r'name="([^"]+)"', m.group(0)).group(1)
        if name not in fields:
            raise ValueError(f'Unmapped template input: {name}')
        seen.add(name)
        ink = signature_tag(signature) if name == 'guest_signature' and signature else ''
        return f'<output class="value" data-field="{name}">{html.escape(fields[name])}{ink}</output>'

    doc = re.sub(r'<input type="text"[^>]*>', replace, template)
    if seen != set(fields):
        raise ValueError(f'Template fields missing: {sorted(set(fields) - seen)}')
    doc = doc.replace('</style>', VALUE_CSS + '\n</style>', 1)
    doc = re.sub(r'<title>.*?</title>', f"<title>Registration Card {html.escape(r['reservation_id'])}</title>", doc, count=1)
    doc = re.sub(r'<!-- Blank template.*?-->', f"<!-- Populated from {html.escape(r['reservation_id'])} "
                 f"({html.escape(r['batch_id'])}) by {RENDER_VERSION}. Fictional data. -->", doc, count=1, flags=re.S)
    return doc, fields


def pilot_subset(records):
    """Small subset covering both branches of each varying field, plus the longest values."""
    picks = []

    def take(pred):
        for r in records:
            if pred(r):
                if r not in picks:
                    picks.append(r)
                return

    p = lambda r: r['primary_profile']
    for pred in [lambda r: p(r)['is_loyalty_member'], lambda r: not p(r)['is_loyalty_member'],
                 lambda r: p(r)['has_car'], lambda r: not p(r)['has_car'],
                 lambda r: r['additional_guest_selected'], lambda r: not r['additional_guest_selected'],
                 lambda r: r['stay_nights'] == 1, lambda r: r['stay_nights'] == 7,
                 lambda r: r['departure_date'][:4] != r['arrival_date'][:4], lambda r: bool(p(r)['unit_number'])]:
        take(pred)
    for key in ['address_1', 'city', 'car_make_model', 'last_name', 'first_name', 'loyalty_tier', 'total_room_rate']:
        longest = max(len(card_fields(r)[key]) for r in records)
        take(lambda r: len(card_fields(r)[key]) == longest)
    return sorted(picks, key=lambda r: r['sequence'])


def pdf_check(path, fields):
    from pypdf import PdfReader
    reader = PdfReader(path)
    text = '\n'.join(page.extract_text() or '' for page in reader.pages)
    flat = re.sub(r'\s+', ' ', text)
    missing = [k for k, v in fields.items() if v and re.sub(r'\s+', ' ', v) not in flat]
    return {'pages': len(reader.pages), 'missing_values': missing, 'placeholder_hits': PLACEHOLDERS.findall(flat)}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('batch_dir')
    ap.add_argument('--pilot', action='store_true', help='render a coverage subset into <batch>_pilot')
    ap.add_argument('--only', nargs='*', help='reservation IDs to render (into <batch>_selected)')
    ap.add_argument('--replace', action='store_true', help='allow replacing an existing output folder')
    ap.add_argument('--signatures', default=str(SIGNATURES), help='folder of <person_id>.png signatures with manifest.jsonl')
    ap.add_argument('--no-signatures', action='store_true', help='leave the Guest Signature line blank')
    ap.add_argument('--variant', choices=variants.VARIANTS, help='render a controlled text variant into its own folder')
    ap.add_argument('--chromium', help='Chromium executable path, if Playwright has no bundled browser')
    args = ap.parse_args()

    batch = Path(args.batch_dir).resolve()
    manifest = json.loads((batch / 'manifest.json').read_text())
    records = [json.loads(line) for line in (batch / 'reservations.jsonl').read_text().splitlines()]
    if sha(batch / 'reservations.jsonl') != manifest['reservations_sha256']:
        raise SystemExit('reservations.jsonl does not match its manifest hash; refusing to render.')
    subset = 'full'
    if args.pilot:
        records, subset = pilot_subset(records), 'pilot'
    elif args.only:
        records, subset = [r for r in records if r['reservation_id'] in set(args.only)], 'selected'
    out = variants.out_dir(OUT, args.variant) / (batch.name if subset == 'full' else f'{batch.name}_{subset}')
    if out.exists():
        if not args.replace:
            raise SystemExit(f'{out} exists; pass --replace to re-render it.')
        previous = out / 'fields.jsonl'
        previous_fields = {json.loads(l)['reservation_id']: json.loads(l)['fields'] for l in previous.read_text().splitlines()} if previous.exists() else {}
        shutil.rmtree(out)
    else:
        previous_fields = {}
    (out / 'html').mkdir(parents=True)
    (out / 'pdf').mkdir()
    template = TEMPLATE.read_text()
    signatures, bad_signatures = ({}, []) if args.no_signatures else load_signatures(Path(args.signatures))
    missing = sorted({r['primary_person_id'] for r in records} - set(signatures))
    if not args.no_signatures and missing:
        raise SystemExit(f'{len(missing)} primary guests have no hash-verified signature in {args.signatures}: {missing[:5]}')

    from playwright.sync_api import sync_playwright
    results, field_rows, changes = [], [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**({'executable_path': args.chromium} if args.chromium else {}))
        browser_version = browser.version
        page = browser.new_page()
        for r in records:
            signature = signatures.get(r['primary_person_id'])
            doc, fields = populate(template, r, signature, args.variant)
            doc, static = variants.template(doc, args.variant)
            page.set_content(doc, wait_until='load')
            page.emulate_media(media='print')
            shrunk_labels = variants.apply_case(page, args.variant)
            layout = page.evaluate(FIT_JS, variants.min_font(MIN_FONT_PT, args.variant))
            ink = page.evaluate("""() => { const i = document.querySelector('img[data-signature]'); if (!i) return null;
              const b = i.getBoundingClientRect(), s = document.querySelector('.signature').getBoundingClientRect();
              return {loaded: i.complete && i.naturalWidth > 0, inside: b.left >= s.left && b.right <= s.right + 0.5,
                      width_px: b.width, height_px: b.height}; }""")
            html_path, pdf_path = out / 'html' / f"{r['reservation_id']}.html", out / 'pdf' / f"{r['reservation_id']}.pdf"
            html_path.write_text(page.content())
            page.pdf(path=str(pdf_path), format='Letter', print_background=True, prefer_css_page_size=True)
            pdf = pdf_check(pdf_path, fields)
            change = variants.change_record(r['reservation_id'], 'card', args.variant, card_fields(r), fields, static)
            if args.variant:
                changes.append(change)
            dom = {f['name']: f for f in layout['fields']}
            results.append({
                'reservation_id': r['reservation_id'], 'html': str(html_path.relative_to(ROOT)), 'pdf': str(pdf_path.relative_to(ROOT)),
                'html_sha256': sha(html_path), 'pdf_sha256': sha(pdf_path), 'pdf_pages': pdf['pages'],
                'sheet_height_in': round(layout['sheet_height_in'], 3),
                'overflowing_fields': [n for n, f in dom.items() if f['overflow']],
                'shrunk_fields': {n: f['font_pt'] for n, f in dom.items() if f['shrunk']},
                'dom_text_mismatches': [n for n in fields if dom[n]['text'] != fields[n]],
                'pdf_missing_values': pdf['missing_values'], 'placeholder_hits': pdf['placeholder_hits'],
                'signature_file': str(signature.relative_to(ROOT)) if signature else None,
                'signature_sha256': sha(signature) if signature else None, 'signature_layout': ink,
                'variant_shrunk_fixed_text': shrunk_labels, 'variant_leftovers': variants.pdf_leftovers(pdf_path, args.variant, change),
            })
            field_rows.append({'reservation_id': r['reservation_id'], 'fields': fields})
        browser.close()

    with (out / 'fields.jsonl').open('w') as f:
        f.writelines(json.dumps(row, sort_keys=True) + '\n' for row in field_rows)
    if args.variant:
        with (out / 'changes.jsonl').open('w') as f:
            f.writelines(json.dumps(row) + '\n' for row in changes)
    by_id = {x['reservation_id']: x for x in results}
    checks = {
        'all_requested_rendered': len(results) == len(records) and all((ROOT / x['html']).exists() and (ROOT / x['pdf']).exists() for x in results),
        'one_page_each': all(x['pdf_pages'] == 1 for x in results),
        'no_overflowing_values': not any(x['overflowing_fields'] for x in results),
        'dom_text_matches_record': not any(x['dom_text_mismatches'] for x in results),
        'printed_values_extractable_from_pdf': not any(x['pdf_missing_values'] for x in results),
        'no_placeholder_text': not any(x['placeholder_hits'] for x in results),
        'optional_fields_blank': all(not row['fields'][k] for row in field_rows for k in OPTIONAL_BLANK),
        'nonmember_loyalty_blank': all(bool(row['fields']['loyalty_number']) == r['primary_profile']['is_loyalty_member']
                                       for row, r in zip(field_rows, records)),
        'noncar_vehicle_blank': all(bool(row['fields']['car_license_plate']) == r['primary_profile']['has_car']
                                    for row, r in zip(field_rows, records)),
        'phone_digits_match_profile': all(re.sub(r'\D', '', row['fields']['phone_number']) == r['primary_profile']['full_phone_number']
                                          for row, r in zip(field_rows, records)),
        'signatures_present_and_inside_line': all(
            (x['signature_layout'] is None) if args.no_signatures else
            bool(x['signature_layout'] and x['signature_layout']['loaded'] and x['signature_layout']['inside']) for x in results),
        'signature_matches_primary_guest': all(
            x['signature_file'] is None if args.no_signatures else Path(x['signature_file']).stem == r['primary_person_id']
            for x, r in zip(results, records)),
        'filenames_match_reservation_ids': all(Path(by_id[r['reservation_id']]['pdf']).stem == r['reservation_id'] for r in records),
    }
    if args.variant:
        checks['variant_applied_in_pdf'] = not any(x['variant_leftovers'] for x in results)
    if previous_fields:
        checks['rerender_fields_match_previous'] = all(previous_fields.get(row['reservation_id'], row['fields']) == row['fields'] for row in field_rows)
    validation = {
        'render_version': RENDER_VERSION, 'variant': args.variant, 'batch_id': manifest['batch_id'], 'subset': subset,
        'reservations_sha256': manifest['reservations_sha256'], 'template_sha256': sha(TEMPLATE),
        'renderer_sha256': sha(__file__), 'browser_version': browser_version,
        'min_font_pt': variants.min_font(MIN_FONT_PT, args.variant), 'card_labels': CARD_LABELS, 'checks': checks,
        'signatures': None if args.no_signatures else {'folder': args.signatures, 'manifest_sha256': sha(Path(args.signatures) / 'manifest.jsonl'),
                                                       'files_failing_hash': bad_signatures},
        'shrunk_field_counts': {k: sum(k in x['shrunk_fields'] for x in results) for k in sorted({k for x in results for k in x['shrunk_fields']})},
        'documents': results,
        'reproducibility': 'Semantic: fields.jsonl is regenerated identically from the batch. PDF bytes may differ (engine metadata).',
    }
    (out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    print(json.dumps({'output': str(out.relative_to(ROOT)), 'rendered': len(results), 'checks': checks,
                      'shrunk_field_counts': validation['shrunk_field_counts']}, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
