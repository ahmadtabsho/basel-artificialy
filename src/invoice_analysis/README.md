# PrismAI: independent invoice analysis and validation

**Contributor:** Roya Salehi (`roya-salehi-data`) · **Review date:** 2026-12-05

This independent analytical benchmark complements the team's end-to-end invoice
pipelines. It established which business rules detect invalid invoices, measured
their contributions, and isolated a blind spot: a plausible subtotal-to-total
ratio can conceal a contradictory **printed VAT amount**.

The preserved ten-rule baseline classifies **387/400** training invoices correctly,
with **97.20% balanced accuracy**, 13 false approvals and zero false rejections.
The extended eleven-rule `DecisionEngine` now reproduces **400/400**, **100%
balanced accuracy**, **zero false approvals**, and **zero false rejections** using
the same ground-truth training fields plus the team's saved numerical VAT residuals.
No labels, document IDs, hard flags or final predictions enter the decision function.

This is a mixed-evidence training benchmark, not a new OCR run or unseen test
evaluation. VAT residuals are missing for 16 rows: 15 already rejected and one
correctly classified `pay` invoice. That pay case requires review and is **not
automatically payment-eligible**. Binary accuracy is not proof of complete VAT
coverage. Our separate 70B experiment confirms two discrepancies and one consistent
control from three original training PDFs.

| Evidence | Result | What it measures |
| --- | --- | --- |
| Preserved ten-rule baseline, reproduced locally | 387/400; BA 97.20%; accuracy 96.75% | Decisions on ground-truth training fields |
| Extended independent engine, reproduced locally | **400/400; BA 100%; accuracy 100%** | Ground-truth fields + saved `vat_sum_err`; one pay case held for VAT review |
| Independent PDF → OCR → Apertus 70B experiment | 3/3 VAT decisions; 12/12 checked fields | Three selected training PDFs only |
| `new_architecture` saved training feature/OOF artifacts, cross-checked locally | 400/400 decisions; all 13 benchmark misses rejected | Recorded pipeline results, not a fresh OCR/model run |
| Team public Kaggle result | **1.00000**, reported by team and repository | Public test scoring: extraction score × balanced accuracy |

The public result belongs to the team. It is not the independent engine's score
or evidence of private-test or production performance. Two team branches report
perfect submissions; revisions, artifacts, and missing receipt/cache evidence
are distinguished in the report.

- [Final analysis report](FINAL_REPORT.md): dataset, rule attribution, all 13
  errors, VAT case study, final implementation comparison, and limitations.
- [Jury-ready summary](JURY_SUMMARY.md): six concise answers and individual contribution.
- [Reproduction script](reproduce_analysis.py): local aggregate calculations and
  optional read-only comparison with committed team artifacts.

## Files and scope

| File | Purpose |
| --- | --- |
| `data_analysis.py` | Original exploration and successive rule baselines |
| `baseline_decision_engine.py` | Byte-identical preserved original ten-rule engine |
| `decision_engine.py` | Baseline subclass plus rule 11 and explicit VAT review status |
| `test_decision_engine.py` | Original executable training evaluation and normalization examples |
| `test_vat_reconciliation.py` | 19 offline synthetic tests, including metadata independence |
| `reproduce_analysis.py` | Reproduce baseline, extension and separate team-artifact comparison |
| `render_benchmark_figures.py` | Generate five SVG figures from reproduced aggregate results |

The original engine is preserved exactly in `baseline_decision_engine.py`;
`data_analysis.py` and the legacy test script are unchanged. The `Baseline V4` label in
`data_analysis.py` is the fourth independent analysis iteration, not the team's
v4 pipeline. This directory does not replace or modify the team's implementation.

## The eleven implemented rules

