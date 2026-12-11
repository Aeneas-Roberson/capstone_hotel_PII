"""Controlled text variants of the clean hotel documents, shared by the three renderers.

Each variant changes exactly one thing and nothing else:

    lowercase      every visible character lowercased (labels, static text and values)
    uppercase      every visible character uppercased
    street_suffix  every street suffix written as its USPS standard abbreviation (Lane -> Ln)
    phone_format   every phone number written as (xxx) xxx-xxxx

The renderers build the clean document first, then apply the variant: case variants walk the
rendered DOM's text nodes (before fitting and pagination, and again after for page counters);
suffix and phone variants rewrite the guest field values and the template's fixed hotel text.
Signature images are handwriting, not text, and are left as they are. Output goes to
output/document_variants/<variant>/<document folder>/<batch>, never over the clean set.
"""
import re

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ['lowercase', 'uppercase', 'street_suffix', 'phone_format']
OUT = ROOT / 'output' / 'document_variants'

# USPS Publication 28, Appendix C1: primary street suffix name -> standard abbreviation.
# Suffixes whose standard form is the full word (Way, Row, Run, Walk, ...) do not change.
USPS_SUFFIX = {
    'Alley': 'Aly', 'Annex': 'Anx', 'Arcade': 'Arc', 'Avenue': 'Ave', 'Bayou': 'Byu', 'Beach': 'Bch', 'Bend': 'Bnd',
    'Bluff': 'Blf', 'Bottom': 'Btm', 'Boulevard': 'Blvd', 'Branch': 'Br', 'Bridge': 'Brg', 'Brook': 'Brk',
    'Burg': 'Bg', 'Bypass': 'Byp', 'Camp': 'Cp', 'Canyon': 'Cyn', 'Cape': 'Cpe', 'Causeway': 'Cswy', 'Center': 'Ctr',
    'Circle': 'Cir', 'Cliff': 'Clf', 'Club': 'Clb', 'Common': 'Cmn', 'Corner': 'Cor', 'Course': 'Crse', 'Court': 'Ct',
    'Cove': 'Cv', 'Creek': 'Crk', 'Crescent': 'Cres', 'Crossing': 'Xing', 'Dale': 'Dl', 'Dam': 'Dm', 'Divide': 'Dv',
    'Drive': 'Dr', 'Estate': 'Est', 'Expressway': 'Expy', 'Extension': 'Ext', 'Falls': 'Fls', 'Ferry': 'Fry',
    'Field': 'Fld', 'Fields': 'Flds', 'Flat': 'Flt', 'Ford': 'Frd', 'Forest': 'Frst', 'Forge': 'Frg', 'Fork': 'Frk',
    'Fort': 'Ft', 'Freeway': 'Fwy', 'Garden': 'Gdn', 'Gardens': 'Gdns', 'Gateway': 'Gtwy', 'Glen': 'Gln', 'Green': 'Grn',
    'Grove': 'Grv', 'Harbor': 'Hbr', 'Haven': 'Hvn', 'Heights': 'Hts', 'Highway': 'Hwy', 'Hill': 'Hl', 'Hills': 'Hls',
    'Hollow': 'Holw', 'Island': 'Is', 'Junction': 'Jct', 'Key': 'Ky', 'Knoll': 'Knl', 'Lake': 'Lk', 'Landing': 'Lndg',
    'Lane': 'Ln', 'Light': 'Lgt', 'Lodge': 'Ldg', 'Manor': 'Mnr', 'Meadow': 'Mdw', 'Meadows': 'Mdws', 'Mill': 'Ml',
    'Mission': 'Msn', 'Motorway': 'Mtwy', 'Mount': 'Mt', 'Mountain': 'Mtn', 'Orchard': 'Orch', 'Parkway': 'Pkwy',
    'Passage': 'Psge', 'Pike': 'Pike', 'Pine': 'Pne', 'Pines': 'Pnes', 'Place': 'Pl', 'Plain': 'Pln', 'Plaza': 'Plz',
    'Point': 'Pt', 'Port': 'Prt', 'Prairie': 'Pr', 'Radial': 'Radl', 'Ranch': 'Rnch', 'Ridge': 'Rdg', 'River': 'Riv',
    'Road': 'Rd', 'Route': 'Rte', 'Shore': 'Shr', 'Spring': 'Spg', 'Springs': 'Spgs', 'Square': 'Sq', 'Station': 'Sta',
    'Stream': 'Strm', 'Street': 'St', 'Summit': 'Smt', 'Terrace': 'Ter', 'Trace': 'Trce', 'Track': 'Trak',
    'Trail': 'Trl', 'Tunnel': 'Tunl', 'Turnpike': 'Tpke', 'Valley': 'Vly', 'Viaduct': 'Via', 'View': 'Vw',
    'Village': 'Vlg', 'Ville': 'Vl', 'Vista': 'Vis', 'Way': 'Way', 'Well': 'Wl', 'Wells': 'Wls',
}

