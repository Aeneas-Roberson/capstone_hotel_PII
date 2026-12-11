"""Render Today's Guests reports from a saved report batch.

Reads output/hotel_reports/<batch>/reports.jsonl (from generate_todays_guests.py) and never redraws
a decision. Rows are sorted by guest name as in the reference report, paginated from the rendered
layout with the column headings repeated and real Page X / Y counters. Writes HTML and text-based
PDFs, a per-report field file, and validation results. Re-rendering requires --replace. --variant renders
one of the controlled text variants (see document_variants.py) into output/document_variants/<variant>/.

    python database/render_todays_guests.py BATCH_DIR --pilot
    python database/render_todays_guests.py BATCH_DIR
    python database/render_todays_guests.py BATCH_DIR --variant lowercase
"""
import argparse
import html
import json
import re
import shutil
from datetime import date, time
from pathlib import Path

import document_variants as variants
from render_reservation_cards import PLACEHOLDERS, sha

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'html_templates' / 'todays_guests.html'
OUT = ROOT / 'output' / 'todays_guests_reports'
RENDER_VERSION = 'todays-guests-render-v2'
COLUMNS = ['guest_name', 'first_name', 'last_name', 'loyalty_tier', 'reservation_status', 'pending_status', 'room_type',
           'room_number', 'additional_guests', 'arrival_date', 'departure_date', 'rate_plan', 'company_name', 'add_on',
           'market_segment']
BLANK_COLUMNS = ['pending_status', 'additional_guests', 'company_name', 'add_on']
# No ligatures: Helvetica's fi/fl glyphs would extract as single characters and break names in the PDF text.
VALUE_CSS = 'body{font-variant-ligatures:none}.value{display:block;min-height:9pt}.run .value{display:inline}.property .value{display:inline}'

# Moves rows that would reach the footer onto continuation pages (column headings repeated, no
# letterhead or title bar, as in the reference), then writes Page X / Y.
# Cells wrap only between words. A single word wider than its column (e.g. HIGGINBOTHAM) shrinks
# that cell's text until it fits, rather than breaking mid-word.
MIN_FONT_PT = 5
FIT_JS = """(minPt) => {
  const shrunk = [];
  for (const el of document.querySelectorAll('.report td .value')) {
    let pt = parseFloat(getComputedStyle(el).fontSize) * 0.75;
    while (el.scrollWidth > el.clientWidth + 0.5 && pt > minPt) { pt = Math.round((pt - 0.25) * 100) / 100; el.style.fontSize = pt + 'pt'; }
    if (el.style.fontSize) shrunk.push({field: el.dataset.field, text: el.textContent, font_pt: pt});
  }
  return shrunk;
}"""

# Words whose glyphs land on more than one line box, in any cell or heading.
BROKEN_WORDS_JS = """() => {
  const out = [];
  for (const cell of document.querySelectorAll('.report td, .report th')) {
    const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      for (const m of node.data.matchAll(/\\S+/g)) {
        const range = document.createRange();
        range.setStart(node, m.index); range.setEnd(node, m.index + m[0].length);
        const tops = new Set([...range.getClientRects()].map(r => Math.round(r.top)));
        if (tops.size > 1) out.push(m[0]);
      }
    }
  }
  return out;
}"""

PAGINATE_JS = """() => {
  const first = document.querySelector('.page');
  const blank = first.cloneNode(true);
  blank.querySelector('header').remove();
  blank.querySelector('h1').remove();
  blank.querySelector('tr.bar').remove();
  blank.querySelector('.report tbody').replaceChildren();
  let page = first;
  for (let guard = 0; guard < 40; guard++) {
    const lim = page.querySelector('.bottom').getBoundingClientRect().top - 6;
    const rows = [...page.querySelectorAll('.report tbody tr')];
    const cut = rows.findIndex(r => r.getBoundingClientRect().bottom > lim);
    if (cut === -1) break;
    const next = blank.cloneNode(true);
    page.after(next);
    const body = next.querySelector('.report tbody');
    rows.slice(cut).forEach(r => body.appendChild(r));
    page = next;
  }
  const pages = [...document.querySelectorAll('.page')];
  pages.forEach((p, i) => { p.querySelector('.page-count').textContent = `Page ${i + 1} / ${pages.length}`; });
  const cells = [...document.querySelectorAll('.report td, .report th')];
  return {pages: pages.map(p => {
    const lim = p.querySelector('.bottom').getBoundingClientRect().top;
    const rows = [...p.querySelectorAll('.report tbody tr')];
    return {rows: rows.length, has_headings: p.querySelectorAll('.report tr.cols th').length === 15,
            rows_clear_of_footer: rows.every(r => r.getBoundingClientRect().bottom <= lim),
            indicator: p.querySelector('.page-count').textContent};
  }), overflowing_cells: cells.filter(c => c.scrollWidth > c.clientWidth + 0.5).map(c => c.textContent)};
}"""


