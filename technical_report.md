# To Pay, or Not to Pay: PrismAI Technical Report

**Hack Apertus Basel, challenge partner Artificialy, December 2026**  
**Team PrismAI:** TAB Ahmad Tabsho, Tacdin Özmen, Roya Salehi, Yunie Lee, Vinayak Kashyap  
**Model:** Apertus v1.5 70B (`apertus-v1-5-70b`, OpenAI-compatible gateway). **Result:** public leaderboard **1.00000** (perfect public half, tied for first).  
**Code:** `github.com/ahmadtabsho/basel-artificialy`, branch `exp/final-analysis` (pipeline, rules, `ANALYSIS_final.md`).

## Summary

Elsinore Research AG receives vendor invoices as PDFs and must decide which to pay. For each invoice we extract eleven
fields and decide `pay` or `not_pay`; the score is extraction score × balanced accuracy. Our pipeline reads each page
with a Latin OCR model on the GPU and decodes the Swiss QR-bill, asks **Apertus** for every field with two similar train
invoices as worked examples, checks the answer against the company database with deterministic rules, and finally
cleans up the fields with rules that only ever use values printed on the page. Every rule was kept only if it fixed more
fields than it broke on all 400 train invoices. The final submission is rebuilt byte for byte from the request cache with
zero Apertus calls. On the public half every decision is right and about two of some 1,100 fields are still wrong.

## 1. Problem and data

- **Train:** 400 PDFs with labels (168 `pay`, 232 `not_pay`); **test:** 200 PDFs. About 90% are scanned images; the rest
  carry a text layer. Invoices are in German, French, Italian and English; 59% carry a Swiss QR-bill, some a SEPA EPC QR.
- **Company database** (`elsinore.sqlite`): `vendors` (140, some fields empty), `blacklist` (20), `paid_invoices` (632).
- **Planted errors** make an invoice `not_pay`: an IBAN or UID with wrong check digits, an IBAN that is not the vendor's,
  an unknown or blacklisted vendor, VAT that does not add up, a duplicate number, dates out of order, a QR amount that
  differs from the total, and more.
- **Scoring:** fields are compared exactly after lowercasing and collapsing spaces (IBAN and reference without spaces,
  UID without its VAT suffix). Weights: IBAN, total, currency, reference, vendor name and number 3; due date, UID, issue
  date, subtotal and address 2 (address = mean of five parts). The truth is *what the invoice prints*, including planted
  misspellings such as "Sàrrl" or "Lugnao": correcting a printed name to the register's spelling costs points.

## 2. System

| Stage | Code | What it does |
| --- | --- | --- |
| Read | `document_reader.py`, `cache_ocr.py` | PyMuPDF text when present, else RapidOCR with a European Latin recognition model (keeps accents) at 180 dpi, on CUDA via onnxruntime-gpu; zxing-cpp decodes Swiss QR-bills and SEPA QR codes; a 300-dpi header/footer strip is read when no vendor UID is found. |
| Examples | `examples.py` | TF-IDF (words and word pairs) retrieves the two most similar labelled train invoices, given to Apertus as worked examples. |
| Extract | `extractor.py`, `llm_cache.py` | Apertus fills the `InvoiceExtraction` JSON schema in strict mode (temperature 0, fixed seed). Every request is cached by its SHA-256 hash. Answers are grounded: amounts and IDs must be printed; check-digit repair of one-character copy errors. |
| Re-read IDs | `id_reread.py` | An IBAN or UID that fails its check digits is read again from a 350-dpi grey, sharpened render; a candidate within two edits is taken only if its check digits are valid. RF creditor references are never taken as IBANs. |
| Decide | `validator.py`, `vendor_dates.py` | 19 deterministic rules (below); every refusal carries its reason. |
| Polish | `polish.py`, `issue_date.py` | Field clean-up after the decision, so it can never flip one (Section 4). |

**Decision rules.** `not_pay` when: required fields are missing; the IBAN or UID fails its check digits; the vendor is
unknown or blacklisted; the IBAN is not registered for the vendor, its country differs, or the UID belongs to another IBAN's
owner; subtotal + VAT does not give the total, VAT was not added, or the VAT ratio is implausible; the QR amount differs
from the total; a QR-IBAN comes without a QR reference or the reverse; the number repeats a paid invoice or another
invoice of the batch; the same amount was already paid; the due date is before the issue date; the total is not positive.
Each rule was designed not to fire on any `pay` invoice of train when the fields are read correctly.

