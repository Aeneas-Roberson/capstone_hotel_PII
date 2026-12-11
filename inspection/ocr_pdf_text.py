"""OCR each PDF's rendered pages into one JSON file per input directory, in extract_pdf_text.py's format.

Each page is rendered to a 300 dpi grayscale PNG with pdftoppm and read by Tesseract (English, default page
segmentation, interword spaces preserved). Pages are joined with form feeds, as pdftotext does. The PDF's own
text layer is never read. Only files named like a document ID (RSV-…-NNN.pdf, TGR-…-NN.pdf) are read, so
stray copies such as "RSV-838c24de-001 2.pdf" are ignored. An existing extraction is never replaced.

    python inspection/ocr_pdf_text.py DIR [DIR ...]   # each DIR holds *.pdf
"""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import uuid
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / 'text_extractions'
DPI = 300
RENDER = ['pdftoppm', '-r', str(DPI), '-gray', '-png']
OCR = ['tesseract', '-l', 'eng', '-c', 'preserve_interword_spaces=1']
DOCUMENT_NAME = re.compile(r'^(RSV|TGR)-[0-9a-f]{8}-\d+\.pdf$')
WORKERS = 8


def ocr(path):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(RENDER + [str(path), f'{tmp}/page'], check=True)
        pages = []
        for png in sorted(Path(tmp).glob('page-*.png'), key=lambda p: int(p.stem.split('-')[-1])):
            pages.append(subprocess.run(OCR + [str(png), '-'], capture_output=True, text=True, check=True).stdout)
    text = ''.join(p.rstrip('\n') + '\n\f' for p in pages)
    return {'document_id': path.stem, 'source_pdf': str(path.relative_to(ROOT)),
            'pdf_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'text_sha256': hashlib.sha256(text.encode()).hexdigest(), 'pages': len(pages), 'text': text}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('dirs', nargs='+', type=Path)
    args = parser.parse_args()
    versions = {'pdftoppm': subprocess.run(['pdftoppm', '-v'], capture_output=True, text=True).stderr.splitlines()[0],
                'tesseract': subprocess.run(['tesseract', '--version'], capture_output=True, text=True).stdout.splitlines()[0]}
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8] + '_ocr'
    run_dir = OUT / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(WORKERS) as pool:
        for d in args.dirs:
            paths = sorted(p for p in d.resolve().glob('*.pdf') if DOCUMENT_NAME.match(p.name))
            records = list(pool.map(ocr, paths))
            name = '__'.join(d.resolve().relative_to(ROOT / 'output').parts[:-1]) + '.json'
            (run_dir / name).write_text(json.dumps({
                'extractor': f"{' '.join(RENDER)} | {' '.join(OCR)}", 'extractor_version': versions,
                'created_utc': datetime.now(timezone.utc).isoformat(), 'documents': records},
                indent=2, ensure_ascii=False) + '\n')
            print(f'{len(records):>4} documents -> {run_dir / name}', flush=True)
    print(run_dir)


if __name__ == '__main__':
    main()