def short_date(iso):  # 20-Oct-26, as in the reference
    return date.fromisoformat(iso).strftime('%d-%b-%y')


def row_fields(g):
    p = g['profile']
    values = {
        'guest_name': f"{p['last_name']} {p['first_name']}".upper(), 'first_name': p['first_name'], 'last_name': p['last_name'],
        'loyalty_tier': p['loyalty_tier'] or '', 'reservation_status': g['reservation_status'],
        'room_type': g['room']['room_type_code'], 'room_number': str(g['room']['room_number']),
        'arrival_date': short_date(g['arrival_date']), 'departure_date': short_date(g['departure_date']),
        'rate_plan': g['rate_code'], 'market_segment': g['market_segment'],
    }
    values.update({k: '' for k in BLANK_COLUMNS})
    return values


def report_fields(r):
    """Header values plus one row per guest, sorted as the reference sorts (guest name, then room)."""
    day = date.fromisoformat(r['report_date'])
    rows = sorted((row_fields(g) for g in r['guests']), key=lambda f: (f['guest_name'], int(f['room_number'])))
    header = {'property_code': r['property_code'], 'business_day': f'{day:%b} {day.day}, {day.year}',
              'run_date': f'{day:%b} {day.day:02d} {day.year}', 'run_time': time.fromisoformat(r['run_time']).strftime('%I:%M:%S %p'),
              'run_user': r['run_user']}
    return header, rows


def populate(template, r, variant=None):
    header, rows = report_fields(r)
    header = variants.fields('todays_guests', header, variant)
    rows = [variants.fields('todays_guests', row, variant) for row in rows]
    fields = dict(header)
    for i, row in enumerate(rows, 1):
        fields.update({f'guest_{i}_{k}': v for k, v in row.items()})
    body = ''.join('<tr>' + ''.join(f'<td><input type="text" name="guest_{i}_{k}"></td>' for k in COLUMNS) + '</tr>'
                   for i in range(1, len(rows) + 1))
    doc, n = re.subn(r'(<table class="report">.*?<tbody>).*?(</tbody>)', rf'\g<1>{body}\g<2>', template, count=1, flags=re.S)
    if n != 1:
        raise ValueError('Report table not found')
    seen = set()

    def replace(m):
        name = re.search(r'name="([^"]+)"', m.group(0)).group(1)
        if name not in fields:
            raise ValueError(f'Unmapped template input: {name}')
        seen.add(name)
        return f'<span class="value" data-field="{name}">{html.escape(fields[name])}</span>'

    doc = re.sub(r'<input type="text"[^>]*>', replace, doc)
    if seen != set(fields):
        raise ValueError(f'Template fields missing: {sorted(set(fields) - seen)}')
    doc = doc.replace('</style>', VALUE_CSS + '</style>', 1)
    doc = re.sub(r'<title>.*?</title>', f"<title>Today's Guests {html.escape(r['report_id'])}</title>", doc, count=1)
    doc = re.sub(r'<!-- Blank template.*?-->', f"<!-- Populated from {html.escape(r['report_id'])} ({html.escape(r['batch_id'])}) "
                 f"by {RENDER_VERSION}. Fictional data. -->", doc, count=1, flags=re.S)
    return doc, header, rows


def pdf_text(path):
    from pypdf import PdfReader
    return [pg.extract_text() or '' for pg in PdfReader(path).pages]


