"""Score Google Sensitive Data Protection text-inspection runs against build_answer_keys.py answer keys.

Categories and the infoTypes counted for them:
    person_name     PERSON_NAME, FIRST_NAME, LAST_NAME
    street_address  STREET_ADDRESS
    phone           PHONE_NUMBER
    email           EMAIL_ADDRESS
    passport        PASSPORT, US_PASSPORT (secondary: card only)
Other requested infoTypes (LOCATION, DATE, ORGANIZATION_NAME, ...) are counted but not scored.

Rules:
- A detection is one distinct span of one category. PERSON_NAME and LAST_NAME on the same span are one
  detection; a FIRST_NAME inside a longer PERSON_NAME is a second one.
- Lenient: a detection is correct when it overlaps an occurrence or locality part of its category, and an
  occurrence is found when any same-category detection overlaps it.
- Strict: a detection is correct only when it holds no text outside its category's annotations (spaces and
  , . ; : / - # between parts excepted), and an occurrence is found only when such detections cover all of it.
  An over-extended detection (e.g. one PERSON_NAME spanning a market segment and the next guest's name) is
  correct when lenient and wrong when strict.
- "Exact" (descriptive): one finding with the occurrence's boundaries; an address may end at its street line
  or at one of its locality parts (city, state, ZIP). Coverage: share of non-space characters inside findings.
- A detection lying entirely inside another category's annotation (a name inside an email or street name) is
  "nested": reported, but neither correct nor a false positive.
- Documents whose inspection failed are reported, not scored. A failed document re-inspected in a later run
  listed on the command line is scored from that run and marked recovered.
- 95% intervals: cluster bootstrap that resamples reservations (card, folio, and confirmation together) and
  Today's Guests reports, 2,000 draws, seed 2026103001. F1 change from clean uses the same draws (paired).

    python inspection/score_sdp.py --keys output/answer_keys/<id> RUN_DIR [RUN_DIR ...]
"""
import argparse
import collections
import csv
import json
import random
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'evaluation'
CATEGORY = {'PERSON_NAME': 'person_name', 'FIRST_NAME': 'person_name', 'LAST_NAME': 'person_name',
            'STREET_ADDRESS': 'street_address', 'PHONE_NUMBER': 'phone', 'EMAIL_ADDRESS': 'email',
            'PASSPORT': 'passport', 'US_PASSPORT': 'passport'}
CATEGORIES = ['person_name', 'street_address', 'phone', 'email', 'passport']
VARIANTS = ['clean', 'lowercase', 'uppercase', 'street_suffix', 'phone_format']
DOC_TYPES = ['card', 'folio', 'confirmation', 'todays_guests']
BOOT, SEED = 2000, 2026103001
SEPARATORS = set(',.;:/-#')


def span(f):
    r = f['location']['codepointRange']
    return int(r.get('start', 0)), int(r['end'])


