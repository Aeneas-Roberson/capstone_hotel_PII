"""Inspect extracted text packed many documents to a request, as one JSON array per request.

Each extract_pdf_text.py file is serialized as a JSON array of {"document_id": ..., "text": ...} objects and
split into as few requests as the 0.5 MB content-method limit allows. The JSON string itself (escaped newlines,
quotes, brackets, and keys included) is the plain-text value Google inspects. Every character of every document's
text has a recorded position in the packed string, so each finding is mapped back to its document and to
offsets in that document's original text. Findings that fall outside a document's text (on the JSON keys or
across two documents) are kept in the raw chunk responses and counted, not scored.

The run directory matches run_sdp_inspection.py's layout: manifest.jsonl and responses/ hold one row and one
mapped response per document, so score_sdp.py scores it unchanged. Raw requests' responses are in chunks/.

    python inspection/run_sdp_packed_json.py JSON [JSON ...]   # extract_pdf_text.py output
    python inspection/run_sdp_packed_json.py JSON ... --findings-budget 2000 --expected-from RUN_DIR

Google returns at most 3,000 findings per request and flags the rest as truncated, so size-only packing loses
findings on dense documents. The findings budget packs fewer documents per request to stay under that cap.
"""
import argparse
import bisect
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from run_sdp_inspection import (ENDPOINT, INSPECT_CONFIG, MAX_REQUEST_BYTES, OUT, ROOT, inspect, token)

TARGET_BYTES = MAX_REQUEST_BYTES - 16 * 1024  # headroom below the limit


def pack(records):
    """Return the packed string and, per document, the packed position of each text character (plus the end)."""
    out, pos, maps = ['['], 1, []
    for n, rec in enumerate(records):
        head = ('' if n == 0 else ', ') + '{"document_id": ' + json.dumps(rec['document_id']) + ', "text": "'
        out.append(head)
        pos += len(head)
        m = []
        for ch in rec['text']:
            m.append(pos)
            esc = json.dumps(ch, ensure_ascii=False)[1:-1]
            out.append(esc)
            pos += len(esc)
        m.append(pos)
        maps.append(m)
        out.append('"}')
        pos += 2
    out.append(']')
    packed = ''.join(out)
    assert json.loads(packed)[0]['text'] == records[0]['text']
    return packed, maps


def body_size(packed):
    return len(json.dumps({'inspectConfig': INSPECT_CONFIG, 'item': {'value': packed}}).encode())


def chunks(records, expected=None, budget=None):
    """Greedy split into consecutive groups that fit one request. Sizes add up per document (each packed
    object's request-body bytes); every group is checked exactly before it is sent. With a findings budget,
    a group also closes before its documents' expected findings (from an earlier per-document run) exceed it."""
    overhead = body_size('[]')
    group, size, found = [], overhead, 0
    for rec in records:
        own = body_size(pack([rec])[0]) - overhead + 2
        est = expected.get(rec['text_sha256'], 0) if expected else 0
        if group and (size + own > TARGET_BYTES or (budget and found + est > budget)):
            assert body_size(pack(group)[0]) <= MAX_REQUEST_BYTES
            yield group
            group, size, found = [], overhead, 0
        group.append(rec)
        size += own
        found += est
    if group:
        assert body_size(pack(group)[0]) <= MAX_REQUEST_BYTES
        yield group