# The hotel's own address and phone in the templates' fixed text (old, new, variant).
# "Three Ravinia Dr." in the confirmation's sender line is already abbreviated and is left alone;
# "Suite" is a unit designator, not a street suffix.
STATIC = [
    ('3311 Bush Terrace', '3311 Bush Ter', 'street_suffix'),
    ('Three Ravinia Drive', 'Three Ravinia Dr', 'street_suffix'),
    ('937-266-1884', '(937) 266-1884', 'phone_format'),
]

# Field names that print a guest street address or phone number, per document.
ADDRESS_FIELDS = {'card': ['address_1'], 'folio': ['address'], 'confirmation': [], 'todays_guests': []}
PHONE_FIELDS = {'card': ['phone_number'], 'folio': [], 'confirmation': [], 'todays_guests': []}

# Walks every text node in <body> (title, styles and scripts are not visible) and changes its case.
CASE_JS = """(mode) => {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {acceptNode: n =>
    ['STYLE', 'SCRIPT'].includes(n.parentNode.nodeName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  let changed = 0;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = mode === 'lowercase' ? n.data.toLowerCase() : n.data.toUpperCase();
    if (t !== n.data) { n.data = t; changed++; }
  }
  return changed;
}"""


# After a case change, fixed text (labels, headings) that no longer fits its box is shrunk until it
# does, as the renderers already do for values. Values (.value) and confirmation lines (.line) are
# left to the renderers' own fitting.
FIT_FIXED_TEXT_JS = """() => {
  const out = [];
  for (const e of document.querySelectorAll('body *')) {
    if (e.matches('.value, .line') || getComputedStyle(e).display === 'inline') continue;
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    let pt = parseFloat(getComputedStyle(e).fontSize) * 0.75;
    const start = pt;
    while (e.scrollWidth > e.clientWidth + 0.5 && pt > 4) { pt = Math.round((pt - 0.25) * 100) / 100; e.style.fontSize = pt + 'pt'; }
    if (pt !== start) out.push({text: e.textContent.trim(), from_pt: start, to_pt: pt});
  }
  return out;
}"""

# Uppercase glyphs are wider. Shrinks absolutely positioned lines that now cross the right margin
# (the confirmation's pre-broken lines) until they fit; the words stay as they are.
SHRINK_LINES_JS = """(margin) => {
  const out = [];
  for (const p of document.querySelectorAll('.page')) {
    const right = p.getBoundingClientRect().right - margin;
    for (const l of p.querySelectorAll('.line')) {
      let pt = parseFloat(getComputedStyle(l).fontSize) * 0.75;
      const start = pt;
      while (l.getBoundingClientRect().right > right && pt > 4) { pt = Math.round((pt - 0.25) * 100) / 100; l.style.fontSize = pt + 'pt'; }
      if (pt !== start) out.push({text: l.textContent, from_pt: start, to_pt: pt});
    }
  }
  return out;
}"""
# Smallest font a fitted value may shrink to; case variants allow a little more for uppercase widths.
CASE_MIN_FONT_PT = 5

def check(variant):
    if variant is not None and variant not in VARIANTS:
        raise SystemExit(f'Unknown variant {variant!r}; choose from {VARIANTS}')


def out_dir(clean_root, variant):
    """Clean output root (e.g. output/guest_folios) or its variant counterpart."""
    return clean_root if variant is None else OUT / variant / clean_root.name