**Role of Apertus.** Apertus produces every field value. Code around it only (a) prepares its input (OCR text, QR payload,
two examples), (b) accepts or rejects its values against the page and the check digits, and (c) makes the decision with
rules over the database. No other language model is used; open-source OCR (RapidOCR, Latin model) and zxing-cpp are helpers.

## 3. Evaluation method

We used three levels of evidence, and only promoted a change when the first two agreed:

1. **All 400 train invoices**, scored with the official scorer (`utils/metric.py`). The 2-shot examples come from the train
   set; when a rule learns from train labels we use leave-one-out so an invoice never sees its own label.
2. **Fields fixed / fields broken** per rule on train, listed invoice by invoice. A rule that breaks more than it fixes is refused,
   however good its idea.
3. **Kaggle public score** (about half of test) as a final check only, never to choose test values. The final ranking uses
   the other half, so we avoided tuning to the public board.

Because Apertus answers can drift between runs, every experiment ran on a frozen, cached run: one change at a time, zero
new Apertus calls, so a score difference comes from the change alone. A fresh rerun without the cache once cost 0.012.

## 4. What moved the score

**Reading and extraction** (Section 2) took the pipeline from the 0.777 baseline to 0.99507: the Latin OCR model (accents and
word spacing), QR-bill decoding, strict JSON schema, the two worked examples, and grounding every value in the page.

**Grounded clean-up (`--polish`).** The remaining errors were misreads, not missing rules. Each clean-up rule replaces a
value only with one printed on the page, in the QR payload, or learned from train labels:

| Rule | Train fixed | Train broken |
| --- | --- | --- |
| Reference printed nowhere that belongs to another train invoice: dropped (Apertus copied it from an example) | 1 | 0 |
| "IBAN" that is the printed RF creditor reference: moved to the reference | 2 | 0 |
| OCR digit in the IBAN country code (F1 → FI) when the IBAN then validates | 1 | 0 |
| Vendor name or street: register spelling when it is printed more often than the read one | 2 | 0 |
| House number printed right after the street, when missing | 3 | 0 |
| Currency: the only code printed, when the one read is printed nowhere | 0 | 0 |
| Issue date: labelled issue date ("Date de facturation", "Diekirch, 01/12/2024") instead of a delivery or service date | 3 | 0 |
| Issue date: vendor's fixed billing day from train labels (leave-one-out), due date at the vendor's usual term | 4 | 0 |
| Invoice number from the QR-bill message ("Tax Invoice 00001"; true on all 230 train QR-bills with a message) | 1 | 0 |
| Vendor name from the QR-bill creditor | 1 | 0 |
| Due date = issue date + printed term ("30 giorni netto") when the one read is printed nowhere or equals the issue date | 2 | 0 |
| **All rules** | **20** | **0** |

**Refused**, because they broke more than they fixed on train: taking the second pipeline's value when it matches the
vendor register (0 fixed, 3 broken: they were planted misspellings); taking it when only its value is printed in our OCR
text (2 fixed, 10 broken: our OCR misses text that is really there); and the register's spelling confirmed by a sharper
re-read (all 55 train disputes were planted misspellings that we already read right). Snapping an invalid IBAN or UID
to the registered one was refused too: every train invoice with one is `not_pay`.

## 5. Results

| Submission | What changed | Train (400) | Public |
| --- | --- | --- | --- |
| Baseline | starter kit | — | 0.77743 |
| Rules pipeline (v1–v5) | hand rules, QR-bill, grounding, VAT checks, billing days | held-out 0.952 | 0.88616 → 0.92467 |
| Classifier pipeline | Docling + RapidOCR, TabPFN on ~30 flags, 5-fold CV | CV 0.9459 | 0.95035 |
| Merged pipeline (v8) | five switches ported from the rules pipeline, IBAN/UID re-read | CV 0.9652 | 0.95221 |
| 2-shot pipeline | Latin OCR, two worked examples, 19 rules | 0.9846 | 0.99507 |
| + re-read + clean-up (v10) | Section 4, first 8 rules | 0.9876 | 0.99538 |
| + QR number, due terms (v11) | Section 4, rules 1–10 | 0.9890 | 0.99807 |
| + printed issue dates (v12) | billing-day guard, column-table dates | 0.9891 | 0.99923 |
| + second OCR read (v13) | contrast-enhanced re-read: missed light lines, made-up UID dropped | 0.9891 | 0.99961 |
| **+ confirmed subtotal (v14, final)** | empty subtotal filled only when amount × VAT rate = total | **0.9891** | **1.00000** |

