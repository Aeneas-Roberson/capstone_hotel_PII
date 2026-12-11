# Google SDP evaluation: clean set and four text variants (October 30, 2026)

All 2,550 documents (510 clean, plus 510 each in lowercase, uppercase, street_suffix, and phone_format) were
inspected as plain text with `content:inspect` and scored against occurrence-level answer keys.

## Inputs and settings

| Item | Value |
| --- | --- |
| Text | `output/text_extractions/20261030T050600Z_bf7fba8b` (pdftotext -layout) |
| Answer keys | `output/answer_keys/20261030T050600Z_bf7fba8b` (`inspection/build_answer_keys.py`) |
| Inspection runs | `output/sdp_inspections/20261030T051836Z_93b1527c` (main), plus `…052422Z_211f227c`, `…052423Z_4ae53585`, `…052426Z_8018593e` |
| Configuration | 18 infoTypes, minLikelihood POSSIBLE, includeQuote, global location |
| Failures | 9 requests in the main run hit the 600-requests-per-minute quota (HTTP 429) after 4 attempts. They were re-inspected one minute later in the three small runs, and all succeeded. Nothing was truncated. |
| Cost | About 23 MB of request bytes, which is inside the 1 GiB/month free tier |
| Scoring | `inspection/score_sdp.py`; rules are in its docstring |

Scored categories: person name (PERSON_NAME, FIRST_NAME, LAST_NAME), street address, phone, email, and passport
(secondary). **Lenient** means any overlap counts. **Strict** means a finding contains no text beyond the annotated
value and covers all of it. Intervals are 95% cluster-bootstrap intervals that resample reservations (card, folio,
and confirmation together) and Today's Guests reports.

## Results by variant (all document types)

F1 change is relative to clean, with paired bootstrap intervals.

| Variant | Category | Lenient F1 | Change | Strict F1 | Change |
| --- | --- | ---: | ---: | ---: | ---: |
| clean | name | 0.913 | – | 0.903 | – |
| clean | street address | 0.993 | – | 0.786 | – |
| clean | phone | 0.973 | – | 0.973 | – |
| clean | email | 1.000 | – | 0.997 | – |
| lowercase | name | 0.952 | **+0.040** (0.037, 0.042) | 0.930 | +0.027 |
| lowercase | street address | 0.938 | **−0.055** (−0.059, −0.051) | 0.717 | −0.068 |
| uppercase | name | 0.914 | +0.001 | 0.903 | 0.000 |
| uppercase | street address | 0.941 | **−0.052** (−0.056, −0.048) | 0.687 | **−0.098** (−0.106, −0.090) |
| street_suffix | street address | 0.954 | **−0.039** (−0.046, −0.031) | 0.738 | −0.047 |
| phone_format | phone | 0.973 | 0.000 | 0.973 | 0.000 |

Variants leave categories they do not touch unchanged. Email stays at 1.000 in every variant. Lenient
precision is at least 0.99 in every row of `metrics.csv`, so the lenient changes in F1 come from recall. Strict
precision falls when Google stretches an address over nearby labels or text.

## Same value before and after the change (paired)

| Variant | Category | Changed values | Found clean | Found variant | Lost | Gained |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| lowercase | street address | 1,464 | 1,444 | 1,295 | 160 | 11 |
| uppercase | street address | 1,464 | 1,444 | 1,297 | 159 | 12 |
| street_suffix | street address | 1,286 | 1,267 | 1,159 | 113 | 5 |
| phone_format | phone | 732 | 694 | 694 | 0 | 0 |
| lowercase | name | 9,679 | 8,458 | 8,667 | 84 | 293 |
| uppercase | name | 8,000 | 7,160 | 7,198 | 35 | 73 |

## Where the address losses are

| Document / address | clean | lowercase | uppercase | street_suffix |
| --- | ---: | ---: | ---: | ---: |
| Card, guest address | 141/150 | 148/150 | 148/150 | 139/150 |
| Folio, guest address | 139/150 | 133/150 | 135/150 | 134/150 |
| Folio, hotel "3311 Bush Terrace" header/footer | 564/564 | 564/564 | 604/604 | **463/564** |
| Confirmation, IHG sender line "Three Ravinia Dr. Suite 100 Atlanta GA" | 150/150 | **0/150** | **0/150** | 150/150 |

Most of the address drop is in two fixed template lines, not in guest addresses:
- In the case variants, Google stops finding the IHG sender address.
- In the suffix variant, it misses "3311 Bush Ter" on folios.

Guest addresses move only a few points. Changing the case actually helps on cards. Guest-only address recall:
clean 0.933, lowercase 0.937, uppercase 0.943, street_suffix 0.910.

## Other observations

- **Guest phones.** Card guest-phone recall is 0.747 in every variant. All 38 missed numbers have an exchange code
  starting with 0 or 1, which is invalid in the North American Numbering Plan. All 112 valid guest phones are found.
  This is a property of the data (the phone suffixes from `numbers.txt`), not of the variants.
- **Passports.** Passport numbers (letter + 8 digits) are never detected (0/150 in every variant).
- **Names.** Lowercasing raises name recall on Today's Guests reports (0.830 to 0.876) and folios (0.848 to
  0.874). Confirmation names have the lowest recall (about 0.73), because the greeting's first name alone
  ("Gregory, your reservation…") is missed in 64 of 150 clean confirmations.
- **Occurrence counts.** These differ slightly between variants. Case changes reflow table cells, so a wrapped
  Today's Guests name can become one occurrence instead of two. Uppercase folios also gain pages, which adds
  hotel headers. The paired table pairs names by text and reports the rest as unpaired (2,199 lowercase names).
- **Precision.** False positives are rare: words like "DELAY" and "Diamond" (market segment and loyalty tier)
  tagged as names. Names inside emails or street names (e.g. "Bush" in "3311 Bush Terrace") are counted
  separately as "nested", not as false positives.

## Files

`metrics.csv` (every variant × document type × category), `paired_changed_occurrences.csv`, `occurrences.csv`
(one row per answer-key occurrence with its outcome), `detections.csv` (one row per Google detection with its
outcome), `other_infotypes.csv`, `run.json`.