def min_font(default, variant):
    return min(default, CASE_MIN_FONT_PT) if variant in ('lowercase', 'uppercase') else default


def shrink_lines(page, variant, margin):
    """Case variants: fit absolutely positioned lines inside the margin. Returns the lines shrunk."""
    return page.evaluate(SHRINK_LINES_JS, margin) if variant in ('lowercase', 'uppercase') else []


def text(value, variant):
    """A fixed string as the variant prints it (used for expected strings in validation)."""
    if variant == 'lowercase':
        return value.lower()
    if variant == 'uppercase':
        return value.upper()
    for old, new, v in STATIC:
        if v == variant:
            value = value.replace(old, new)
    return value


def abbreviate_address(value):
    """'3885 Jenna Lane #12' -> '3885 Jenna Ln #12'. The suffix is the last word before any unit."""
    m = re.fullmatch(r'(.*\S) (\w+)( #.*)?', value)
    if not m or m.group(2) not in USPS_SUFFIX:
        return value
    return f'{m.group(1)} {USPS_SUFFIX[m.group(2)]}{m.group(3) or ""}'


def format_phone(value):
    digits = re.sub(r'\D', '', value)
    return f'({digits[:3]}) {digits[3:6]}-{digits[6:]}' if len(digits) == 10 else value


def fields(kind, values, variant):
    """Clean field values -> the values printed on the variant document."""
    if variant in ('lowercase', 'uppercase'):
        return {k: text(v, variant) for k, v in values.items()}
    out = dict(values)
    if variant == 'street_suffix':
        for k in ADDRESS_FIELDS[kind]:
            out[k] = abbreviate_address(out[k])
    elif variant == 'phone_format':
        for k in PHONE_FIELDS[kind]:
            out[k] = format_phone(out[k])
    return out


def template(doc, variant):
    """Applies the variant's fixed-text replacements to a populated HTML document.
    Returns the document and the replacements made, with counts."""
    made = []
    for old, new, v in STATIC:
        if v == variant and old in doc:
            made.append({'before': old, 'after': new, 'count': doc.count(old)})
            doc = doc.replace(old, new)
    return doc, made


def apply_case(page, variant):
    """Case variants: rewrite the rendered page's visible text, then fit any fixed text that
    overflows because of it. Returns the fixed text shrunk."""
    if variant not in ('lowercase', 'uppercase'):
        return []
    page.evaluate(CASE_JS, variant)
    return page.evaluate(FIT_FIXED_TEXT_JS)


def change_record(doc_id, kind, variant, clean, printed, static):
    """One changes.jsonl row: every field value that differs, plus fixed-text changes."""
    row = {'document_id': doc_id, 'document': kind, 'variant': variant,
           'field_changes': [{'field': k, 'before': clean[k], 'after': printed[k]} for k in clean if clean[k] != printed[k]],
           'static_text_changes': static}
    if variant in ('lowercase', 'uppercase'):
        row['scope'] = f'all visible text {variant}d, labels and fixed text included'
    return row


# What must not survive in a case variant's extracted PDF text, or any phone in the old style.
# Suffix variants are checked against the document's own before-values instead, since street
# and city names can contain suffix words (Laurel Ridge Ln, White River Junction).
LEFTOVERS = {'lowercase': r'[A-Z]', 'uppercase': r'[a-z]', 'phone_format': r'(?<!\) )\b\d{3}[-.]\d{3}-\d{4}\b'}


def pdf_leftovers(path, variant, change=None):
    """Text in the rendered PDF that the variant should have changed (empty when it fully applied).
    change is the document's change_record; for suffix and phone variants its before-values must be gone."""
    if variant is None:
        return []
    from pypdf import PdfReader
    flat = re.sub(r'\s+', ' ', ' '.join(pg.extract_text() or '' for pg in PdfReader(path).pages))
    found = {m.group(0) for m in re.finditer(LEFTOVERS[variant], flat)} if variant in LEFTOVERS else set()
    if change and variant in ('street_suffix', 'phone_format'):
        found |= {c['before'] for c in change['field_changes'] + change['static_text_changes'] if c['before'] in flat}
    return sorted(found)[:20]
