# How it works: from an invoice PDF to `pay` / `not_pay`

This explains the whole system, from scratch to the submission, and follows one real train invoice
through every stage. Best leaderboard score so far: **0.95035** (the `submission.csv` in this
branch). On the 400 train invoices: extraction 0.9797 × balanced accuracy 0.9654 = **0.9459**.

The source of every file, with comments, is in [`docs/code_walkthrough.md`](docs/code_walkthrough.md).

---

## 1. The task

Elsinore Research AG receives vendor invoices as PDFs: generated PDFs, scans and phone photos, in
German, French, Italian or English. For each invoice the system must:

1. **Read it**: return its fields as a JSON object (`InvoiceExtraction` in `utils/models.py`):
   - invoice number, issue date and due date;
   - currency, subtotal (net) and total;
   - the vendor's name, address and Swiss UID;
   - the IBAN and the payment reference.
2. **Decide**: `pay`, or `not_pay` when something is wrong with it (unknown or blacklisted vendor,
   changed bank account, already paid, wrong arithmetic, missing number, …).

The score is **extraction accuracy × balanced accuracy of the decisions**, so a mistake in either
half costs the whole score.

What we are given:
- `data/train/*.pdf` (400) with `data/train.csv`: the correct fields and decision of each.
- `data/test/*.pdf` (200) to submit.
- `data/elsinore.sqlite`, the company's records. It has **no pay/not_pay labels**:
  - `vendors`: 140 known vendors (UID, name, address, registered IBAN).
  - `blacklist`: 20 entries.
  - `paid_invoices`: 632 invoices already paid.

## 2. The idea in one picture

```
 invoice.pdf
    │
    ├─► 1. OCR: Docling + RapidOCR on the GPU ──────────► text (Markdown)       tools/document.py
    ├─► 2. Payment QR code: pypdfium2 + zxing-cpp ──────► exact IBAN/amount/ref  tools/qr.py
    │
    ▼
 3. Extraction: Apertus 70B (Keera gateway)                                     tools/extract.py
    - a strict JSON schema: the answer is always valid JSON
    - 2 similar train invoices as layout examples (TF-IDF)                      tools/examples.py
    - errors and implausible values sent back to Apertus to fix
    - every answer cached on disk: reruns are free and identical                llm.py
    │
    ▼
 4. Repairs and guards, plain Python                                           pipeline.py
    - mend values miscopied by one character (check digits decide)            checks.py
    - drop values the invoice does not show (copied from an example)
    - read the amounts again when net + VAT ≠ total
    │
    ▼
 5. Checks against the company records → one row of flags                     features.py, db.py
    │
    ▼
 6. Decision: hard rules → not_pay; otherwise TabPFN v2 on the flags           decide.py
    │
    ▼
 7. submission.csv (id, extraction, disposition) + an audit log of everything  pipeline.py
```

Two principles:
- **The model reads, the code checks.** Apertus is good at finding a value in messy OCR text, but
  bad at comparing a 21-character IBAN or adding amounts. Every comparison, check digit and sum is
  Python, and every decision names the check that made it.
- **Never correct what the invoice prints.** A falsified total is the *right* extraction: it is
  what the invoice says, and it is why the invoice must be refused. The code only mends values the
  **model** miscopied, using values printed on the same invoice.

## 3. One invoice, end to end

Train invoice `doc-cc843f58f1d4` is a scanned IT-support invoice from Hofer IT Solutions GmbH.

### Step 1: OCR (`tools/document.py`)
The PDF has no text layer (it is a scan), so Docling runs full-page OCR on the GPU:
- RapidOCR with its Latin model, which covers de/fr/it/en;
- layout and table detection;
- export as Markdown, keeping page headers and footers **and text inside pictures**.

Vendors print their UID in the footer or next to their logo. Docling's default export drops both,
and fixing that alone took the 400-invoice score from 0.886 to 0.913. An excerpt:

