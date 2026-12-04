# Experiment log

Scores on train (400 invoices: 232 not_pay, 168 pay). "Oracle" = rules run on the ground-truth
extractions, i.e. the decision ceiling if reading were perfect. Machine-readable runs: `log.csv`.

## Data findings (2026-12-04)
| Finding | Evidence |
|---|---|
| ~90% of PDFs have no text layer (photos/scans) | train 358/400, test 182/200 image-only |
| 59% carry a Swiss QR-bill; it is exact for IBAN, reference, issuer name/address, currency | 235/235 matches on train; total 232/235 |
| Vendor master data is partial (NULL name/iban for many vendors) | `vendors` table |

## Decision rules (oracle)
| # | Change | not_pay recall | pay kept | Balanced acc. |
|---|---|---|---|---|
| D0 | blacklist, unknown vendor, IBAN/name mismatch, duplicate number (NULLs treated as mismatch) | 0.849 | 0.256 | 0.553 |
| D1 | only compare fields the DB actually has | 0.595 | 0.821 | 0.708 |
| D2 | + IBAN/UID checksums, missing UID/IBAN, UID≠IBAN owner, same-amount duplicate; drop name rule (30 false refusals) | 0.797 | 1.000 | 0.899 |
| D3 | + missing number/total, total/subtotal outside [1, 1.0811] | 0.944 | 1.000 | **0.972** |
| D4 | VAT-ratio upper bound 1.0811 → 1.10 (all planted errors ≥ 1.107; tolerates a misread subtotal) | 0.944 | 1.000 | 0.972 |

Rejected: name mismatch (30 pay refused), zero VAT for CH vendors (3 pay refused), EUR billed by CH vendor (14 pay).
Open: 13 not_pay with no field-level signal; likely line items not summing to the subtotal (needs OCR text).

Line-item rules (Apertus lists the lines, code measures; 149 train invoices, 2026-12-04):
| Candidate rule | pay refused | not_pay caught | verdict |
|---|---|---|---|
| one article's quantity ≥ 10× its other lines | 12 | 17 | rejected: pay invoices swing up to 42× |
| line amounts ≠ subtotal (> 1 %) | 12 | 16 | rejected |
| a line's amount ≠ qty × price | 3 | 2 | rejected |
Only 1 of the 13 unexplained refusals (Gruyère 112.5 kg, 94×) stands out from every pay invoice.

Other rejected ideas: preferring a UID known to the DB when several CHE numbers are printed
(first CHE number is already right on 398/400).

