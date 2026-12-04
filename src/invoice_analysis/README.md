# Independent invoice analysis benchmark and validation tool

Contributor: `roya-salehi-data`.

This implementation is an **independent analytical benchmark and validation
tool that complements the team's existing v4 pipeline**. It provides a separate
way to check business-rule decisions against labeled extractions, inspect
rejection reasons, and investigate remaining classification errors. The team's
v4 pipeline remains the existing pipeline; this contribution is confined to
`src/invoice_analysis/` and does not change its processing or integration.

The `Baseline V4` label printed by `data_analysis.py` refers to the fourth
iteration of this independent analysis. It does not identify the team's v4
pipeline, and the results below are not a measured comparison with that pipeline.

The three Python files are unchanged copies of the current local implementation:

- `data_analysis.py`: exploratory analysis and successive rule-based baselines.
- `decision_engine.py`: reusable `DecisionEngine` with rejection reasons.
- `test_decision_engine.py`: normalization/IBAN examples and training evaluation.

## Current results

| Metric | Result |
| --- | ---: |
| Balanced Accuracy | 97.20% |
| Overall Accuracy | 96.75% |
| Pay Recall | 100% |
| Not Pay Recall | 94.40% |
| Correct classifications | 387/400 |
| False rejections | 0 |
| Remaining errors | 13 |

**These results use ground-truth training extractions from the 400 labeled
training invoices, not OCR-generated extractions or the unseen test dataset.**
In particular, the **97.20% balanced accuracy was achieved using ground-truth
training extractions**, not unseen test data.
They measure training-set classification performance, not extraction quality,
held-out generalization, or the combined competition score. Balanced accuracy
is the mean of the two class recalls; overall accuracy is 387 / 400. The 13
remaining errors are `not_pay` invoices classified as `pay`.

## The 10 implemented business rules

Any triggered rule produces `not_pay`; otherwise the engine returns `pay`.
Multiple reasons can be returned for one invoice.

| # | Reason | Rejection condition |
| --- | --- | --- |
| 1 | `missing_number` | Invoice number is missing or blank after normalization. |
| 2 | `missing_total` | Total is missing or cannot be converted to a number. |
| 3 | `missing_uid` | Issuer UID is missing or blank after normalization. |
| 4 | `missing_iban` | Payment IBAN is missing or blank after normalization. |
| 5 | `unknown_vendor` | Normalized UID has no match in the vendor lookup. |
| 6 | `blacklisted_vendor` | Normalized UID, IBAN, or issuer name matches the blacklist. |
| 7 | `already_paid` | Vendor key and normalized invoice number match payment history. |
| 8 | `iban_mismatch` | Both invoice and registered vendor IBAN exist and differ after normalization. |
| 9 | `invalid_iban` | A present IBAN fails the implemented format/checksum validation. |
| 10 | `amount_anomaly` | Total and subtotal are numeric, subtotal is positive, and `(total - subtotal) / subtotal * 100 > 10`. |

Date, currency, payment-reference, address, and other exploratory checks in
`data_analysis.py` are not additional rules in `DecisionEngine`.

## Rejected hypotheses and exploratory checks

The following checks were investigated in `data_analysis.py` and were not
adopted as additional engine rules. Counts below were measured on the same
400 ground-truth training extractions. "Remaining errors" refers to the 13
`not_pay` invoices still classified as `pay` by the final benchmark.

| Hypothesis | Training observation and decision |
| --- | --- |
| Reject vendor name/address mismatches | Exact name, street, and city comparisons flagged 31, 6, and 18 valid `pay` invoices respectively (counts can overlap). No checked name/address mismatch caught a remaining error. Not adopted. |
| Reject invalid date ordering, nonpositive total/subtotal, total below subtotal, or unsupported currency | None of these checks caught a remaining error. No demonstrated incremental benefit on this sample. |
| Reject invalid RF/Swiss QR payment references | Reference validation caught none of the remaining errors. Retained for exploration only. |
| Detect duplicates using vendor, issue date, rounded total, and currency | This alternative signature caught none of the remaining errors. The implemented duplicate rule continues to use vendor key and invoice number. |
| Reject currencies absent from a vendor's payment history | Caught none of the remaining errors. Not adopted. |
| Assume a universal 8.1% tax rate | Expected-total differences were explored, but no rejection rule or decision threshold was adopted from this hypothesis. |
| Reject invoices above an absolute amount threshold | Thresholds from 10,000 to 200,000 introduced false rejections. At 10,000, 96 valid invoices would be rejected to catch 5 remaining errors; at 200,000, 5 valid invoices would be rejected and no remaining errors caught. Not adopted. |

These observations concern this training sample; they do not establish that
the checks would be unhelpful on other data. The implemented relative amount
anomaly rule (more than 10% above a positive subtotal) is separate from the
rejected absolute amount thresholds and the exploratory 8.1% assumption.

## Normalization and IBAN validation

- Text (including invoice numbers and issuer names): uppercase, trim, and
  collapse whitespace; missing or empty values become `None`.
- UIDs and IBANs: uppercase and remove all whitespace; missing or empty values
  become `None`. UID punctuation is preserved.
