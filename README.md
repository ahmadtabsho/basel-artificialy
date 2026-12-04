# Elsinore invoice pipeline — Apertus × PaddleOCR × TabPFN

Sovereign, auditable accounts-payable automation for the Hack Apertus challenge: 600 vendor invoices
(born-digital PDFs, scans, phone photos) → structured extraction + `pay` / `not_pay` disposition with an
audit trail. All language-model calls go to **Apertus v1.5** hosted at CSCS (Swiss) via the Keera gateway;
everything else runs locally.

## Results

**Public leaderboard (100 of the 200 test invoices): 1.00000**

| Submission | Public score | What changed |
|---|---|---|
| v1 | 0.98426 | first full pipeline run |
| v2 | 0.99884 | OCR orientation fix, 13 field fixes found by dual-OCR cross-check, 1 disposition fix |
| v3 | **1.00000** | IBAN country-prefix fix (one invoice) |

Score = extraction score (weighted per field) × balanced accuracy of `pay` / `not_pay`.

### 400 labelled training invoices

| Stage | Metric | Score |
|---|---|---|
| Extraction (15 schema fields) | mean field accuracy | **100 %** (400/400 docs fully correct) |
| Hard audit rules | precision on train | **100 %** for every rule; 0 false rejections of `pay` invoices |
| Disposition — rules + TabPFN v2 | 5-fold CV accuracy / log-loss | **100 % / 0.0010** |
| Disposition — rules + TabPFN v2 | GroupKFold by vendor (unseen vendors) | **100 % / 0.0008** |
| Baseline — rules + LightGBM | 5-fold CV accuracy / log-loss | 99.75 % / 0.0063 |

Caveat: the audit rules were designed while studying these 400 invoices, so the CV numbers are an
optimistic estimate of test performance. Features are computed from the pipeline's **own** extractions
(not the ground-truth JSON), so the classifier is trained on the same noise it sees at test time.

Test set (200 invoices): 108 `not_pay` (hard rule), 92 `pay` (TabPFN P(not_pay) ≤ 0.002) →
`outputs/submission.csv`, with per-invoice evidence in `outputs/audit_trail.jsonl`.
Earlier submissions are kept as `outputs/submission_v1.csv` and `outputs/submission_v2_099884.csv`.

### Fixes behind v1 → v3

Every fix is a general rule, checked against the training set (which stayed at 400/400) before use.

- **OCR line classifier flipped short numbers.** RapidOCR's per-line 180° classifier (`use_cls`) turned
  short numeric boxes upside down: `00098` → `86000`, `00001` → `10000`. It is now off; page orientation is
  still found once per page at ingest. `scripts/reocr_nocls.py` re-reads old caches without it.
- **Zoomed header/footer OCR.** The rescue pass re-reads the top 30 % and bottom 20 % of each page at
  5× scale (`text3`), where small footer text (UID, IBAN, legal form) lives.
- **Dual-OCR cross-check** (`scripts/crosscheck.py`). Each scan is re-extracted from Tesseract text only
  and compared with the PaddleOCR-based extraction; every disagreement was resolved by a rule:
  - `l'lndustrie` → `l'Industrie` (lower-case l before a consonant after an apostrophe);
  - zip glued to the city (`1100 Wien`) is split; canton suffixes only come from the same line;
  - RF references continued across a line break try contiguous continuations first;
  - more date labels (`data documento`, `Belegdatum`, `payable jusqu'au`, `zahlbar innert`, …);
  - the QR-bill message wins for the invoice number when it has an invoice-number format;
  - terms consistency: if issue date + payment term ≠ due date and the date (due − term) is printed,
    that date is the issue date.
- **Legal-form canonicalisation** (`canon_legal`): OCR-mangled legal forms are mapped to the nearest
  valid spelling, but a form that is already valid (`SA`, `Sàrl`, `S.à r.l.`) is never changed.
- **IBAN country-prefix fix.** Apertus once read `GR61 0161 …` as `CH91 0161 …`. If the LLM's IBAN is
  not in the text, the printed token with the same account part (after `CCkk`) is used instead.

Dataset conventions the pipeline follows: planted typos are kept exactly as printed; blacked-out fields
are `null`; with no printed due date, due = issue date + payment term; "Place, date" is the issue date.

## Architecture

```
PDF ──► 1 INGEST ──────────► 2 EXTRACT ────────────► 3 AUDIT ─────────► 4 CLASSIFY ──► 5 ORCHESTRATE
        text layer (PyMuPDF)   Apertus-70B: verbatim     elsinore.sqlite     TabPFN v2       hard rule → not_pay
        PP-OCRv6 (RapidOCR)    spans, JSON-schema        vendors/blacklist/   (GPU, in-       P<0.15 → pay
        Swiss QR-bill (zxing)  constrained decoding      paid_invoices,       context on      P>0.85 → not_pay
        deskewed layout        + QR-bill fusion          VAT arithmetic,      400 rows)       else Apertus-70B-
        Tesseract rescue OCR   + deterministic parsers   IBAN/UID checksums                   thinking adjudicates
```

**1. Ingestion** (`elsinore/ingest.py`). 358/400 training PDFs are image-only. Born-digital pages use the
text layer (no OCR noise); scans/photos go through PaddleOCR PP-OCRv6 det+rec on ONNX Runtime (RapidOCR —
PaddlePaddle has no Python 3.14 build) with orientation search. Lines are rebuilt from word boxes after
estimating page skew, because on tilted photos naive y-grouping glues labels to the neighbouring row's amount.
Every page is scanned for a **Swiss QR-bill**, whose payload gives IBAN, creditor name/address, amount,
currency and reference with zero OCR error (typos in names are encoded as printed).

