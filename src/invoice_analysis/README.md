# Invoice data analysis and rule-based classification baseline

Contributor: `roya-salehi-data`.

`data_analysis.py` is an unchanged copy of the current exploratory analysis.
It examines vendor records and invoice fields, then evaluates successive
rule-based classifiers for `pay` and `not_pay`.

## Current results (Baseline V3)

| Metric | Result |
| --- | ---: |
| Balanced Accuracy | 92.89% |
| Overall Accuracy | 91.75% |
| Pay Recall | 100% |
| Not Pay Recall | 85.78% |
| Correct classifications | 367/400 |
| Remaining errors | 33 |

Evaluation is based on ground-truth training extractions from the 400 labeled
training invoices. These are training-set classification results, not held-out
performance, PDF extraction quality, or the combined competition score.
Balanced accuracy is the mean of the two class recalls. Overall accuracy is
367 / 400. All remaining errors are `not_pay` invoices classified as `pay`.

## Rules in the final classifier

An invoice is classified as `not_pay` if any of these conditions holds:

- Missing invoice number, total, issuer UID, or payment IBAN.
- Issuer UID does not match a known vendor.
- Issuer UID, payment IBAN, or issuer name matches the blacklist.
- The vendor key and invoice number match an already-paid invoice.
- Invoice and vendor IBAN differ when both values are present.

Otherwise, the invoice is classified as `pay`.

The script also investigates vendor name/address mismatches, invalid dates,
nonpositive amounts, totals below subtotals, and unsupported currencies.
These exploratory checks are not added to the final classifier.

## Run locally

Use the repository's Python environment (Python 3.12+ and pandas, as declared
in the root `pyproject.toml`). SQLite and JSON support are in the standard library.

Obtain the competition inputs separately and keep them in the root `data/`
directory, which the team's existing `.gitignore` excludes:

```text
data/
  train.csv
  elsinore.sqlite
```

The SQLite database must contain the `vendors`, `blacklist`, and `paid_invoices`
tables. The script expects the input files in the current working directory.
After setting up the repository environment, run from the repository root:

```powershell
cd data
uv run --project .. python ../src/invoice_analysis/data_analysis.py
```

The script prints exploratory tables (including vendor and blacklist records)
and classification metrics to the console. Keep console output private; do not
commit captured output containing competition records. Overall accuracy and
the correct-classification count above are documented summaries; the script
prints class recalls, balanced accuracy, and confusion matrices directly.

## Data and credentials

Only source code, documentation, and ignore rules are included here. No
competition datasets, SQLite databases, PDF invoices, CSV data, API keys,
or `.env` files are included. This baseline does not require an API key.

The local `.gitignore` also excludes data directories, common dataset formats,
databases, PDFs, environment files, and common credential filenames within this
analysis directory. Keep all competition inputs under the root `data/` directory
and keep credentials outside version control.
