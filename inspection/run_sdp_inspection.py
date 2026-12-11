"""Inspect PDF batches with Google Sensitive Data Protection through content:inspect, as PDF bytes or extracted text.

Each run gets its own directory under output/sdp_inspections/. It saves the frozen request settings,
one raw response per document, and a manifest row per document with its hash, size, attempts, timing,
and status. Failures are recorded and never silently retried into success. An existing run is never replaced.

    python inspection/run_sdp_inspection.py DIR [DIR ...]           # each DIR holds *.pdf
    python inspection/run_sdp_inspection.py --text JSON [JSON ...]  # extract_pdf_text.py output
    python inspection/run_sdp_inspection.py --text JSON [JSON ...] --only ID [ID ...]  # pilot
"""
import argparse
import base64
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'sdp_inspections'
PROJECT = os.environ.get('GOOGLE_CLOUD_PROJECT') or subprocess.run(
    ['gcloud', 'config', 'get-value', 'project'], capture_output=True, text=True, check=True).stdout.strip()
LOCATION = 'global'
ENDPOINT = f'https://dlp.googleapis.com/v2/projects/{PROJECT}/locations/{LOCATION}/content:inspect'
MAX_REQUEST_BYTES = 512 * 1024  # documented 0.5 MB content-method limit
INFO_TYPES = ['PERSON_NAME', 'FIRST_NAME', 'LAST_NAME', 'STREET_ADDRESS', 'LOCATION', 'PHONE_NUMBER',
              'EMAIL_ADDRESS', 'PASSPORT', 'US_PASSPORT', 'DATE', 'DATE_OF_BIRTH', 'US_STATE', 'DOMAIN_NAME',
              'URL', 'ORGANIZATION_NAME', 'CREDIT_CARD_NUMBER', 'VEHICLE_IDENTIFICATION_NUMBER',
              'US_DRIVERS_LICENSE_NUMBER']
INSPECT_CONFIG = {
    'infoTypes': [{'name': n} for n in INFO_TYPES],
    'minLikelihood': 'POSSIBLE',
    'includeQuote': True,
    'limits': {'maxFindingsPerRequest': 0},  # 0 = service maximum (3,000)
}
WORKERS = 6
MAX_ATTEMPTS = 6  # backoff reaches 64 s, past the per-minute quota window
RETRY_CODES = {429, 500, 502, 503, 504}


def token():
    return subprocess.run(['gcloud', 'auth', 'print-access-token'], capture_output=True, text=True, check=True).stdout.strip()


def pdf_documents(dirs):
    """Each PDF is sent as its own bytes; Google does the parsing."""
    for path in (p.resolve() for d in dirs for p in sorted(d.glob('*.pdf'))):
        raw = path.read_bytes()
        yield {'source': path, 'row': {'file': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(raw).hexdigest(),
                                       'file_bytes': len(raw)},
               'item': {'byteItem': {'type': 'PDF', 'data': base64.b64encode(raw).decode()}}}


def text_documents(extractions, only=None):
    """Each record of an extract_pdf_text.py JSON file is sent as a plain-text value."""
    for extraction in extractions:
        for rec in json.loads(extraction.read_text())['documents']:
            if only and rec['document_id'] not in only:
                continue
            yield {'source': ROOT / rec['source_pdf'],
                   'row': {'file': str(extraction.resolve().relative_to(ROOT)), 'document_id': rec['document_id'],
                           'sha256': rec['text_sha256'], 'pdf_sha256': rec['pdf_sha256'],
                           'file_bytes': len(rec['text'].encode())},
                   'item': {'value': rec['text']}}


def inspect(doc, auth):
    body = json.dumps({'inspectConfig': INSPECT_CONFIG, 'item': doc['item']}).encode()
    row = {**doc['row'], 'request_bytes': len(body), 'attempts': [], 'status': None}
    if len(body) > MAX_REQUEST_BYTES:
        row['status'] = 'skipped_over_size_limit'
        return row, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        req = urllib.request.Request(ENDPOINT, data=body, headers={
            'Authorization': 'Bearer ' + auth, 'x-goog-user-project': PROJECT, 'Content-Type': 'application/json'})
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.load(r)
            row['attempts'].append({'attempt': attempt, 'http': 200, 'seconds': round(time.monotonic() - start, 3)})
            result = resp.get('result', {})
            row.update(status='ok', findings=len(result.get('findings', [])),
                       findings_truncated=result.get('findingsTruncated', False))
            return row, resp
        except urllib.error.HTTPError as e:
            row['attempts'].append({'attempt': attempt, 'http': e.code, 'seconds': round(time.monotonic() - start, 3),
                                    'error': e.read().decode(errors='replace')[:2000]})
            if e.code not in RETRY_CODES:
                break
        except (urllib.error.URLError, TimeoutError) as e:
            row['attempts'].append({'attempt': attempt, 'http': None, 'seconds': round(time.monotonic() - start, 3),
                                    'error': repr(e)})
        time.sleep(2 ** attempt)
    row['status'] = 'failed'
    return row, None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('inputs', nargs='+', type=Path, help='PDF directories, or extraction JSON files with --text')
    parser.add_argument('--text', action='store_true', help='send extract_pdf_text.py records as plain text')
    parser.add_argument('--only', nargs='+', help='with --text: send only these document IDs (pilots)')
    args = parser.parse_args()
    docs = list(text_documents(args.inputs, set(args.only or [])) if args.text else pdf_documents(args.inputs))
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8]
    run_dir = OUT / run_id
    (run_dir / 'responses').mkdir(parents=True, exist_ok=False)
    config = {'run_id': run_id, 'started_utc': datetime.now(timezone.utc).isoformat(), 'endpoint': ENDPOINT,
              'item_type': 'TEXT' if args.text else 'PDF', 'inspect_config': INSPECT_CONFIG,
              'inputs': [str(p) for p in args.inputs], 'only': args.only, 'document_count': len(docs)}
    (run_dir / 'config.json').write_text(json.dumps(config, indent=2) + '\n')
    auth = token()
    with ThreadPoolExecutor(WORKERS) as pool, open(run_dir / 'manifest.jsonl', 'w') as manifest:
        for doc, (row, resp) in zip(docs, pool.map(lambda d: inspect(d, auth), docs)):
            path = doc['source']
            # Named after the source PDF in both modes, so PDF and text runs line up file for file.
            name = path.relative_to(ROOT / 'output').with_suffix('.json').as_posix().replace('/', '__')
            if resp is not None:
                row['response_file'] = f'responses/{name}'
                (run_dir / row['response_file']).write_text(json.dumps(resp) + '\n')
            manifest.write(json.dumps(row) + '\n')
            print(f"{row['status']:<8} {row.get('findings', '-'):>4} {path.name}", flush=True)
    config['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (run_dir / 'config.json').write_text(json.dumps(config, indent=2) + '\n')
    print(run_dir)


if __name__ == '__main__':
    main()