def remap(finding, maps, docs):
    r = finding['location']['codepointRange']
    s, e = int(r.get('start', 0)), int(r['end'])
    for i, m in enumerate(maps):
        if m[0] <= s and e <= m[-1]:
            a = bisect.bisect_right(m, s) - 1
            b = bisect.bisect_left(m, e)
            text = docs[i]['text']
            f = {**finding, 'packed_quote': finding.get('quote'), 'quote': text[a:b],
                 'location': {'codepointRange': {'start': str(a), 'end': str(b)},
                              'packedCodepointRange': {'start': str(s), 'end': str(e)}}}
            return i, f
    return None, finding


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('inputs', nargs='+', type=Path)
    parser.add_argument('--findings-budget', type=int, help='close a request before the expected findings exceed '
                        'this (Google returns at most 3,000 findings per request)')
    parser.add_argument('--expected-from', type=Path, help='per-document run whose finding counts set expectations')
    args = parser.parse_args()
    expected = {}
    if args.expected_from:
        for line in open(args.expected_from / 'manifest.jsonl'):
            row = json.loads(line)
            expected[row['sha256']] = row.get('findings', 0)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8] + '_packed'
    run_dir = OUT / run_id
    (run_dir / 'responses').mkdir(parents=True, exist_ok=False)
    (run_dir / 'chunks').mkdir()
    config = {'run_id': run_id, 'started_utc': datetime.now(timezone.utc).isoformat(), 'endpoint': ENDPOINT,
              'item_type': 'TEXT_PACKED_JSON', 'inspect_config': INSPECT_CONFIG, 'target_request_bytes': TARGET_BYTES,
              'findings_budget': args.findings_budget, 'expected_from': str(args.expected_from or ''),
              'inputs': [str(p) for p in args.inputs]}
    auth = token()
    summary = {'requests': 0, 'documents': 0, 'findings': 0, 'findings_outside_text': 0, 'failed_requests': 0}
    with open(run_dir / 'manifest.jsonl', 'w') as manifest:
        for extraction in args.inputs:
            records = json.loads(extraction.read_text())['documents']
            for n, group in enumerate(chunks(records, expected, args.findings_budget)):
                packed, maps = pack(group)
                chunk_name = f'{extraction.stem}__{n:03d}.json'
                row, resp = inspect({'row': {'file': str(extraction.resolve().relative_to(ROOT)), 'chunk': chunk_name,
                                             'documents': [r['document_id'] for r in group]},
                                     'item': {'value': packed}}, auth)
                summary['requests'] += 1
                per_doc = [[] for _ in group]
                outside = 0
                if resp is not None:
                    (run_dir / 'chunks' / chunk_name).write_text(json.dumps(resp) + '\n')
                    for f in resp.get('result', {}).get('findings', []):
                        i, mapped = remap(f, maps, group)
                        if i is None:
                            outside += 1
                        else:
                            per_doc[i].append(mapped)
                else:
                    summary['failed_requests'] += 1
                summary['findings_outside_text'] += outside
                for rec, findings in zip(group, per_doc):
                    doc_row = {'file': row['file'], 'document_id': rec['document_id'], 'sha256': rec['text_sha256'],
                               'pdf_sha256': rec['pdf_sha256'], 'chunk': chunk_name, 'chunk_documents': len(group),
                               'request_bytes': row['request_bytes'], 'attempts': row['attempts'],
                               'status': row['status']}
                    if resp is not None:
                        name = (Path(rec['source_pdf']).relative_to('output').with_suffix('.json').as_posix()
                                .replace('/', '__'))
                        doc_row.update(findings=len(findings), response_file=f'responses/{name}',
                                       findings_truncated=resp.get('result', {}).get('findingsTruncated', False))
                        (run_dir / doc_row['response_file']).write_text(
                            json.dumps({'result': {'findings': findings}}) + '\n')
                    manifest.write(json.dumps(doc_row) + '\n')
                    summary['documents'] += 1
                    summary['findings'] += len(findings)
                print(f"{row['status']:<8} {len(group):>3} docs {row['request_bytes']:>7} B {outside:>3} outside  "
                      f"{chunk_name}", flush=True)
    config.update(finished_utc=datetime.now(timezone.utc).isoformat(), summary=summary)
    (run_dir / 'config.json').write_text(json.dumps(config, indent=2) + '\n')
    print(json.dumps(summary))
    print(run_dir)


if __name__ == '__main__':
    main()