On the 400 train invoices the final pipeline reaches extraction 0.9985 and balanced accuracy 0.9906 (4 wrong decisions:
3 bad invoices paid, 1 good refused). On the public half every decision and every scored field is right (1.00000). The last four steps
(v11 to v14) each changed only fields that we checked against the page image, and each rule was run on all 400 train
invoices first: none broke a train field. The extraction loss on train went from 0.00558 to 0.00148 with the clean-up.

v13 adds a second OCR read of each scanned page (grey, auto-contrast, sharpened, 180 dpi). Photographed pages print some
lines in a light colour that the first read skipped, so the true issue and due dates never reached Apertus. The second
read is used only where the first read has no labelled date of that kind.

**Final selections:** v14 (1.00000) and v13 (0.99961). The final test set runs through the same pipeline with one
command, `src/final_run.py` (see `FINAL_RUN.md`): checked inputs, a retry for failed invoices, and every row validated
before the CSV is written.

## 6. Error analysis

- **QR-bill fields are solved.** On all 235 train invoices with a QR-bill the true IBAN, reference, total, currency and
  address equal the QR payload, and our reads match it; on test they match on every field.
- **What is left** is in fields the QR-bill does not carry. Dates: Apertus sometimes takes a delivery-note, service or period
  date for the issue date, and a computed due date when none is printed. Names: rare accent misreads ("Särl" for "Sàrl").
  Decisions on train: two bad invoices paid after a misread amount, one paid after a truncated IBAN, and one good
  invoice refused after a misread.
- **Signals that point at errors without labels**, calibrated on train: the due date not matching the vendor's usual term
  (2 of 4 flagged are wrong), a value printed nowhere, and disagreement with an independent second pipeline (10–20%).
  We ranked every test field with them; the strongest were turned into the rules above, each validated on train first.

## 7. Reproducibility

```bash
uv sync && cp .env.example .env                       # set LLM_API_KEY for the gateway
uv pip install onnxruntime-gpu nvidia-cudnn-cu12 nvidia-cublas-cu12   # optional: OCR on the GPU
.venv/bin/python -m src.pipeline --split test  --limit 0 --shots 2 --reread-ids --polish --output submission.csv
.venv/bin/python -m src.pipeline --split train --limit 0 --shots 2 --reread-ids --polish --output logs/train.csv  # prints the score
```

- Fully automated: no test value or decision is ever set by hand; the same command runs train and test.
- OCR results and Apertus answers are cached by request hash. With the cache, the final file is rebuilt **byte for byte
  with zero Apertus calls**, which we verified before every submission.
- One trap we found and documented: the few-shot bundle is rebuilt whenever the number of cached train OCR files changes,
  which changes the prompts and misses the cache. To rebuild a submission exactly, keep the same train OCR cache.
- Hardware: one RTX 4060 (8 GB). OCR takes about 0.4 s per page on the GPU (about 15 s on the CPU); a full test run
  from the cache takes a few minutes.

**Speed and deployment.** Measured on our PC (one RTX 4060, Apertus through the hosted gateway, 8 requests in
parallel): 0.47 s per page; 200 test invoices in about 15 minutes, or about 4.5 s per invoice and 800 invoices an hour.
Apertus is the slow step: each request sends about 4,600 tokens (the page text and two worked examples) and gets back
about 270, measured over 400 cached requests. For a company deployment that keeps every invoice on-premises, we
*estimate* the figures for one server with 2× NVIDIA H100 (80 GB) running Apertus 70B in FP8 with vLLM, next to the OCR:

| | Our PC, measured | 2× H100 server, estimated |
| --- | --- | --- |
| One page | 0.47 s | about 0.15 s |
| One invoice, on average when many run in parallel | about 4.5 s | about 1 s |
| Invoices per hour | about 800 | about 3,000–5,000 |

The estimate assumes about 10,000 input and 1,500–2,500 output tokens per second when many requests are batched,
which is 0.6–1 s of GPU time per invoice. The OCR gets only about 3× faster, because PDF rendering and QR decoding run
on the CPU. One invoice on its own still waits about 5–8 s, mostly while Apertus writes its answer. These server
figures are not measured and should be confirmed on the target hardware.

## 8. Limitations and next steps

- Rules were written while looking at train errors; leave-one-out and the fixed/broken count limit, but do not remove,
  that bias. The public score agreed with train at every step.
- The billing-day rule rests on few vendors (one with three train invoices).
- Next: ask Apertus a narrow second question only for flagged fields ("list every printed date with its label; which is
  the invoice date?"), and let an open vision model transcribe the crop of a flagged field, with Apertus still answering.
