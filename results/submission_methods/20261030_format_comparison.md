# Repeatability, input format, and OCR comparison (October 30, 2026)

Same 2,550 documents, answer keys, and Google configuration as `../formatting_variants/` (18 infoTypes, POSSIBLE).
Only the way the documents reach Google changes.

| Run | What Google received | Run folder (`output/sdp_inspections/`) | Requests |
| --- | --- | --- | ---: |
| Text | pdftotext text, one document per request | `20261030T051836Z_93b1527c` + 3 small reruns | 2,550 |
| Text repeat | Identical requests, sent again | `20261030T062124Z_f93f4b40` | 2,550 |
| PDF | The PDF files themselves; Google extracts and OCRs them | `20261030T062835Z_55a4109a` | 2,545 |
| OCR text | Tesseract 5.5.3 text from 300 dpi page images, one document per request | `20261030T065417Z_45375034` (text in `output/text_extractions/20261030T062115Z_14153f33_ocr`) | 2,550 |
| JSON packed | Many documents in one JSON array per request, sized to stay under Google's 3,000-finding cap | `20261030T063419Z_d41d2a09_packed` | 140 |
| JSON size-only | As many documents per JSON request as the 0.5 MB limit allows | `20261030T062920Z_74d6689e_packed` | 54 |

Five phone_format cards are larger than Google's 0.5 MB request limit as PDFs. They were not sent in the PDF run.

## Scoring

PDF findings come with quotes but no character positions, and OCR text has different positions from the answer
keys. To compare all six runs the same way, they are scored by words (`inspection/score_sdp_quotes.py`). For
each document and category, the words in Google's quotes are matched against the words of the answer-key values.
On the text run, this gives nearly the same numbers as the character-offset scoring
(e.g. clean names F1 0.910 vs 0.913).

## F1 by input format (word level)

| Variant | Category | Text | Text repeat | PDF | OCR text | JSON packed | JSON size-only |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| clean | name | 0.910 | 0.910 | 0.906 | 0.906 | 0.875 | 0.483 |
| clean | street address | 0.938 | 0.938 | 0.897 | 0.932 | 0.828 | 0.666 |
| clean | phone | 0.973 | 0.973 | 0.973 | 0.947 | 0.973 | 0.825 |
| clean | email | 0.999 | 0.999 | 0.999 | 0.991 | 0.999 | 0.861 |
| clean | all | **0.929** | **0.929** | **0.918** | **0.923** | **0.889** | **0.614** |
| lowercase | street address | 0.865 | 0.866 | 0.793 | 0.875 | 0.764 | 0.623 |
| uppercase | street address | 0.850 | 0.850 | 0.847 | 0.872 | 0.814 | 0.616 |
| street_suffix | street address | 0.903 | 0.905 | 0.737 | 0.893 | 0.633 | 0.508 |
| phone_format | phone | 0.973 | 0.973 | 0.973 | 0.921 | 0.973 | 0.822 |
| lowercase | all | 0.930 | 0.930 | 0.915 | 0.931 | 0.909 | 0.586 |
| uppercase | all | 0.906 | 0.906 | 0.907 | 0.907 | 0.879 | 0.583 |
| street_suffix | all | 0.922 | 0.922 | 0.891 | 0.914 | 0.859 | 0.591 |
| phone_format | all | 0.929 | 0.929 | 0.919 | 0.919 | 0.890 | 0.615 |

Guest-only recall on clean documents:

| Run | Name | Address | Phone | Email |
| --- | ---: | ---: | ---: | ---: |
| Text | 0.839 | 0.937 | 0.747 | 0.994 |
| PDF | 0.841 | 0.734 | 0.747 | 0.994 |
| OCR text | 0.837 | 0.851 | 0.747 | 0.971 |
| JSON packed | 0.778 | 0.520 | 0.747 | 0.994 |

Every row is in `20261030_format_comparison.csv`; each run's full table is in `20261030_words_*/metrics_words.csv`.

## What it shows

1. **Repeatability.** The repeat run returned identical findings for 2,425 of 2,550 documents (95%). The rest
   differ in 266 of about 239,000 findings, mostly LOCATION, STREET_ADDRESS, and ORGANIZATION_NAME spans whose
   boundaries shift. Every score moved by 0.005 or less, so the variant results are repeatable. The clean
   card, confirmation, and Today's Guests runs from October 28 also match today's for 352 of 360 documents.
2. **Plain text sent one document at a time scores best.** Sending the PDFs is slightly worse overall (0.918 vs
   0.929), almost entirely on addresses. As a PDF, guest addresses are found far less often (recall 0.734 vs
   0.937), mainly on registration cards (0.574 vs 0.941; folios 0.880 vs 0.934), and abbreviated suffixes hurt much more (0.737 vs 0.903).
   Google also reads the handwritten signatures from the PDF images (e.g. "Gregory tombardo" as a name), which
   text extraction never sees.
3. **Running OCR first works about as well as plain text (0.923)** and better than sending the PDF. Tesseract
   kept 99.9% of name and address words and 98% of phone words. OCR text is the most robust to the case and
   suffix changes for addresses. Its losses are OCR misreads: the phone_format "(xxx)" numbers (0.921) and some
   emails.
4. **One big JSON payload is worse, and much worse if it is too big.** Google returns at most 3,000 findings
   per request. With as many documents as fit in 0.5 MB, 38 of 54 requests hit that cap and silently lost the
   rest, so F1 fell to 0.614. Keeping each request under the cap avoids the loss but still costs 4 points
   (0.889). The loss is mostly in guest addresses (recall 0.520; cards 0.280). I haven't confirmed the
   cause. A likely one is that JSON escapes every line break as a literal `\n`, which breaks up the table
   layout Google relies on.

## Cost

About 0.86 GiB was sent in these runs, mostly the PDFs (0.79 GiB). With earlier runs, this month's usage is about
1.0 GiB against the 1 GiB free tier. Any overage is a few cents at $3/GiB.