```
## Hofer IT Solutions GmbH
Gewerbestrasse 117 8902 Urdorf Switzerland
INVOICE DATE 17.08.2025   PAY BY 16.09.2025   CUSTOMER NUMBER 21632   ORDER DATE 03.08.2025
| 1 | HOF-765 Level 2 support | 5hrs | 130.00 | 8.1% | CHF650.00 |
TOTAL EXCL. VAT 650.00   VAT AMOUNT 52.65   AMOUNT DUE CHF702.65
... UID:CHE-978.598.700MWST
## Receipt   Account/Payable to CH8316952459290649757 ...   Reference RF11787031490356
```

The whole Docling document is cached as JSON (`cache/docling/<id>.json`), so the OCR runs once.

### Step 2: QR code (`tools/qr.py`)
Each page is rendered at about 216 dpi and searched for a payment QR code. Here it is a Swiss
QR-bill:

```json
{"kind": "swiss_qr_bill", "iban": "CH8316952459290649757",
 "creditor_name": "Hofer IT Solutions GmbH", "amount": 702.65, "currency": "CHF",
 "reference_type": "SCOR", "reference": "RF11787031490356"}
```

QR values are exact where OCR is not. On train, the QR code and the printed values **never**
disagree (IBAN 269/269, amount 266/266, reference 215/215), so the code can safely use the QR code
to confirm or mend a value.

### Step 3: Extraction with Apertus (`tools/extract.py`, `tools/examples.py`, `llm.py`)
Apertus 70B gets the following messages:
- **A system prompt.** Its rules each came from an error seen in a run:
  - copy as printed;
  - the vendor is never Elsinore;
  - what a UID looks like in each language;
  - the invoice date, not the order date;
  - the subtotal from its own line, not the VAT table;
  - a label without an amount is null;
  - …
- **A reference block.** The 2 train invoices whose OCR text is most similar (TF-IDF), with their
  correct fields, shown as layout examples with "NEVER copy a value from them".
- **The invoice text**, followed by the decoded QR code.

The answer must follow a strict JSON schema (constrained decoding): the 11 scored fields plus
`extras`, which are read but not scored:
- the VAT lines;
- the VAT total;
- the line-item amounts.