- Total and subtotal: convert using `pandas.to_numeric(errors="coerce")`.
- IBAN checks: at least five characters, ASCII alphanumeric characters, two
  initial letters followed by two digits. Move the first four characters to
  the end, convert letters to numbers (A=10 through Z=35), and require MOD-97
  remainder 1. Country-specific IBAN lengths and bank-account existence are
  not checked.

## Database requirements

Use Python 3.12+ with pandas (already declared in the root `pyproject.toml`);
SQLite support is in Python's standard library. No API key is required.
Provide an existing SQLite database containing these tables and columns:

| Table | Columns required by `DecisionEngine` |
| --- | --- |
| `vendors` | `uid`, `vendor_key`, `iban` |
| `blacklist` | `uid`, `iban`, `name` |
| `paid_invoices` | `vendor_key`, `invoice_number` |

Keep vendor UIDs unique after normalization: the lookup retains the last row
for duplicate normalized UIDs. The engine loads records at construction time;
create a new instance to pick up database changes.

The exploratory analysis additionally uses vendor name/address columns and
`paid_invoices.issued_on`, `paid_invoices.total`, and `paid_invoices.currency`.
Use the original competition schema for that script. Training evaluation also
requires `train.csv` with `id`, `extraction` (JSON), and `disposition` columns.

## DecisionEngine integration

Make `src/invoice_analysis/` importable (for example, add it to `PYTHONPATH`).
The required integration is:

```python
from decision_engine import DecisionEngine

engine = DecisionEngine(db_path="elsinore.sqlite")
result = engine.classify_invoice(extraction)
```

`extraction` is a dictionary with top-level `number`, `total`, and `subtotal`,
plus nested `issuer` (`uid`, `name`) and `payment` (`iban`) dictionaries.
`result` contains `disposition` (`pay` or `not_pay`) and `reasons` (a list of
triggered rule identifiers). Pass an explicit path to the existing database:
relative paths resolve from the current working directory. Without `db_path`,
the engine expects `elsinore.sqlite` beside `decision_engine.py`.

For example, with private inputs under the repository's ignored `data/`
directory, run from the repository root in the configured Python environment:

```powershell
$env:PYTHONPATH = (Resolve-Path src/invoice_analysis).Path
cd data
python
```

Then use the integration example above with your extraction dictionary.

## Run the analysis and evaluation locally

`data_analysis.py` reads `train.csv` and `elsinore.sqlite` from the current
working directory and writes `remaining_errors.csv` there. From the repository
root, with private inputs already in `data/`:

```powershell
cd data
uv run --project .. python ../src/invoice_analysis/data_analysis.py
```

`test_decision_engine.py` is an executable evaluation script, not an isolated
pytest test suite. It reads `train.csv` beside itself and constructs the engine
with its default database path. To run it unchanged, create a private ignored
working folder and copy the code and your separately obtained inputs into it:

```powershell
# Run from the repository root, after setting up the Python environment.
New-Item -ItemType Directory -Force data/decision_engine_check | Out-Null
Copy-Item src/invoice_analysis/*.py data/decision_engine_check/
Copy-Item data/train.csv,data/elsinore.sqlite data/decision_engine_check/
uv run python data/decision_engine_check/test_decision_engine.py
```

It prints normalization examples, IBAN validation examples, recalls, balanced
accuracy, overall accuracy, and a confusion matrix. Its examples print values
rather than assert expectations. The analysis also prints invoice and company
records: keep console output and generated error CSVs private.

## Limitations

- Rules were explored and evaluated on the same 400 training invoices. There
  is no held-out evaluation here; the reported score can reflect training-set
  tuning. The 13 remaining errors are still unresolved.
- Ground-truth fields bypass OCR/extraction failures. Performance with the
  team's actual extracted fields, unseen invoices, or the complete v4 pipeline
  has not been established by this benchmark.
- The engine expects an extraction dictionary with scalar field values and
  dictionary-shaped `issuer`/`payment` entries. It does not perform full input
  schema validation or recover from arbitrary malformed structures.
- Matching uses normalized exact values, without fuzzy vendor resolution.
  UID punctuation remains significant, and duplicate normalized vendor UIDs
  overwrite earlier lookup entries.
- IBAN validation checks format and checksum only, without country-specific
  lengths or account verification. A checksum-valid value can still be wrong.
- The greater-than-10% amount rule is a heuristic. It is not a general tax
  validator; missing/nonpositive subtotals bypass that rule. The engine does
  not independently reject every nonpositive amount, date, or currency issue.
- Database records are loaded once per engine instance. Supply the correct
  existing database and schema; the constructor does not validate a database
  path before SQLite opens it. A missing path can create an empty database
  and then fail while reading tables.
- The evaluation script depends on local private inputs and prints examples
  rather than providing an assertion-based automated test suite.

## Data and credentials

Only Python source, documentation, and ignore rules belong in this contribution.
Do not commit competition datasets, SQLite databases, CSV files, PDF invoices,
credentials, or environment files. Keep inputs and generated outputs under the
root `data/` directory, which is already ignored. The analysis directory's
`.gitignore` also excludes common data formats and credential filenames.