### D5: the printed VAT block adds up (`src/apay/vat.py`, branch `feat/vat-check`)
Unlike the line-item rules above, it reads only the VAT summary. The 13 are all VAT blocks that contradict themselves: VAT printed but not added to the total
(00076), a VAT amount that is not rate x base (00067: 8.1 % of 1'950.50 printed as 50.71),
a subtotal that is not the sum of the bases (0025/2024). Apertus reads the VAT block in a
separate cached call (`vat` stage); a deterministic check refuses when no reading of the printed
numbers adds up to the printed total (QR amount, else the main extraction's total).
Run end to end: RapidOCR (new local backend) -> Apertus-v1.5-70B. Script: `scripts/eval_vat.py`.

| # | Sample | Change | Caught (of 13) | False refusals |
|---|---|---|---|---|
| D5a | tuning: 13 targets + 47 pay (22 with odd VAT ratios) | rate x base and subtotal + VAT = total, on the VAT read alone | 11 | 4 / 47 |
| D5b | tuning | total from QR / main extraction; pass if ANY reading adds up (columns swapped in flat OCR text) | 11 | 0 / 47 |
| D5c | tuning | drop main-extraction subtotal (model back-computed total - VAT) and sum of bases (hides a wrong subtotal) | **13** | **0 / 47** |
| D5c | **held out**: 60 other pay | none (not tuned on) | n/a | **1 / 60** |

The one false refusal (doc-cbc2b69c6550, no QR, 3-page photo) is a misread total in the main
extraction (9'929.00 for 10'733.25), not the rule. Requiring the VAT read's total to fail too
fixes nothing (it read 9'929.00 as well) and loses a true refusal, so it was rejected.
Expected effect on train: not_pay recall +13/232, pay recall -~1.7 % -> balanced accuracy ~+2 pts.

Integrated on top of F3 (35a3cbc = Kaggle public 0.908), scored through the pipeline's own
decision step (`scripts/eval_vat.py score`, clean-up re-applied):

| # | Change | Tuning: caught / false refusals | Held-out pay: false refusals |
|---|---|---|---|
| D5d | + grounding of the VAT read (`vat.ground`): an amount printed nowhere is dropped, as for the total | 11/13 · 0/47 | 1/60 |
| D5e | + fix `numbers_in` (below) | **13/13 · 0/47** | **1/60** |

`numbers_in` fixes (affect F3's total grounding too):
- a number was read across a column gap: "173.160,00␣␣␣␣␣14.025,96" became one garbage number,
  so a printed amount looked "not printed" and was dropped (doc-a03ee8d1c37b, text layer);
- OCR returns the Swiss thousands apostrophe as a prime (5′267.65, U+2032) or a thin space.
On the 120 local invoices the total grounding now keeps 118/119 right totals (was 117) and still
drops the invented one. Strictly additive: it only ever finds more printed numbers.

On those 120 (13 D5 targets + 107 pay, so not representative of the label mix), end to end with
RapidOCR on a laptop CPU: extraction 0.979, balanced accuracy 0.524 without D5 → 0.986 with it.
`lines` is no longer a default stage: no line-item rule was kept, so the default run skips its call.


## Extraction
| # | Setup | n | Extraction | Classification | Product |
|---|---|---|---|---|---|
| E0 | text layer only + QR + Apertus-70B (gateway) | 10 | 0.505 | 0.700 | 0.354 |

Dev sample: 44 train invoices, stratified by capture × QR × label, seed 0 (`dev_ids.txt`).

| # | Setup (all: QR merge + Apertus-v1.5-70B, temp 0) | n | Extraction | Classification | Product |
|---|---|---|---|---|---|
| E1 | OCR = PDF text layer only (baseline) | 44 | 0.572 | 0.605 | 0.346 |
| E2 | OCR = Docling (RapidOCR), body only | 44 | 0.884 | 0.553 | 0.488 |
| E3 | + keep page headers/footers; prompt: no example UID (model copied it), never Elsinore's | 44 | 0.950 | 0.895 | 0.850 |
| E4 | + deterministic normalisation: CHE-UID from text, street/house split, ref format, IBAN spaces, HTML entities | 44 | 0.977 | 0.881 | 0.861 |
| E5 | + 300-dpi header/footer OCR when no UID found; label-only number → null; D4 | 44 | 0.984 | 0.980 | **0.964** |

| E6 | + due date = issued + payment terms ("Net 30 days", "10 Tagen") when the model finds none; checked 243/245 on train | | | | |

Lessons: E2→E3 the UID sits in the footer, which Docling drops by default. E3: an example value in the
prompt was copied verbatim by the model on 4/44 invoices. E4/E5 were tuned on the dev sample, so the
held-out 356 are the honest estimate (below).

## Full train, honest numbers (Docling GPU + Apertus-70B)
| # | Change | All 400 | Held-out 356 |
|---|---|---|---|
| F1 | v1 pipeline (= Kaggle S1) | 0.881 | 0.870 |
| F2 | + due date from payment terms (clean-up only, no new LLM calls) | 0.883 | 0.873 |
| F3 | + **total grounding**: a total not printed anywhere is dropped (the model computed it); never refilled from the QR | **0.907** | **0.897** |
| F4 | prompt v2 (stricter number/total/subtotal rules), 70B | 0.902 | 0.892 → rejected |
| F5 | prompt v2 with Apertus-v1.5-**8B** | 0.653 | 0.658 → rejected |

Wrong decisions after F3 (train): 30 of 400. 12 are invisible to field rules even with perfect reading;
the rest are misreads (subtotal 9, invented invoice numbers 5, OCR-garbled totals 2, UID/IBAN 2).
Rejected: invoice number must follow an "Invoice no." label (fixes 4, breaks 14).

## Kaggle submissions
| # | Date | Version | Public score | Notes |
|---|---|---|---|---|
| S1 | 2026-12-04 14:49 | v1: Docling (GPU) + QR + Apertus-70B + normalisation + rules D4 | **0.88616** | 102 pay / 98 not_pay; held-out estimate 0.870 |
| S2 | 2026-12-04 | v2 = F3: total grounding + due-date terms | (pending) | 97 pay / 103 not_pay; 5 decisions changed (all "missing total"); held-out estimate 0.897 |