The answer is validated with Pydantic. A validation error, or a certainly-wrong value (a year
outside 2023–2027, Elsinore's own UID, a free-text reference), is sent back to Apertus to correct,
up to twice. Every request is cached under the SHA-256 of the request.

For our invoice, Apertus returned all fields correctly but one: `"number": "2025-0002"`. This
invoice prints **no invoice number**; only a customer number and an order number. `2025-0002` is the
number of the *same vendor's other invoice*, shown as an example.

### Step 4: Repairs and guards (`pipeline.py: repair_copy_errors`, `reread_amounts`)
Python checks each value against what the invoice shows:

| Value | Rule |
|---|---|
| IBAN | Valid check digits, or mended from the **one** valid IBAN printed or in the QR code when it differs by one character. An IBAN whose digits the invoice does not show is dropped. On train, Apertus had filled in the vendor's usual IBAN on 7 invoices printing none, which hid their refusal. |
| Invoice number | Must contain a digit and be printed in the text or the QR message. |
| Name, street, city | Take the QR code's accents when only accents differ (`Sarl` → `Sàrl`). |
| UID | Kept only if its digits are printed and it is not Elsinore's; written `CHE-123.456.789`. |
| Reference | A miscopied QR reference is mended; anything but a QR or RF reference is dropped. |
| Subtotal, total | Dropped when their digits are not printed (computed, not read), unless the total equals the QR amount. |

Here the number guard fires: `2025-0002` is nowhere in the text or the QR code, so the extraction
gets `"number": null`, which is what the invoice prints. The audit log records
`"repairs": ["number '2025-0002' -> None"]`.

**Reading the amounts again.** When net + VAT ≠ total, Apertus reads the amounts once more with a
prompt about amounts only. It is never told which value would make them add up, so a falsified
amount stays falsified. A new value replaces the first only if its digits are printed.

Example: on `doc-7abadb98b0d4` (a good invoice), the first reading gave VAT 426.07; the re-read
gave the printed 579.51, and 7154.48 + 579.51 = 7733.99 adds up. On train, this cleared 4 of 8
good invoices refused for a misread VAT figure, and none of 31 invoices with falsified amounts.

The final extraction of our invoice:
```json
{"number": null, "issued_on": "2025-08-17", "due_on": "2025-09-16", "currency": "CHF",
 "issuer": {"name": "Hofer IT Solutions GmbH",
            "address": {"street": "Gewerbestrasse", "house_number": "117", "zip": "8902",
                        "city": "Urdorf", "country": "CH"},
            "uid": "CHE-978.598.700"},
 "subtotal": 650.0, "total": 702.65,
 "payment": {"iban": "CH8316952459290649757", "reference": "RF11787031490356"}}
```
It is identical to the ground truth: an extraction score of 1.0 for this invoice.

### Step 5: Flags (`features.py`, `db.py`, `checks.py`)
The company database is opened read-only. Each check gives `True` (failed: a reason not to pay),
`False` (passed) or `None` (cannot be decided), plus a sentence of evidence:

| Check | Fails when |
|---|---|
| `vendor_unknown` | the UID is not in `vendors` |
| `uid_invalid`, `iban_invalid` | mod-11 / mod-97 check digits wrong, or missing |
| `blacklisted` | name, UID or IBAN on the blacklist |
| `iban_not_registered` | the vendor has a registered IBAN and this one differs |
| `iban_country_differs` | IBAN country ≠ vendor country |
| `number_missing` | no invoice number |
| `reference_invalid`, `qrr_without_qr_iban`, `qr_iban_without_qrr` | reference check digit; QR-IBAN and QR reference must go together |
| `duplicate_paid`, `same_amount_and_date_paid`, `same_amount_paid` | already in `paid_invoices` |
| `duplicate_in_batch` | same vendor + number twice in the batch |
| `amounts_missing`, `vat_ratio_implausible` | no total/subtotal; total/subtotal − 1 outside 0–20 % |
| `vat_sum_mismatch` | net + printed VAT ≠ total |
| `vat_rate_mismatch`, `line_items_mismatch` | VAT ≠ rate × base; line items ≠ net |
| `due_before_issue` | due date before issue date |

There are also numbers for the classifier:
- `name_similarity` to the registered name;
- the total compared with the vendor's usual amounts;
- the payment history count;
- the payment term in days.

Our invoice passes everything (known vendor, valid UID and IBAN, the IBAN is the registered one,
the amounts add up, not paid before) except **`number_missing`**.

### Step 6: Decision (`decide.py`)
1. **Hard rules.** Checks that refuse no good invoice on the correct train extractions. Any failure
   means `not_pay`, decided by a named rule. `reference_invalid` was demoted to a classifier input:
   it never fires on correct extractions and only refused a good invoice through a misread.
2. **TabPFN v2** for what the rules let through. It is a pretrained transformer that learns *in
   context*: `fit()` stores the labelled rows of train flags, and prediction reads them together
   with the new row. No weights are trained. v2 is used because its weights need no licence login.

The classifier is fitted on flags computed from **Apertus's own readings of train**, with the same
reading errors as test:
- on a train run, each invoice is decided by a model fitted on the other 4 folds (honest scores);
- on test, `--train-audit` (required) points to a train run's audit log.

Our invoice: `{"disposition": "not_pay", "hard_rule_hits": ["number_missing"], "decided_by":
"hard_rule"}`. That is correct. Before the number guard it was paid: the number copied from the
example made it look complete.

### Step 7: Output (`pipeline.py`)
The pipeline writes `submission.csv` (`id, extraction, disposition`). It also writes
`<name>.audit.jsonl`: for every invoice, the QR data, extraction, extras, repairs, flags with
evidence, rule hits, probability, and which part decided.

## 4. How the system was improved, and how to measure it

Each change was kept only if it raised the full-train score, measured with
`python -m invoice_triage.report runs/<run>.csv`. The report:
- scores the run as the leaderboard does;
- lists the misread fields;
- explains every wrong decision.

Results are appended to `experiments/log.jsonl`.

| Change | Extraction | Balanced acc. | Score |
|---|---|---|---|
| First 400-invoice run | 0.970 | 0.914 | 0.886 |
| Text inside pictures exported (letterhead UIDs) | 0.977 | 0.934 | 0.913 |
| Values the invoice does not show dropped; classifier fitted on real extractions | 0.980 | 0.951 | 0.931 |
| Amounts read again when they do not add up | 0.980 | 0.962 | 0.943 |
| `reference_invalid` only a classifier input | 0.980 | 0.965 | **0.946** |
| **Leaderboard (test)** | | | **0.95035** |

`python -m invoice_triage.evaluate` cross-validates the decision alone:
- on the correct train extractions: 0.970;
- with `--audit`, on a run's flags, comparing rule sets and classifiers.

Things measured and deliberately **not** done:

| Not done | Why |
|---|---|
| Hand-picked new features | The remaining missed refusals were reading errors that hide fraud, not missing checks. |
| Tuning the threshold | Only about 5 refused invoices pass the hard rules: it would fit noise. |
| QR-vs-text mismatch flags | They never fire on train. |
| VAT rate by year | Every invoice is 2024–2026. |
| Replacing a misread VAT figure with rate × base | It clears good invoices but also 6 frauds whose printed VAT figure is the falsified value. |
| A free-form tool-calling agent | A fixed, cached, deterministic pipeline is faster, reproducible and auditable. Apertus is used where language understanding helps: reading. |

Errors left on train:
- **8 good invoices refused:**
  - 3 have a net or VAT amount still misread;
  - 3 have an IBAN OCR could not read;
  - 2 have a UID OCR could not read.
- **5 refused invoices paid:**
  - 2 got another printed number as the invoice number;
  - 2 have the VAT base read as the net;
  - 1 has a total read where none is printed.

## 5. Running it

```shell
make install                    # uv environment; torch with CUDA on Windows/Linux
cp .env.example .env            # set LLM_API_KEY (Keera gateway); caches can go to another disk

uv run python -m invoice_triage.evaluate                     # decision alone, 5-fold CV
uv run python -m invoice_triage.pipeline --split train --out runs/train.csv
uv run python -m invoice_triage.report runs/train.csv        # score + error breakdown
uv run python -m invoice_triage.pipeline --split test \
    --train-audit runs/train.audit.jsonl --out submission.csv
uv run pytest tests/test_checks.py tests/test_repairs.py tests/test_train_audit.py
```

- Speed, on a 6 GB laptop GPU: OCR takes 4–10 s per scanned invoice, once; extraction about
  4–12 invoices a minute with 4 parallel gateway calls.
- Reruns: every stage is cached in `cache/`, so a rerun only redoes what changed and gives the same
  `submission.csv`.
- On Kaggle: `make kaggle-bundle` zips the committed code. Upload it as a private dataset and run
  `notebooks/kaggle_pipeline.ipynb`, with the GPU and internet on and the secret `LLM_API_KEY`.

## 6. Files

| File | Role |
|---|---|
| `src/invoice_triage/config.py` | paths and settings from the environment / `.env` |
| `src/invoice_triage/tools/document.py` | PDF → Markdown with Docling OCR, cached |
| `src/invoice_triage/tools/qr.py` | Swiss QR-bill and EPC QR codes |
| `src/invoice_triage/tools/extract.py` | Apertus extraction, schema, repair loop, amounts re-read |
| `src/invoice_triage/tools/examples.py` | nearest train invoices as layout examples |
| `src/invoice_triage/llm.py` | gateway client with a disk cache |
| `src/invoice_triage/checks.py` | IBAN, UID, QR and RF check digits; candidate finders |
| `src/invoice_triage/db.py` | read-only company database |
| `src/invoice_triage/features.py` | one invoice → flags with evidence |
| `src/invoice_triage/decide.py` | hard rules + TabPFN v2 |
| `src/invoice_triage/pipeline.py` | the whole flow, repairs, submission and audit log |
| `src/invoice_triage/evaluate.py` | cross-validation of the decision |
| `src/invoice_triage/report.py` | score and error breakdown of a train run |
| `tests/` | check digits, repairs, audit loading |
| `notebooks/kaggle_pipeline.ipynb` | the same run on Kaggle |
| `submission.csv` | the submission that scored 0.95035 |

Models: Apertus 70B (`apertus-v1-5-70b`, Swiss AI, via the Keera gateway); Docling's layout and
table models; RapidOCR (PP-OCR Latin); TabPFN v2 (Prior Labs, licence with attribution).
