# Final error analysis, 2026-12-04

Starting point: v10 (`--reread-ids --polish`), public 0.99538, 2nd; leader 0.99707. On the public
half every decision is already right, so the whole gap is field extraction: about 4-5 weight
points over the ~100 public invoices.

## 1. Reproduction check

`.venv/bin/python -m src.pipeline --split test --limit 0 --shots 2 --reread-ids --polish` with the
teammate's 40 cached train OCR files: **0 Apertus calls, output byte-identical to v10**
(`logs/test_final3.csv` and `submissions/v10_polish_dates.csv`).

## 2. Where the remaining test errors can be

**QR-bill fields are already right.** On train, for all 235 invoices with a QR-bill, the true IBAN,
reference, total, currency and address equal the QR payload, and our reads already match it (one
name excepted). On test, our values match the QR payload on every field. Remaining test errors are
therefore in fields the QR-bill does not carry (number, dates, UID, subtotal) or on the ~40% of
invoices without one.

**Signals, calibrated on train** (`wrong / flagged` for the v10-equivalent train run):

| Signal | Field | Precision on train |
| --- | --- | --- |
| due date is not the vendor's usual term (train labels, leave-one-out) | due_on | 2/4 |
| other pipeline disagrees | issued_on / subtotal / name | 3/29, 2/15, 2/14 |
| value not printed in any OCR text (main, footer, 350 dpi) | name / due_on / issued_on | 1/1, 1/5, 1/9 |
| issue day is not the vendor's fixed billing day | issued_on | 1/7 |
| field empty | subtotal | 1/1 |
| amount or currency not printed | total / currency | 0/21, 0/50 (useless) |

**Most suspicious test fields in v10** (expected weight points = precision x field weight; three
reads: v10, a second Apertus run with another few-shot bundle, the merged team pipeline):

| Invoice | Field | v10 | Second run | Merged | Evidence | Outcome |
| --- | --- | --- | --- | --- | --- | --- |
| 4fe9 | due_on | 2026-01-30 | 2026-01-10 | 2026-01-10 | "30 giorni netto", issued 2025-12-11; v10 value printed nowhere; vendor's train invoices all +30 days | fixed in v11 |
| 3eba | number | 10000 | 00001 | 00001 | QR message "Tax Invoice 00001"; header prints "INVOICE NUMBER 10000" | fixed in v11 |
| 9939 | due_on | 2026-03-06 (= issue) | 2026-03-06 | 2026-02-28 | "30 giorni netti"; due = issue date is inconsistent | fixed in v11 (2026-04-05) |
| 9575 | due_on | 2025-01-28 | 2025-01-28 | 2025-01-08 | page prints "Payment due 08.01.2025" and "20 days net" | fixed in v11 |
| 54c6 | due_on | 2025-08-05 | 2025-07-30 | 2025-08-19 | "30 giorni netto"; no date in the main OCR text; issue date disputed | changed in v11 (2025-08-04), least certain |
| 58a2, 45ed, 4129 | issued_on, due_on | the 29th (v10 rule) | delivery date | delivery date | vendor (Telecom Bianchi) bills on the 29th in all its train invoices, also when a delivery date is printed (train 2b03, 5296, 7e75) | kept as in v10 |
| 9252 | issuer.uid | CHE-319.166.233 | none | none | not found in any OCR text; but on train a UID missing from the OCR text was still right (9bbe) | kept |
| ca62 | issued_on | 2025-11-21 | 2025-11-20 | 2025-12-01 | only the due date is printed ("Fälligkeit: 21. Dezember 2025"); no grounded rule | kept |
| 89fc | issued_on | 2024-05-01 | 2024-06-18 | 2024-06-30 | table columns jumbled by OCR (period 01.05.24 - 31.05.24 under "date de facturation") | kept, open |
| 91f9 | payment.reference | none | RF3521... | RF8975... | neither reference is printed; both copied from examples | kept (none) |
| a3a9, 6d84 | due_on | 2024-11-27, 2025-01-30 | same | same | flagged only by the vendor-term signal; the page prints "10 giorni" / "DUE BY 30 Jan 2025", consistent | kept |

The full ranked list (181 flagged fields, 42.6 expected weight points in all, mostly low
probability) is produced by the analysis scripts; the ones above carry most of the expected gain.

## 3. Rules tried in this pass

All counts on the 400 train invoices, after the v10 rules. "Test" = changes on the 200 test invoices.

| Rule | Train fixed | Train broken | Test changes | Kept |
| --- | --- | --- | --- | --- |
| Invoice number from the QR-bill message ("Invoice 00001") | 1 (ee3b) | 0 | 1 (3eba) | yes |
| Vendor name from the QR-bill creditor | 1 (9bbe) | 0 | 0 | yes |
| Due date = issue + printed term, when the due date read is printed nowhere | 1 (7e75) | 0 | 3 (4fe9, 9575, 54c6) | yes |
| ... also when the due date read equals the issue date | 1 (78c1) | 0 | 1 (9939) | yes |
| Fields from the QR payload (IBAN, reference, total, currency, address) | 0 | 0 | 0 | not needed: already equal |

Earlier and still refused: other pipeline's value when it matches the register (0/3), register
spelling via a 350-dpi re-read (all 55 disputes are planted misspellings), other pipeline's value
when only it is printed (2/10).

Not tried, for lack of time and because the expected gain left is small (ca62, 89fc: about 1
expected point): a second, narrow Apertus question for flagged dates ("list every printed date with
its label; which is the invoice date?"), and a vision model on the crop of a flagged field.

**Train extraction loss:** 0.00558 (pipeline) -> 0.00254 (v10) -> **0.00158 (v11)**.
Train score about 0.9890 (0.99842 x 0.9906).

## 4. Recommendation

- Candidate: `submissions/v11_qr_number_due_terms.csv`, diff in `v11_qr_number_due_terms.diff.md`:
  same 200 decisions as v10 and the 0.99507 run; 5 fields change (3eba number, 4fe9, 9575, 9939 and
  54c6 due dates), 11 weight points in all. If all of them sit on the public half and are right:
  about +0.0042; half of them: about +0.002.
- Final Kaggle selections: **v11 + v10** if v11 scores at least 0.99538; otherwise **v10 + the
  0.99507 run**.

## 5. Risks

- 54c6 is the weakest change (its issue date is disputed). Expected effect is small either way.
- Payment terms are counted as calendar days (+30), as in every train label we checked; an
  "end of month" convention would make some due dates off by days.
- The billing-day rule from train labels relies on one vendor (Telecom Bianchi, 3 train invoices,
  all on the 29th, also when a delivery date is printed).
- Reproducing v10/v11 depends on the 40-file train OCR cache (see README).
