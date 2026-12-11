"""Extract each PDF's text layer into one JSON file per input directory, for plain-text inspection.

Uses pdftotext -layout so table rows stay on one line. Embedded images, such as signatures, are not
read; this extraction has no OCR. Each record keeps the source PDF's hash alongside the text and its hash.
An existing extraction is never replaced.

    python inspection/extract_pdf_text.py DIR [DIR ...]   # each DIR holds *.pdf
"""
import argparse
import hashlib
import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'text_extractions'
COMMAND = ['pdftotext', '-layout', '-enc', 'UTF-8']


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('dirs', nargs='+', type=Path)
    args = parser.parse_args()
    version = subprocess.run(['pdftotext', '-v'], capture_output=True, text=True).stderr.splitlines()[0]
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8]
    run_dir = OUT / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    for d in args.dirs:
        records = []
        for path in sorted(d.resolve().glob('*.pdf')):
            text = subprocess.run(COMMAND + [str(path), '-'], capture_output=True, text=True, check=True).stdout
            records.append({'document_id': path.stem, 'source_pdf': str(path.relative_to(ROOT)),
                            'pdf_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                            'text_sha256': hashlib.sha256(text.encode()).hexdigest(), 'text': text})
        # e.g. reservation_cards/reservations_838c24de/pdf -> reservation_cards__reservations_838c24de.json
        name = '__'.join(d.resolve().relative_to(ROOT / 'output').parts[:-1]) + '.json'
        (run_dir / name).write_text(json.dumps({'extractor': ' '.join(COMMAND), 'extractor_version': version,
                                                'created_utc': datetime.now(timezone.utc).isoformat(),
                                                'documents': records}, indent=2, ensure_ascii=False) + '\n')
        print(f'{len(records):>4} documents -> {run_dir / name}')


if __name__ == '__main__':
    main()
