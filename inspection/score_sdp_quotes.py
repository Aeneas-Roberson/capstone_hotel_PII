"""Score inspection runs by the words Google quoted, for inputs whose findings have no usable text offsets.

PDF inspections (Google extracts and OCRs the PDF itself) return quotes but no character offsets, and OCR text
has different offsets from the pdftotext text the answer keys were built on. This scorer works at word level so
all inputs are measured the same way:

- Truth: the words of every answer-key occurrence, from the pdftotext key, counted per category. Locality words
  (city, state, ZIP, country) count as correct for street addresses but are not required.
- Found: the words of every quote of that category's infoTypes. Where several infoTypes of one category quote the
  same word (PERSON_NAME and FIRST_NAME on "Gregory"), the word counts once: the highest count among them.
- Recall: truth words matched by found words (each matched at most as often as it was found).
  Precision: found words that match a truth or locality word of the category. Found words that only match
  another category's truth (e.g. "Bush" in a street address quoted as a name) are "nested" and excluded.
Words are \\w+ runs, compared case-insensitively.

    python inspection/score_sdp_quotes.py --keys output/answer_keys/<id> --name NAME RUN_DIR [RUN_DIR ...]
"""
import argparse
import collections
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from score_sdp import CATEGORIES, CATEGORY, DOC_TYPES, OUT, VARIANTS

WORD = re.compile(r'\w+')


def words(s):
    return collections.Counter(w.casefold() for w in WORD.findall(s))


def score_document(key, findings):
    truth = {c: collections.Counter() for c in CATEGORIES}
    allowed = {c: collections.Counter() for c in CATEGORIES}
    guest = {c: collections.Counter() for c in CATEGORIES}
    for o in key['occurrences']:
        truth[o['category']] += words(o['text'])
        if o['role'] == 'guest':
            guest[o['category']] += words(o['text'])
    for o in key['occurrences'] + key['locality']:
        allowed[o['category']] += words(o['text'])
    by_type = collections.defaultdict(collections.Counter)
    for f in findings:
        if f['infoType']['name'] in CATEGORY:
            by_type[f['infoType']['name']] += words(f.get('quote', ''))
    found = {c: collections.Counter() for c in CATEGORIES}
    for t, cnt in by_type.items():
        found[CATEGORY[t]] |= cnt  # union = per-word maximum
    out = {}
    for c in CATEGORIES:
        others = collections.Counter()
        for oc in CATEGORIES:
            if oc != c:
                others |= allowed[oc]
        correct = found[c] & allowed[c]
        nested = (found[c] - allowed[c]) & others
        out[c] = {'truth': sum(truth[c].values()), 'matched': sum((found[c] & truth[c]).values()),
                  'guest_truth': sum(guest[c].values()), 'guest_matched': sum((found[c] & guest[c]).values()),
                  'found': sum(found[c].values()), 'correct': sum(correct.values()),
                  'nested': sum(nested.values())}
    return out


def metrics(c):
    judged = c['found'] - c['nested']
    p = c['correct'] / judged if judged else None
    r = c['matched'] / c['truth'] if c['truth'] else None
    f1 = (2 * p * r / (p + r) if p + r else 0.0) if p is not None and r is not None else None
    return {'truth_words': c['truth'], 'matched': c['matched'], 'found_words': c['found'],
            'correct': c['correct'], 'nested': c['nested'], 'precision': p, 'recall': r, 'f1': f1,
            'guest_recall': c['guest_matched'] / c['guest_truth'] if c['guest_truth'] else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('runs', nargs='+', type=Path)
    parser.add_argument('--keys', type=Path, required=True)
    parser.add_argument('--name', required=True)
    args = parser.parse_args()
    keys = {}
    for line in open(args.keys / 'keys.jsonl'):
        k = json.loads(line)
        keys[Path(k['source_pdf']).relative_to('output').with_suffix('.json').as_posix().replace('/', '__')] = k
    counts = collections.defaultdict(collections.Counter)
    scored, failures = set(), []
    for run in args.runs:
        for row in map(json.loads, open(run / 'manifest.jsonl')):
            if row['status'] != 'ok':
                failures.append({'run': run.name, 'file': row.get('file'), 'document_id': row.get('document_id'),
                                 'status': row['status']})
                continue
            name = row['response_file'].split('/', 1)[1]
            key = keys.get(name)
            if key is None or name in scored:
                continue
            scored.add(name)
            findings = json.loads((run / row['response_file']).read_text()).get('result', {}).get('findings', [])
            for c, v in score_document(key, findings).items():
                for t in (key['doc_type'], 'all'):
                    counts[(key['variant'], t, c)].update(v)
                    counts[(key['variant'], t, 'all')].update(v)
    rows = [{'variant': v, 'doc_type': t, 'category': c, **metrics(counts[(v, t, c)])}
            for v in VARIANTS for t in DOC_TYPES + ['all'] for c in CATEGORIES + ['all']
            if counts[(v, t, c)]['truth'] or counts[(v, t, c)]['found']]
    out_dir = OUT / args.name
    out_dir.mkdir(parents=True, exist_ok=False)
    with open(out_dir / 'metrics_words.csv', 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    missing = sorted(set(keys) - scored)
    (out_dir / 'run.json').write_text(json.dumps({
        'created_utc': datetime.now(timezone.utc).isoformat(), 'runs': [str(r) for r in args.runs],
        'keys': str(args.keys), 'documents_scored': len(scored), 'documents_in_key_not_scored': len(missing),
        'missing': missing, 'failures': failures}, indent=2) + '\n')
    fmt = lambda x: '-' if x is None else f'{x:.3f}'
    print(f'scored {len(scored)} documents, {len(missing)} not scored, {len(failures)} failures')
    for r in rows:
        if r['doc_type'] == 'all':
            print(f"{r['variant']:<14}{r['category']:<16}{r['truth_words']:>7}{fmt(r['precision']):>7}"
                  f"{fmt(r['recall']):>7}{fmt(r['f1']):>7}{fmt(r['guest_recall']):>8}")
    print(out_dir)


if __name__ == '__main__':
    main()