def merge(spans):
    out = []
    for s, e in sorted(spans):
        if out and s < out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [tuple(x) for x in out]


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def score_document(key, findings, text):
    """Per-occurrence and per-detection outcomes for one document. A detection is one distinct span of one
    category (PERSON_NAME and LAST_NAME on the same word are one detection; nested spans stay separate)."""
    raw = collections.defaultdict(set)
    other = collections.Counter()
    for f in findings:
        c = CATEGORY.get(f['infoType']['name'])
        if c:
            raw[c].add(span(f))
        else:
            other[f['infoType']['name']] += 1
    annotated = collections.defaultdict(list)
    for o in key['occurrences'] + key['locality']:
        annotated[o['category']].append((o['start'], o['end']))
    inside = {c: {i for s, e in annotated[c] for i in range(s, e)} for c in CATEGORIES}
    det_rows, strict = [], collections.defaultdict(list)
    for c in CATEGORIES:
        for d in sorted(raw[c]):
            if any(overlaps(d, a) for a in annotated[c]):
                extra = [i for i in range(*d) if i not in inside[c] and not (text[i].isspace() or text[i] in SEPARATORS)]
                outcome = 'tp' if not extra else 'tp_overextended'
                if not extra:
                    strict[c].append(d)
            elif any(a[0] <= d[0] and d[1] <= a[1] for oc in CATEGORIES if oc != c for a in annotated[oc]):
                outcome = 'nested'
            else:
                outcome = 'fp'
            det_rows.append({'category': c, 'start': d[0], 'end': d[1], 'text': text[d[0]:d[1]], 'outcome': outcome})
    loc_by_group = collections.defaultdict(list)
    for p in key['locality']:
        loc_by_group[p['group']].append(p['end'])
    occ_rows = []
    for o in key['occurrences']:
        c, sp = o['category'], (o['start'], o['end'])
        ends = {o['end']} | set(loc_by_group.get(o.get('group'), []))
        chars = [i for i in range(*sp) if not text[i].isspace()]
        cov_any = sum(1 for i in chars if any(s <= i < e for s, e in raw[c]))
        cov_strict = sum(1 for i in chars if any(s <= i < e for s, e in strict[c]))
        occ_rows.append({**{k: o[k] for k in ('id', 'category', 'role', 'field', 'text')},
                         'detected': any(overlaps(sp, d) for d in raw[c]),
                         'complete': bool(chars) and cov_strict == len(chars),
                         'exact': any(s == o['start'] and e in ends for s, e in raw[c]),
                         'coverage': cov_any / len(chars) if chars else 0.0})
    return occ_rows, det_rows, other


def cluster_of(key):
    return key['document_id']  # RSV-... is shared by card, folio and confirmation; TGR-... is one report


def prf(tp, fp, det, occ):
    p = tp / (tp + fp) if tp + fp else None
    r = det / occ if occ else None
    f1 = (2 * p * r / (p + r) if p + r else 0.0) if p is not None and r is not None else None
    return p, r, f1


def metrics(c):
    """Lenient: any overlap counts. Strict: a detection must contain no text outside its category's annotation
    (separators excepted), and an occurrence must be wholly covered by such detections."""
    p, r, f1 = prf(c['tp'] + c['tp_overextended'], c['fp'], c['detected'], c['occ'])
    ps, rs, f1s = prf(c['tp'], c['fp'] + c['tp_overextended'], c['complete'], c['occ'])
    return {'occurrences': c['occ'], 'detected': c['detected'], 'complete': c['complete'], 'exact': c['exact'],
            'guest_occurrences': c['g_occ'], 'guest_detected': c['g_det'],
            'detections': c['tp'] + c['tp_overextended'] + c['fp'] + c['nested'], 'tp': c['tp'],
            'tp_overextended': c['tp_overextended'], 'fp': c['fp'], 'nested': c['nested'],
            'precision': p, 'recall': r, 'f1': f1, 'precision_strict': ps, 'recall_strict': rs, 'f1_strict': f1s,
            'exact_recall': c['exact'] / c['occ'] if c['occ'] else None,
            'guest_recall': c['g_det'] / c['g_occ'] if c['g_occ'] else None,
            'mean_coverage': c['cov'] / c['occ'] if c['occ'] else None}


