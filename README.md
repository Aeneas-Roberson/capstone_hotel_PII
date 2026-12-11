# capstone_hotel_PII

Synthetic hotel documents with exact answer keys, and the scripts used to test how well Google
Cloud Sensitive Data Protection (SDP) finds the guest information in them, how that changes when
the same documents are reformatted, and how it changes with the way documents are sent to Google.

The companion study on narrative medical records is in
[capstone_PII](https://github.com/Aeneas-Roberson/capstone_PII).

All guests, stays, staff and the hotel location are fictional. The document templates follow the
layout of a real Holiday Inn reservation confirmation, registration card, folio and front-desk
report, so the documents carry the Holiday Inn brand name and the confirmation email carries IHG's
corporate sender line. The hotel itself (Holiday Inn-Springfield, 3311 Bush Terrace, Springfield,
Ohio 45504) does not exist. The owner name and tax ID in the registration card and folio footers are
also invented in this repository; the study documents printed the owner statement and tax ID from
the reference folio there, so re-rendered cards and folios differ from the tested ones in that line.

## What is in the study

| Documents | Count | Source |
| --- | ---: | --- |
| Registration cards (with a handwritten guest signature) | 150 | one per reservation |
| Guest folios | 150 | one per reservation, paginated |
| Reservation confirmation emails | 150 | one per reservation |
| Today's Guests front-desk reports | 60 | five dates per month in 2025, 30 to 100 occupied rooms each |

The 510 clean documents are re-rendered four ways, giving 2,550 documents:

| Variant | Change |
| --- | --- |
| `lowercase` | every visible character lowercased |
| `uppercase` | every visible character uppercased |
| `street_suffix` | street suffixes written as USPS abbreviations (Terrace → Ter) |
| `phone_format` | phones written as (xxx) xxx-xxxx |

Each variant is applied the same way throughout every document, and every changed value is
recorded, so the answer keys stay exact.

## How the data is built

1. **100,000-person corpus** (`database/build_corpus.py`, settings in `config/generation.toml`,
   seed 42, reference date 2026-09-06). Adults 18 to 80, balanced over 48 states and D.C. Names,
   addresses, phones, emails, passports and driver's licenses come from the sources and research
   rules in `database/sources/`. Stored in PostgreSQL 17 (`database/schema.sql`, `guards.sql`,
   `migrations/`), with provenance for every generated value.
2. **500-profile guest pool** (`create_hotel_universe.py`, then `complete_hotel_profiles.py`,
   `apply_hotel_emails.py`, `apply_hotel_phone_numbers.py`). Sampled without replacement from the
   corpus, with cars and license plates (`license_plates.py`, `data/license_plate_research.md`),
   loyalty membership, passport dates, varied consumer email addresses and the phone suffixes in
   `data/phone_suffixes.txt`. The finished pool is saved in `output/hotel_universe/profiles.jsonl`.
3. **Reservations** (`generate_hotel_reservations.py`, seed 2026102701): 150 reservations, 128
   distinct primary guests, 48 with an additional guest. Saved in
   `output/hotel_reservations/reservations_838c24de/`.
4. **Today's Guests reports** (`generate_todays_guests.py`, seeds 2026102821 and 2026102822):
   60 reports, 3,571 guest rows. Saved in `output/hotel_reports/todays_guests_b563d0a6/`.
5. **Signatures** (`render_guest_signatures_model.py`): one handwritten signature per guest from a
   pretrained handwriting-synthesis model (Graves, 2013; the MIT-licensed PyTorch port
   [vickianand/handwriting-synthesis](https://github.com/vickianand/handwriting-synthesis)).
   Saved in `output/guest_signatures/`.
6. **Documents** (`render_reservation_cards.py`, `render_reservation_documents.py`,
   `render_todays_guests.py`, templates in `html_templates/`). HTML filled from the saved batches and
   printed to text-based PDFs with Chromium; `--variant` writes the formatting variants
   (`document_variants.py`). Every renderer checks its own output (`validation.json`).

Steps 1 to 4 read from or write to the PostgreSQL database. Their results, and the signatures, are
saved in `output/`, so the documents can be re-rendered without the database.

## Re-rendering the documents

Needs Python 3.11+, and `pdftotext` (Poppler) and Tesseract for the inspection step.

```
git clone https://github.com/Aeneas-Roberson/capstone_hotel_PII.git
cd capstone_hotel_PII
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

python database/render_reservation_cards.py output/hotel_reservations/reservations_838c24de
python database/render_reservation_documents.py output/hotel_reservations/reservations_838c24de
python database/render_todays_guests.py output/hotel_reports/todays_guests_b563d0a6
# the same three commands with --variant lowercase|uppercase|street_suffix|phone_format
```

## Testing with Google

The project comes from `$GOOGLE_CLOUD_PROJECT` or `gcloud config get-value project`; requests use
`gcloud auth print-access-token`.

| Script | What it does |
| --- | --- |
| `inspection/extract_pdf_text.py` | Text from each PDF (`pdftotext -layout`) |
| `inspection/ocr_pdf_text.py` | Text from 300 dpi page images (Tesseract) |
| `inspection/build_answer_keys.py` | Answer keys with the exact character position of every value |
| `inspection/run_sdp_inspection.py` | `content:inspect`, one document per request, as text or as PDF bytes |
| `inspection/run_sdp_packed_json.py` | Many documents per request as a JSON table |
| `inspection/score_sdp.py` | Scores by character position: lenient (any overlap) and strict (exact) |
| `inspection/score_sdp_quotes.py` | Scores by words in Google's quotes, so text, PDF, OCR and JSON compare |

Configuration: 18 infoTypes (person, first and last name, street address, location, phone, email,
passport, US passport, date, date of birth, US state, domain, URL, organization, credit card, VIN,
US driver's license), minimum likelihood POSSIBLE, quotes included, global location.

## Results

- `results/formatting_variants/`: the clean set and each variant, sent as text and scored by
  character position, with paired cluster-bootstrap intervals (`README.md`, `metrics.csv`).
- `results/submission_methods/`: the same documents sent six ways (text, text repeated, PDF, OCR
  text, packed JSON within the 3,000-finding cap, packed JSON limited only by the 0.5 MB request
  size), scored by words.

## Tests

```
python -m unittest database.test_generation_settings database.test_population_logic \
    database.test_variation_settings
cd database && python -m unittest test_generation_logic test_license_plates test_reservation_cards
```

`database/test_database.py` and `database/test_bulk_integrity.py` also need the PostgreSQL server
(`database/manage_postgres.py start`).

## Data sources

- First names: the top 1,000 boys' and girls' names lists from What to Expect, retrieved 2026-09-06 (`database/sources/*_names*.json`, with the page hash in `*_names_source.json`).
- Surnames: U.S. Census Bureau 1990 surname list (`last-name.txt`).
- ZIP codes and cities: SimpleMaps US ZIP codes, basic v1.95.1 (CC BY 4.0).
- Area codes by state: `us_area_codes.csv`, extracted from a published U.S. area-code list.
- License plate and driver's-license formats: state DMV pages and collector records, linked in
  `data/license_plate_research.md` and `database/sources/license_rules.json`.