Any triggered rule returns `not_pay`; otherwise the engine returns `pay`.
An invoice can trigger several reasons. Missing/conflicting VAT preserves the
binary baseline result but sets `requires_review=True` and `auto_pay_eligible=False`.
Measured contributions and overlaps are
in [the report](FINAL_REPORT.md#validation-rules-and-contributions).

| # | Reason | Condition |
| --- | --- | --- |
| 1 | `missing_number` | Number missing or blank after normalization |
| 2 | `missing_total` | Total missing or not numeric |
| 3 | `missing_uid` | Issuer UID missing or blank |
| 4 | `missing_iban` | IBAN missing or blank |
| 5 | `unknown_vendor` | UID absent from vendor register |
| 6 | `blacklisted_vendor` | UID, IBAN, or normalized name matches blacklist |
| 7 | `already_paid` | Vendor key and normalized invoice number match payment history |
| 8 | `iban_mismatch` | Present invoice and registered IBAN differ |
| 9 | `invalid_iban` | Present IBAN fails implemented format/MOD-97 check |
| 10 | `amount_anomaly` | Positive subtotal and numeric total give markup greater than 10% |
| 11 | `vat_reconciliation` | Absolute printed-VAT residual, rounded to cents HALF_UP, exceeds 0.01 |

## Usage and database requirements

Use Python 3.12+ and pandas; the repository declares `pandas>=2.3,<3`.
No model or API key is needed for this benchmark. Provide an **existing** private
SQLite database with these columns:

| Table | Engine requires |
| --- | --- |
| `vendors` | `uid`, `vendor_key`, `iban` |
| `blacklist` | `uid`, `iban`, `name` |
| `paid_invoices` | `vendor_key`, `invoice_number` |

The original exploratory script also uses vendor names/addresses and payment
dates, totals, and currencies. Evaluation needs `train.csv` with `id`,
`extraction` (JSON), and `disposition`. The full dataset and database are not
distributed with this contribution.

Make this directory importable, then use:

```python
from decision_engine import DecisionEngine, VatEvidence

engine = DecisionEngine(db_path="elsinore.sqlite")
result = engine.classify_invoice(
    extraction,
    vat_evidence=VatEvidence(printed_vat_candidates=("128.19",)),
)
# Alternatively, use an already-computed saved residual:
result = engine.classify_invoice(extraction, vat_evidence=VatEvidence(saved_residual=271.16))
# Inspect result["requires_review"] and result["auto_pay_eligible"], not just disposition.
```

The amounts above illustrate the documented case; supply the actual evidence for
the invoice being evaluated. Candidates are alternative readings of the **overall
printed VAT total**, not VAT line items to sum. Distinct cent-normalized candidates
require review, even if one balances. Missing, nonfinite, negative saved residuals
or invalid inputs never count as successful reconciliation. The original engine
is available as `from baseline_decision_engine import DecisionEngine`.

`extraction` contains `number`, `subtotal`, `total`, nested `issuer` (`uid`,
`name`), and nested `payment` (`iban`). The result contains `disposition` and
`reasons`, plus `vat_reconciliation`, `requires_review`, and `auto_pay_eligible`.
Binary `disposition` is a benchmark classification, not authorization to pay.
An explicit database path is recommended. Relative paths resolve from
the working directory; the default is beside `decision_engine.py`. The original
constructor can create an empty database if its path does not exist, then fail
on missing tables. The new reproduction script checks paths and reads SQLite
in read-only mode.

Normalization uppercases and collapses text whitespace. UID/IBAN normalization
removes whitespace but retains UID punctuation. Amounts use
`pandas.to_numeric(errors="coerce")`. IBAN validation checks ASCII alphanumeric
format, two letters and two check digits, then MOD-97 after moving the first
four characters to the end (A=10 … Z=35). It does not validate country-specific
lengths or account ownership. Vendor records are loaded once per instance;
duplicate normalized UIDs retain the last row.

## Reproduce the report

From the repository root, with the private inputs in its parent directory:

```powershell
New-Item -ItemType Directory -Force ../final_analysis_local | Out-Null
python -B src/invoice_analysis/reproduce_analysis.py `
  --train ../train.csv --db ../elsinore.sqlite `
  --team-ref ae7140ae2193530187496f58d89e6bbd0d7bf434 `
  --output ../final_analysis_local/extended_reproduction.json
python -B -m unittest discover -s src/invoice_analysis -p test_vat_reconciliation.py -v
python -B src/invoice_analysis/render_benchmark_figures.py `
  --report ../final_analysis_local/extended_reproduction.json `
  --output-dir src/invoice_analysis/figures
```

Omit `--team-ref` for the original baseline alone. That option reads the
already-fetched Git objects in memory; it does not switch branches, download
data, run OCR, or call APIs. The JSON includes hashes, missingness, class counts,
rule contributions, benchmark stages, and the remaining error IDs. Optional
extension loads only `id`, `split`, `vat_sum_err` from the team artifact. IDs and
split align records; only the numerical residual enters prediction. Labels are
used afterward for scoring. The separate team-artifact audit also reads saved
features/OOF results for comparison; those predictions are never extension inputs.
Output files must stay outside the repository. See [calculation definitions and
evidence limits](FINAL_REPORT.md#reproduction-and-evidence-register).

The original `data_analysis.py` reads inputs from the working directory and
writes `remaining_errors.csv`; its CSV reflects an earlier **33-error** stage,
so do not use that file as the ten-rule baseline's 13-error list. The original
`test_decision_engine.py` expects inputs beside itself and prints examples and
metrics; it is not an isolated pytest suite. Prefer the new reproduction command
for this report.

## Data handling and limitations

Keep datasets, databases, PDFs, raw extraction/OCR caches, CSV/JSON outputs,
credentials, tokens, and environment files private. Only source, analytical
documentation and aggregate SVG figures belong here. Existing ignore rules remain.

Rules were developed on the same training sample used for evaluation. Ground-truth
fields bypass OCR failures; the extension adds a derived saved VAT feature whose
underlying operands/cache are unavailable. It cannot independently establish that
those VAT values were faithfully extracted. Missing/conflicting evidence requires
review. Neither the 10% heuristic nor arithmetic consistency is a general guarantee
of invoice validity. Full recommendations are in [FINAL_REPORT.md](FINAL_REPORT.md).

## Benchmark figures

### Benchmark Evolution

The first four stages use ground-truth training extraction fields. The final stage
adds saved VAT residuals and is the extended benchmark, not an end-to-end OCR score.

![Benchmark Evolution: original benchmark and extended saved-VAT benchmark](figures/benchmark_evolution.svg)

### Validation Rule Contributions

Rules 1-10 are the original benchmark controls. Rule 11 uses saved VAT residuals.
Bars count new detections in rule order; fires and unique catches show overlap.

![Validation Rule Contributions: ten original rules and saved-VAT rule eleven](figures/rule_contributions.svg)

### Remaining Error Analysis

The original benchmark's 13 false approvals are rejected by the added VAT rule.
The extended binary result is 400/400; missing VAT still holds one pay case for review.

![Remaining Error Analysis: original errors resolved using saved VAT residuals](figures/vat_errors_resolved.svg)

See also the [final confusion matrix](figures/final_confusion_matrix.svg) and
[original versus extended engine comparison](figures/engine_comparison.svg), both
embedded in [the full report](FINAL_REPORT.md).