**2. Extraction** (`elsinore/extract.py`). Apertus only *locates* fields: it returns verbatim text spans
under a strict JSON schema. Python does all normalisation (dates, Swiss/EU number formats, IBAN spacing),
because in testing the LLM converted `13.07.2025` to `1307-07-20` and its vision mode "corrected"
the deliberate typo *Auttomatisme* and hallucinated digits. Safeguards, each measured on train:
- QR-bill fields win over OCR; spans are re-anchored to the document text so typos survive;
- validators from the data's formats (invoice-number patterns, 27-digit/RF references with ISO-11649
  checksum, IBAN length per country, UID `CHE-ddd.ddd.ddd`), with regex fallbacks;
- amounts must literally appear in the document (the LLM invents totals for blanked fields);
- table-header and stacked-label date reading from OCR word geometry; due date = issue date + payment
  term when no date is printed (the dataset's convention);
- OCR repair: `l/I` in legal forms, `0ktober`, apostrophe-read-as-1 (`58'879` → `581879`) when the
  arithmetic proves it;
- **rescue pass**: if a mandatory field is empty on a scan, a second OCR engine (Tesseract) re-reads the
  page and Apertus is asked again — a false null would otherwise trigger the "missing field" reject rule.

**3. Audit** (`elsinore/audit.py`). 63 deterministic features + human-readable findings. Hard rules
(100 % precision on train): missing mandatory field, unknown vendor UID, blacklisted UID/IBAN/name,
IBAN ≠ vendor master, IBAN registered to another vendor, already-paid invoice number, invalid IBAN/UID
checksum, decimal-shifted total, subtotal + VAT ≠ total (> 1 cent), implied VAT rate not a Swiss rate.

**4. Classification** (`elsinore/classify.py`). TabPFN v2 (open weights, CUDA) in-context over the audit
features; hard rules override to P = 1. Set `TABPFN_TOKEN` + `TABPFN_VERSION=v2.5` to use TabPFN-2.5.

**5. Orchestration** (`elsinore/orchestrator.py`). Batch state machine with fast paths and Apertus
adjudication of uncertain cases (none on this test set), plus an **agent mode** in which Apertus-70B drives
the same tools via native tool calling and writes the rationale:

```
python run.py agent --doc doc-0533b72473e4
  [agent] -> ingest_pdf -> extract_fields -> audit_against_sqlite -> predict_risk -> finalize
decision: not_pay — UID missing and IBAN does not match the vendor master of Christen Management AG
```

## Running

```bash
pip install -r requirements.txt            # + CUDA torch, + Tesseract binary for the rescue pass
# .env:  KEERA_API_KEY=...   KEERA_BASE_URL=https://gateway.keera.ch/api/v1   DATA_DIR=D:/hackapertus-artificialy
python run.py ingest  --workers 6          # ~40 min CPU for 600 PDFs (cached in cache/ocr)
python run.py extract --workers 10         # Apertus-70B, ~35 min (cached in cache/extract, cache/llm)
python scripts/rescue_missing.py           # second-engine OCR for documents with empty fields
python scripts/crosscheck.py test          # optional: Tesseract-only re-extraction, lists disagreements
python run.py eval-extract                 # field accuracy vs train.csv
python run.py cv                           # TabPFN vs LightGBM, stratified + vendor-grouped CV
python run.py predict --adjudicate         # outputs/submission.csv + outputs/audit_trail.jsonl
```

All Apertus responses are cached by request hash, so reruns are reproducible and free.

## Files

| Path | Purpose |
|---|---|
| `run.py` | CLI: ingest, extract, eval-extract, cv, predict, agent |
| `elsinore/ingest.py` | text layer / PP-OCRv6 / Tesseract / zoomed OCR, QR detection, OCR cache |
| `elsinore/extract.py` | Apertus span extraction + deterministic fusion and repair rules |
| `elsinore/audit.py` | SQLite audit, features and hard rules |
| `elsinore/classify.py` | TabPFN v2 (and LightGBM baseline), cross-validation |
| `elsinore/orchestrator.py` | batch routing, Apertus adjudication, agent mode |
| `elsinore/config.py` | paths, gateway settings (from `.env`), buyer identity, routing thresholds |
| `elsinore/models.py` | Pydantic schema mirroring `extraction.schema.json` + Apertus span schema |
| `elsinore/qrbill.py` | Swiss QR-bill (SPC 0200) parser |
| `elsinore/normalize.py` | amount/date/IBAN/UID parsers and validators |
| `elsinore/apertus.py` | cached Keera client: guided JSON, tool calls, truncated-JSON repair |
| `elsinore/evaluate.py` | field-level extraction evaluation |
| `scripts/crosscheck.py` | dual-OCR cross-check (Tesseract-only re-extraction) |
| `scripts/reocr_nocls.py` | re-OCR cached scans without the line orientation classifier |
| `scripts/rescue_missing.py` | rescue pass for documents with empty mandatory fields |
| `scripts/patch*.py` | history of rule patches applied to `extract.py` / `normalize.py` (already applied) |
| `scripts/sample_eval.py`, `scripts/show.py` | tuning loop / OCR inspection helpers |

Not committed: `.env` (API key), `cache/` (OCR, LLM and extraction caches; rebuilt by the commands above).