def pilot_subset(reports):
    """Smallest and largest occupancy, a year-crossing stay, and one ordinary report."""
    by_occ = sorted(reports, key=lambda r: r['occupied_rooms'])
    picks = [by_occ[0], by_occ[-1], by_occ[len(by_occ) // 2]]
    crossing = next((r for r in reports if any(g['arrival_date'][:4] != g['departure_date'][:4] for g in r['guests'])), None)
    if crossing:
        picks.append(crossing)
    return sorted({r['report_id']: r for r in picks}.values(), key=lambda r: r['sequence'])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('batch_dir')
    ap.add_argument('--pilot', action='store_true', help='render a coverage subset into <batch>_pilot')
    ap.add_argument('--replace', action='store_true', help='allow replacing an existing output folder')
    ap.add_argument('--variant', choices=variants.VARIANTS, help='render a controlled text variant into its own folder')
    ap.add_argument('--chromium', help='Chromium executable path, if Playwright has no bundled browser')
    args = ap.parse_args()

    batch = Path(args.batch_dir).resolve()
    manifest = json.loads((batch / 'manifest.json').read_text())
    if sha(batch / 'reports.jsonl') != manifest['reports_sha256']:
        raise SystemExit('reports.jsonl does not match its manifest hash; refusing to render.')
    reports = [json.loads(line) for line in (batch / 'reports.jsonl').read_text().splitlines()]
    subset = 'full'
    if args.pilot:
        reports, subset = pilot_subset(reports), 'pilot'
    out = variants.out_dir(OUT, args.variant) / (batch.name if subset == 'full' else f'{batch.name}_{subset}')
    previous = {}
    if out.exists():
        if not args.replace:
            raise SystemExit(f'{out} exists; pass --replace to re-render it.')
        if (out / 'fields.jsonl').exists():
            previous = {json.loads(l)['report_id']: json.loads(l) for l in (out / 'fields.jsonl').read_text().splitlines()}
        shutil.rmtree(out)
    (out / 'html').mkdir(parents=True)
    (out / 'pdf').mkdir()
    template = TEMPLATE.read_text()

    from playwright.sync_api import sync_playwright
    v = lambda s: variants.text(s, args.variant)
    # field_rows hold the printed values (written out); clean_rows the report's values, for the logic checks.
    results, field_rows, clean_rows, changes = [], [], [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**({'executable_path': args.chromium} if args.chromium else {}))
        browser_version = browser.version
        page = browser.new_page()
        for r in reports:
            doc, header, rows = populate(template, r, args.variant)
            doc, static = variants.template(doc, args.variant)
            clean_header, clean = report_fields(r)
            flatten = lambda h, rs: {**h, **{f'guest_{i}_{k}': x for i, row in enumerate(rs, 1) for k, x in row.items()}}
            change = variants.change_record(r['report_id'], 'todays_guests', args.variant,
                                            flatten(clean_header, clean), flatten(header, rows), static)
            page.set_content(doc, wait_until='load')
            page.emulate_media(media='print')
            shrunk_labels = variants.apply_case(page, args.variant)
            shrunk = page.evaluate(FIT_JS, variants.min_font(MIN_FONT_PT, args.variant))
            layout = page.evaluate(PAGINATE_JS)
            variants.apply_case(page, args.variant)  # page counters written by pagination
            broken = page.evaluate(BROKEN_WORDS_JS)
            html_path, pdf_path = out / 'html' / f"{r['report_id']}.html", out / 'pdf' / f"{r['report_id']}.pdf"
            html_path.write_text(page.content())
            page.pdf(path=str(pdf_path), print_background=True, prefer_css_page_size=True)
            texts = pdf_text(pdf_path)
            # Narrow cells wrap mid-word as in the reference, so compare with all whitespace removed.
            flat = re.sub(r'\s+', '', ''.join(texts))
            values = list(header.values()) + [v for row in rows for v in row.values()]
            n = len(layout['pages'])
            results.append({
                'report_id': r['report_id'], 'report_date': r['report_date'], 'occupied_rooms': r['occupied_rooms'],
                'html': str(html_path.relative_to(ROOT)), 'pdf': str(pdf_path.relative_to(ROOT)),
                'html_sha256': sha(html_path), 'pdf_sha256': sha(pdf_path), 'pdf_pages': len(texts), 'pages': layout['pages'],
                'overflowing_cells': layout['overflowing_cells'], 'broken_words': broken, 'shrunk_cells': shrunk,
                'pdf_page_indicators_ok': len(texts) == n and all(v(f'Page {i} / {n}') in re.sub(r'\s+', ' ', t) for i, t in enumerate(texts, 1)),
                'pdf_missing_values': sorted({v for v in values if v and re.sub(r'\s+', '', v) not in flat}),
                'placeholder_hits': PLACEHOLDERS.findall(' '.join(texts)),
                'variant_shrunk_fixed_text': shrunk_labels, 'variant_leftovers': variants.pdf_leftovers(pdf_path, args.variant, change),
            })
            field_rows.append({'report_id': r['report_id'], 'header': header, 'rows': rows})
            clean_rows.append({'report_id': r['report_id'], 'header': clean_header, 'rows': clean})
            changes.append(change)
        browser.close()

    with (out / 'fields.jsonl').open('w') as f:
        f.writelines(json.dumps(row, sort_keys=True) + '\n' for row in field_rows)
    if args.variant:
        with (out / 'changes.jsonl').open('w') as f:
            f.writelines(json.dumps(row) + '\n' for row in changes)
    printed_rows, field_rows = field_rows, clean_rows
    pairs = list(zip(results, reports, field_rows))
    checks = {
        'all_requested_rendered': len(results) == len(reports) and all((ROOT / x['html']).exists() and (ROOT / x['pdf']).exists() for x in results),
        'row_count_equals_occupancy': all(sum(p['rows'] for p in x['pages']) == r['occupied_rooms'] == len(f['rows']) for x, r, f in pairs),
        'pdf_pages_match_layout': all(x['pdf_pages'] == len(x['pages']) for x in results),
        'page_indicators_actual_in_pdf': all(x['pdf_page_indicators_ok'] for x in results),
        'headings_on_every_page': all(p['has_headings'] for x in results for p in x['pages']),
        'rows_clear_of_footer': all(p['rows_clear_of_footer'] for x in results for p in x['pages']),
        'no_overflowing_cells': not any(x['overflowing_cells'] for x in results),
        'no_words_broken_across_lines': not any(x['broken_words'] for x in results),
        'printed_values_extractable_from_pdf': not any(x['pdf_missing_values'] for x in results),
        'no_placeholder_text': not any(x['placeholder_hits'] for x in results),
        'rows_sorted_by_guest_name': all([(row['guest_name'], int(row['room_number'])) for row in f['rows']]
                                         == sorted((row['guest_name'], int(row['room_number'])) for row in f['rows']) for f in field_rows),
        'all_rows_in_house': all(row['reservation_status'] == 'In House' for f in field_rows for row in f['rows']),
        'blank_columns_blank': all(not row[k] for f in field_rows for row in f['rows'] for k in BLANK_COLUMNS),
        'nonmember_tier_blank': all(sorted(bool(row['loyalty_tier']) for row in f['rows'])
                                    == sorted(g['profile']['is_loyalty_member'] for g in r['guests']) for _, r, f in pairs),
        'stays_cover_report_date': all(g['arrival_date'] <= r['report_date'] < g['departure_date'] for r in reports for g in r['guests']),
        'filenames_match_report_ids': all(Path(x['pdf']).stem == r['report_id'] for x, r, _ in pairs),
    }
    if args.variant:
        checks['variant_applied_in_pdf'] = not any(x['variant_leftovers'] for x in results)
    if previous:
        checks['rerender_fields_match_previous'] = all(
            previous.get(f['report_id'], f) == json.loads(json.dumps(f, sort_keys=True)) for f in printed_rows)
    pages = [len(x['pages']) for x in results]
    validation = {
        'render_version': RENDER_VERSION, 'variant': args.variant, 'batch_id': manifest['batch_id'], 'subset': subset,
        'reports_sha256': manifest['reports_sha256'], 'template_sha256': sha(TEMPLATE), 'renderer_sha256': sha(__file__),
        'browser_version': browser_version, 'page_size': 'A4 landscape, as the reference',
        'checks': checks, 'page_count_distribution': {str(n): pages.count(n) for n in sorted(set(pages))},
        'documents': results,
        'reproducibility': 'Semantic: fields.jsonl is regenerated identically from the batch. PDF bytes may differ (engine metadata).',
    }
    (out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    print(json.dumps({'output': str(out.relative_to(ROOT)), 'rendered': len(results), 'checks': checks,
                      'page_count_distribution': validation['page_count_distribution']}, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