def add(into, c):
    for k, v in c.items():
        into[k] += v


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('runs', nargs='+', type=Path)
    parser.add_argument('--keys', type=Path, required=True)
    parser.add_argument('--name', default=None, help='output folder name (default: timestamp)')
    args = parser.parse_args()
    keys = {}
    for line in open(args.keys / 'keys.jsonl'):
        k = json.loads(line)
        name = Path(k['source_pdf']).relative_to('output').with_suffix('.json').as_posix().replace('/', '__')
        keys[name] = k
    extraction = json.loads((args.keys / 'summary.json').read_text())['extraction']
    texts = {}
    for path in (ROOT / extraction).glob('*.json'):
        for rec in json.loads(path.read_text())['documents']:
            texts[rec['source_pdf']] = rec['text']

    out_dir = OUT / (args.name or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    out_dir.mkdir(parents=True, exist_ok=False)
    # counts[(cluster, variant, doc_type, category)] -> Counter
    counts = collections.defaultdict(collections.Counter)
    other = collections.defaultdict(collections.Counter)
    failures, occ_out, det_out = [], [], []
    scored = set()
    for run in args.runs:
        for row in map(json.loads, open(run / 'manifest.jsonl')):
            name = row['response_file'].split('/', 1)[1] if row.get('response_file') else None
            if row['status'] != 'ok':
                failures.append({'run': run.name, **{k: row.get(k) for k in ('document_id', 'file', 'status')},
                                 'http': [a['http'] for a in row['attempts']]})
                continue
            if name in scored:
                continue  # a document inspected in two runs is scored once, from the first run listed
            key = keys.get(name)
            if key is None or key['text_sha256'] != row['sha256']:
                continue  # not part of this answer key (e.g. a PDF-bytes run, or an older extraction)
            scored.add(name)
            resp = json.loads((run / row['response_file']).read_text())
            if resp.get('result', {}).get('findingsTruncated'):
                failures.append({'run': run.name, 'document_id': row['document_id'], 'status': 'truncated'})
            occ_rows, det_rows, oth = score_document(key, resp.get('result', {}).get('findings', []),
                                                     texts[key['source_pdf']])
            base = {'variant': key['variant'], 'doc_type': key['doc_type'], 'document_id': key['document_id']}
            for o in occ_rows:
                c = counts[(cluster_of(key), key['variant'], key['doc_type'], o['category'])]
                c['occ'] += 1
                c['detected'] += o['detected']
                c['exact'] += o['exact']
                c['complete'] += o['complete']
                c['cov'] += o['coverage']
                if o['role'] == 'guest':
                    c['g_occ'] += 1
                    c['g_det'] += o['detected']
                occ_out.append({**base, **o})
            for d in det_rows:
                counts[(cluster_of(key), key['variant'], key['doc_type'], d['category'])][d['outcome']] += 1
                det_out.append({**base, **d})
            add(other[key['variant']], oth)
    missing = sorted(set(keys) - scored)
    # A failure is "recovered" when a later run listed on the command line inspected the same text.
    for f in failures:
        f['recovered'] = any(k['document_id'] == f['document_id'] and f['file'] and
                             n.startswith(Path(f['file']).stem + '__pdf__') for n, k in keys.items() if n in scored)

    def total(pred):
        c = collections.Counter()
        for k, v in counts.items():
            if pred(k):
                add(c, v)
        return c

    rows = []
    for v in VARIANTS:
        for t in DOC_TYPES + ['all']:
            for cat in CATEGORIES + ['all']:
                c = total(lambda k: k[1] == v and (t == 'all' or k[2] == t) and (cat == 'all' or k[3] == cat))
                if c['occ'] or c['tp'] + c['fp'] + c['nested']:
                    rows.append({'variant': v, 'doc_type': t, 'category': cat, **metrics(c)})

    # Cluster bootstrap for F1 by variant x category (all document types), and paired change from clean.
    clusters = sorted({k[0] for k in counts})
    per = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for (cl, v, t, cat), c in counts.items():
        for cc in (cat, 'all'):
            add(per[cl][(v, cc)], c)
    rng = random.Random(SEED)
    draws = collections.defaultdict(list)
    for _ in range(BOOT):
        agg = collections.defaultdict(collections.Counter)
        for cl in (rng.choice(clusters) for _ in clusters):
            for vk, c in per[cl].items():
                add(agg[vk], c)
        for (v, cat), c in agg.items():
            m, base = metrics(c), metrics(agg[('clean', cat)])
            draws[(v, cat)].append({k: (m[k], None if m[k] is None or base[k] is None else m[k] - base[k])
                                    for k in ('f1', 'f1_strict')})

    def ci(xs):
        xs = sorted(x for x in xs if x is not None)
        return (xs[int(0.025 * len(xs))], xs[int(0.975 * len(xs)) - 1]) if xs else (None, None)

    for r in rows:
        if r['doc_type'] != 'all' or (r['variant'], r['category']) not in draws:
            continue
        d = draws[(r['variant'], r['category'])]
        clean = next(x for x in rows if x['variant'] == 'clean' and x['doc_type'] == 'all'
                     and x['category'] == r['category'])
        for k in ('f1', 'f1_strict'):
            r[f'{k}_ci_low'], r[f'{k}_ci_high'] = ci([x[k][0] for x in d])
            if r['variant'] != 'clean':
                r[f'{k}_change'] = None if r[k] is None or clean[k] is None else r[k] - clean[k]
                r[f'{k}_change_ci_low'], r[f'{k}_change_ci_high'] = ci([x[k][1] for x in d])

    # Paired: the same occurrence in clean and variant, limited to occurrences whose text the variant changed.
    # Names are paired by their case-folded text and its ordinal in the document, because case changes reflow
    # table cells and can join or split a wrapped name; such names have no partner and are counted as unpaired.
    # Other categories keep their field and ordinal across variants and are paired by ID.
    def pair_key(o):
        if o['category'] != 'person_name':
            return o['id']
        return 'name:' + ' '.join(o['text'].casefold().split())

    def keyed(variant):
        seen, out = collections.Counter(), {}
        for o in occ_out:
            if o['variant'] == variant:
                k = (o['doc_type'], o['document_id'], pair_key(o))
                out[k + (seen[k],)] = o
                seen[k] += 1
        return out

    clean_occ = keyed('clean')
    paired = collections.defaultdict(collections.Counter)
    for v in VARIANTS[1:]:
        for k, o in keyed(v).items():
            b = clean_occ.get(k)
            for t in (o['doc_type'], 'all'):
                p = paired[(v, t, o['category'])]
                if b is None:
                    p['unpaired'] += 1
                    continue
                if b['text'] == o['text']:
                    continue
                p['pairs'] += 1
                p['clean_detected'] += b['detected']
                p['variant_detected'] += o['detected']
                p['lost'] += b['detected'] and not o['detected']
                p['gained'] += o['detected'] and not b['detected']
                p['clean_complete'] += b['complete']
                p['variant_complete'] += o['complete']
    paired_rows = [{'variant': v, 'doc_type': t, 'category': c, **p} for (v, t, c), p in sorted(paired.items())]

    def write_csv(name, data):
        if not data:
            return
        fields = list(dict.fromkeys(k for r in data for k in r))
        with open(out_dir / name, 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(data)

    write_csv('metrics.csv', rows)
    write_csv('paired_changed_occurrences.csv', paired_rows)
    write_csv('occurrences.csv', occ_out)
    write_csv('detections.csv', det_out)
    write_csv('other_infotypes.csv', [{'variant': v, 'info_type': k, 'findings': n}
                                      for v in VARIANTS for k, n in sorted(other[v].items())])
    (out_dir / 'run.json').write_text(json.dumps({
        'created_utc': datetime.now(timezone.utc).isoformat(), 'runs': [str(r) for r in args.runs],
        'keys': str(args.keys), 'documents_scored': len(scored), 'documents_in_key_not_scored': len(missing),
        'missing_examples': missing[:20], 'failures': failures, 'bootstrap': {'draws': BOOT, 'seed': SEED,
                                                                              'clusters': len(clusters)}},
        indent=2) + '\n')

    def fmt(x):
        return '-' if x is None else f'{x:.3f}'
    print(f'scored {len(scored)} documents, {len(missing)} in key not scored, {len(failures)} failures')
    print(f"{'':<30}{'---- lenient ----':>27}{'------ strict -----':>29}")
    print(f"{'variant':<14}{'category':<16}{'occ':>6}{'P':>7}{'R':>7}{'F1':>7}{'dF1':>8}{'P':>7}{'R':>7}{'F1':>7}"
          f"{'dF1':>8}{'guestR':>8}")
    for r in rows:
        if r['doc_type'] == 'all':
            print(f"{r['variant']:<14}{r['category']:<16}{r['occurrences']:>6}{fmt(r['precision']):>7}"
                  f"{fmt(r['recall']):>7}{fmt(r['f1']):>7}{fmt(r.get('f1_change')):>8}{fmt(r['precision_strict']):>7}"
                  f"{fmt(r['recall_strict']):>7}{fmt(r['f1_strict']):>7}{fmt(r.get('f1_strict_change')):>8}"
                  f"{fmt(r['guest_recall']):>8}")
    print(out_dir)


if __name__ == '__main__':
    main()
