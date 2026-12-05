# PrismAI independent data analysis: final report

Roya Salehi (`roya-salehi-data`) · HackApertus 2026 · reviewed 2026-12-05

## Executive summary

The preserved independent ten-rule baseline achieves **387/400**, **97.20%
balanced accuracy**, and zero false rejections using ground-truth training fields.
The extended eleven-rule engine now achieves **400/400**, **100% balanced accuracy**,
**zero false approvals and zero false rejections**, after adding the team's saved
numerical VAT residuals. This was computed by executing our extended engine on
all 400 invoices, not by adopting team predictions.

The available feature is `vat_sum_err` from `new_architecture`; its upstream
operands and raw extraction cache are unavailable. Six resolved cases have equal
subtotal and total; seven have other VAT discrepancies. IDs only join evidence;
labels, hard flags, findings and final predictions are excluded from decisions.
This is a **mixed-evidence training benchmark**, not a fresh 400-PDF run.
Sixteen residuals are missing, including one valid pay invoice: its binary
classification is correct, but payment eligibility is blocked pending review.
Thus 100% binary accuracy does not mean full VAT coverage.

Our independent PDF → RapidOCR → Apertus v1.5 70B experiment supplies direct
evidence for two discrepancies and one consistent control. The model copied
the printed VAT; deterministic arithmetic exposed the errors. The team reports
a **1.00000 public Kaggle score**. That score, the saved team training results,
the original ground-truth benchmark, the extended saved-feature benchmark, and
the three-PDF experiment are different evaluations.

## Final implementation and submission provenance

All remote branches were fetched without checking out or merging another branch.
`main` remains at template commit `78fedf6778571e2060b3d35bcb26f5ce3eb8d0e4`;
it is not the final pipeline. Two branches associate code with perfect public
submissions:

| Implementation | Immutable revision | Available evidence |
| --- | --- | --- |
| Latest score-bearing `new_architecture`, v3 | [`ae7140ae2193530187496f58d89e6bbd0d7bf434`][new] | README score history, `elsinore/` code, final and earlier submissions, training features/OOF results, CV metrics, test audit trail |
| Deterministic two-example pipeline, v14, `exp/final-analysis` | [`572b1c6fc50c38ab1548ae864a663a432ceeef13`][v14] | Technical report, final runbook, extraction/validation/polish code; final subtotal change introduced at `5cfb7a2` |

The strongest committed submission evidence is `new_architecture`'s
`outputs/submission.csv`, SHA-256:
`f868297e6fe1b09f771ad91a5cd59fc60ca6fa9ea9c62f94642cf87a2b6ddc86`.
Its 200 IDs comprise 108 `not_pay` and 92 `pay`. Comparing its v2 and v3 files
shows exactly one changed field: the missing IBAN for `doc-99fe3d37f72d` is
recovered with the printed Greek country prefix; its `not_pay` decision stays
unchanged. The [branch README][new-readme] associates that correction with
0.99884 → 1.00000.

The v14 branch's tracked `submission.csv` is byte-identical to the earlier
`feat/apertus-2shot-deterministic` artifact, SHA-256
`6a9acbc575815128a0b6977ad9d803bfb2138b9d4b7e9f6cff02bc514f348fe7`.
It still has fields described as fixed later in v14 documentation, so it cannot
be treated as the final v14 output. The two branches' tracked CSVs share all
200 decisions but differ in 22 extraction fields across 20 invoices.

**Evidence boundary:** the public score is reported by the user and both final
branch documents. A Kaggle receipt tying it to a file hash and commit is unavailable; the
leaderboard could not be retrieved during this review. We can identify exact
score-associated code and artifacts, but cannot independently select one unique
uploaded winner. No private leaderboard result is available. The branches'
different training metrics must remain separate.

## Dataset analysis

Recomputed from the private training CSV and database:

| Property | Count | Share of 400 |
| --- | ---: | ---: |
| Labeled invoices / unique IDs | 400 / 400 | 100% |
| `pay` | 168 | 42% |
| `not_pay` | 232 | 58% |
| CHF / EUR | 285 / 115 | 71.25% / 28.75% |
| Missing invoice number | 8 | 2% |
| Missing total | 14 | 3.5% |
| Missing issuer UID | 29 | 7.25% |
| Missing IBAN | 20 | 5% |
| Missing payment reference | 140 | 35% |

All missing number/total/UID/IBAN cases are `not_pay`; counts can overlap.
Missing references include **52 valid pay invoices**, so absence alone is not a
safe rejection rule. Subtotal, dates, currency, issuer name, and the five address
fields have no missing values in the labeled extractions. The scored training
schema has **no printed VAT amount or VAT rate field**.

The database contains **140 vendors, 20 blacklist entries, and 632 paid invoices**.
All vendor UIDs are unique after normalization. Master data is sparse: **101/140
vendors lack an IBAN**, and **76/140 lack a name**. A checksum therefore
complements master-data matching; missing register data cannot prove a mismatch.

The new README reports 358/400 image-only PDFs; the v14 report describes four
languages and 235 Swiss QR-bills. These are team-reported PDF properties. Only
three source PDFs are available locally, so this review did not recount all
400 documents. [New report][new-readme], [v14 report][v14-report].

## Validation rules and contributions

The original ten-rule engine is preserved byte-for-byte as
`baseline_decision_engine.py`; `decision_engine.py` subclasses it. Any rejection
reason produces `not_pay`. This first table describes the original baseline,
recomputed on ground-truth training fields:

- **Fires:** all invoices triggering that rule, including overlap.
- **Unique:** invoices rejected only by that rule; removing it from the full
  engine loses these detections.
- **Sequential new:** added detections in the displayed order; this depends on
  order and is not a causal estimate on unseen data.

| Rule | Fires on `not_pay` | Fires on `pay` | Unique | Sequential new |
| --- | ---: | ---: | ---: | ---: |
| Missing number | 8 | 0 | 8 | 8 |
| Missing total | 14 | 0 | 14 | 14 |
| Missing UID | 29 | 0 | 0 | 29 |
| Missing IBAN | 20 | 0 | 20 | 20 |
| Unknown vendor | 116 | 0 | 50 | 87 |
| Blacklisted vendor | 37 | 0 | 0 | 0 |
| Already paid: vendor + number | 31 | 0 | 31 | 31 |
| Registered IBAN mismatch | 10 | 0 | 8 | 10 |
| Invalid IBAN format/checksum | 10 | 0 | 8 | 8 |
| Total/subtotal markup >10% | 12 | 0 | 12 | 12 |

Sequential contributions total **219 detected `not_pay` invoices**. Blacklist and
missing-UID rules overlap unknown-vendor rejection in this sample; zero unique
contribution does not make them dispensable controls. IBAN mismatch and checksum
overlap on two invoices. There are 151 invoices with one reason, 68 with two,
and 181 with none (168 valid + 13 missed invalid invoices).

### Benchmark evolution and reproducible calculations

| Independent stage | Correct / 400 | False approvals | False rejections | Balanced accuracy |
| --- | ---: | ---: | ---: | ---: |
| Required fields + vendor lookup | 326 | 74 | 0 | 84.05% |
| + blacklist and paid-number duplicates | 357 | 43 | 0 | 90.73% |
| + registered IBAN mismatch | 367 | 33 | 0 | 92.89% |
| + IBAN validation and amount anomaly | **387** | **13** | **0** | **97.20%** |

Confusion matrix, with **true labels in rows**:

| True label | Predicted `pay` | Predicted `not_pay` |
| --- | ---: | ---: |
| `pay` | 168 | 0 |
| `not_pay` | 13 | 219 |

```text
Pay recall        = 168 / 168                         = 100.00%
Not-pay recall    = 219 / 232                         = 94.39655% → 94.40%
Balanced accuracy = (168/168 + 219/232) / 2            = 97.19828% → 97.20%
Overall accuracy  = (168 + 219) / 400 = 387 / 400      = 96.75%
False approvals   = 232 - 219 = 13; false rejections = 168 - 168 = 0
```

These are classification metrics on **ground-truth training extractions**, not
OCR output or unseen test data. Kaggle multiplies extraction quality by balanced
accuracy. This benchmark bypasses extraction and cannot claim that combined score.

![Benchmark evolution: original ground-truth stages and extended saved-VAT stage](figures/benchmark_evolution.svg)

The blue stages use ground-truth extraction fields only. The teal final stage adds
saved VAT residuals; it is a different evidence configuration. All five figures
are reproducible from `extended_reproduction.json` using `render_benchmark_figures.py`.

## Extended eleven-rule benchmark: verified results

`DecisionEngine.classify_invoice(extraction, vat_evidence=...)` retains the baseline
rules and adds `vat_reconciliation`. Typed `VatEvidence` accepts either alternative
overall printed VAT totals or a saved absolute residual. The direct path computes
`abs(total - subtotal - printed_vat)` with Decimal arithmetic. The saved-feature
path compares the upstream residual. Both round it to cents using `ROUND_HALF_UP`
and reject a residual greater than **0.01**.

The saved residual was computed from the team's extracted operands; it is not
recomputed from ground-truth subtotal/total here. Without raw VAT and the team's
operand cache, we cannot independently verify that alignment or extraction fidelity.
This limits the claim to classification with the supplied evidence.

### Prediction inputs and safeguards

The reproduction script reads only `id`, `split`, and `vat_sum_err` for the
extension. IDs/split are join keys, removed at the prediction boundary.
`predict_extended()` accepts extraction dictionaries and numerical residuals only.
No labels, `vat_arith_bad`, `hard`, findings, OOF probabilities or final dispositions
enter that function. Labels are used after predictions exist, for scoring and
error analysis. There are no special rules for the thirteen document IDs.

Conflicting cent-normalized candidates require review; the engine never chooses
one merely because it balances. Missing, invalid or nonfinite values also require
review. For backward-compatible binary scoring, unknown VAT adds no rejection
reason; the original rules determine `disposition`. However, `requires_review=True`
and `auto_pay_eligible=False` prevent treating that pay classification as clearance.

| Extended metric | Verified result |
| --- | ---: |
| Correct classifications | **400/400** |
| Balanced accuracy / overall accuracy | **100% / 100%** |
| Pay recall / not-pay recall | **168/168 / 232/232** |
| False approvals / false rejections | **0 / 0** |
| New VAT detections beyond baseline | **13** |
| Residuals available / missing | **384 / 16** |
| Consistent / inconsistent residuals | **358 / 26** |
| Pay classifications requiring VAT review | **1** |
| Pay-eligible after implemented checks | **167** |

Of the 16 missing residuals, 15 have baseline rejection reasons and one has a
correct binary pay classification. All 16 carry incomplete-VAT status. Saved
residuals cannot establish whether upstream candidate conflicts existed; those
cases are covered by synthetic tests, not measured conflict prevalence on train.

```text
Extended pay recall        = 168/168 = 1
Extended not-pay recall    = 232/232 = 1
Extended balanced accuracy = (1 + 1)/2 = 100%
Extended overall accuracy  = (168 + 232)/400 = 100%
False approvals = 0; false rejections = 0
Payment eligibility is separate: 167 eligible; 1 pay case requires VAT review.
```

| True label | Predicted `pay` | Predicted `not_pay` |
| --- | ---: | ---: |
| `pay` | 168 | 0 |
| `not_pay` | 0 | 232 |

![Extended benchmark confusion matrix using saved VAT residuals](figures/final_confusion_matrix.svg)

### Original and extended independent engines

![Original ground-truth benchmark versus extended benchmark with saved VAT residuals](figures/engine_comparison.svg)

### Contributions with all eleven rules enabled

Unique contributions change when a new rule overlaps earlier detections and must
not be copied unchanged from the ten-rule table.

| Rule | Fires on `not_pay` | Fires on `pay` | Unique | Sequential new |
| --- | ---: | ---: | ---: | ---: |
| Missing number | 8 | 0 | 7 | 8 |
| Missing total | 14 | 0 | 14 | 14 |
| Missing UID | 29 | 0 | 0 | 29 |
| Missing IBAN | 20 | 0 | 20 | 20 |
| Unknown vendor | 116 | 0 | 50 | 87 |
| Blacklisted vendor | 37 | 0 | 0 | 0 |
| Already paid | 31 | 0 | 31 | 31 |
| IBAN mismatch | 10 | 0 | 8 | 10 |
| Invalid IBAN | 10 | 0 | 8 | 8 |
| Amount anomaly | 12 | 0 | 0 | 12 |
| **Printed VAT reconciliation** | **26** | **0** | **13** | **13** |

The 26 VAT flags overlap twelve amount anomalies and one missing-number case;
the other thirteen are new detections. Sequential contributions now sum to 232.
Balanced-accuracy progression:
**84.05% → 90.73% → 92.89% → 97.20% → 100%**. The final step adds a new evidence
source, not merely another condition over the original ground-truth schema.

![Validation rule contributions: original ten rules plus saved-VAT reconciliation](figures/rule_contributions.svg)

Bars show new detections in rule order; fires and unique catches account for overlap.
Rules 1-10 use the original ground-truth fields; rule 11 adds saved VAT residuals.

## All 13 baseline errors and their resolution

The list was regenerated from the current engine. The older local
`remaining_errors.csv` has 33 errors and is not the current list. All rows below
are labeled `not_pay`, but the original baseline returns `pay` with no reasons.
The extended engine now rejects all thirteen using their numerical VAT residuals.

Each has **`vat_arith_bad` as its sole hard flag** in the final team's
[saved features][features]. Its [saved OOF result][oof] is `p_not_pay=1.0`,
consistent with the hard-rule override. This probability is not independent
confirmation by TabPFN: the override forces it to 1.

| Invoice | Currency | Ground-truth subtotal/total pattern | Saved team VAT residual | Direct PDF experiment |
| --- | --- | --- | ---: | --- |
| `doc-15407651d6ed` | CHF | 5.355% implied markup | 99.00 | Unavailable |
| `doc-387fadd09cf4` | EUR | Subtotal = total | 6.38 | Unavailable |
| `doc-46574c60d6aa` | EUR | Subtotal = total | 11,031.40 | Unavailable |
| `doc-77308ab76207` | CHF | Approximately 8.1% markup | 107.28 | Unavailable |
| `doc-77aa6dee1c0c` | EUR | Approximately 8.1% markup | **271.16** | Printed VAT 128.19 confirmed |
| `doc-97292bd6e4d1` | EUR | Approximately 8.1% markup | **268.35** | Printed VAT 237.14 confirmed |
| `doc-a03ee8d1c37b` | EUR | Subtotal = total | 14,025.96 | Unavailable |
| `doc-ba68a7aa1ea8` | CHF | Subtotal = total | 1,407.46 | Unavailable |
| `doc-c661893637a1` | CHF | Subtotal = total | 240.00 | Unavailable |
| `doc-c812d07eb6b8` | EUR | Approximately 8.1% markup | 319.62 | Unavailable |
| `doc-d85af6080de4` | CHF | Approximately 8.1% markup | 2,824.78 | Unavailable |
| `doc-e40ab4ecb462` | EUR | Subtotal = total | 1,841.21 | Unavailable |
| `doc-ea09f87329a1` | EUR | 8.079% implied markup | 0.36 | Unavailable |

Residuals are the team's saved `abs(subtotal + extracted VAT - total)`, rounded
to two decimals. They are not independently re-read VAT values for the eleven
unexamined PDFs. The raw VAT candidates cannot be recovered uniquely from these
absolute residuals.

| Error category | Count | Share | Added information |
| --- | ---: | ---: | --- |
| Equal subtotal and total, with recorded VAT discrepancy | 6 | 46.15% | Tax not reflected in payable total; a 0% markup passes our heuristic |
| Other VAT reconciliation discrepancies | 7 | 53.85% | Printed VAT differs from the subtotal-to-total gap despite markup below 10% |

Five of the latter seven look like an ordinary 8.1% increase; the others imply
5.355% and 8.079%. None exceeds the independent 10% threshold. The missing VAT
field, rather than another IBAN/date/name rule, explains the benchmark blind spot.

Across the saved team training features, VAT arithmetic fires on **26** invoices;
**13 are unique catches**, exactly this list. Removing `vat_arith_bad` from the
saved hard flags recreates exactly these 13 errors. With it, hard rules flag all
232 `not_pay` rows and no `pay` rows: `(232 + 168)/400 = 100%` recorded accuracy.
The frozen baseline stays at 387/400. Our separately executed extension reproduces
400/400 using numerical VAT evidence, without importing the team's decision flags.

![Remaining error analysis: 13 baseline false approvals resolved using saved VAT residuals](figures/vat_errors_resolved.svg)

## VAT discrepancy case study and 70B experiment

For `doc-77aa6dee1c0c`, the printed values are subtotal 4,930.20, rate 8.1%,
VAT 128.19, and total 5,329.55 (EUR). Silently calculating the VAT would produce
`round(4930.20 × 0.081, 2) = 399.35`, concealing the printed contradiction:

```text
abs(5329.55 - 4930.20 - 128.19) = 271.16 EUR
abs(5329.55 - 4930.20 - 399.35) =   0.00 EUR
```

Our Hugging Face GPU job actually ran Apertus v1.5 70B on OCR from the three
original PDFs. It reused the unchanged VAT prompt from
[`src/apay/vat.py::SYSTEM` at `f663d2c`][vat-prompt]: copy printed values,
including wrong ones, and never calculate or correct them. No labels, expected
amounts, or manually corrected OCR were supplied to the model.

| Training invoice | Subtotal | Rate | Extracted printed VAT | Total | Residual | VAT decision / label |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `doc-77aa6dee1c0c` | 4,930.20 | 8.1% | 128.19 | 5,329.55 | 271.16 | `not_pay` / `not_pay` |
| `doc-97292bd6e4d1` | 6,240.60 | 8.1% | 237.14 | 6,746.09 | 268.35 | `not_pay` / `not_pay` |
| `doc-dea80f1ef516` | 2,606.60 | 8.1% | 211.13 | 2,817.73 | 0.00 | `pay` / `pay` |

All amounts are EUR. All **12 checked fields** match saved visually verified
references; all **3 VAT decisions** match training labels. The third invoice is
a valid control, not one of the 13 errors. Reconciliation used Decimal arithmetic
and a **0.06** tolerance. A VAT-only pass is not a complete payment authorization.
These are three selected training PDFs, not a representative or unseen test set.

Configuration: `Infomaniak-AI/Apertus-1.5-70B-Instruct` at revision
`aeba489e0809b4d72f8fc69701af66cd545f7ec3`; four A100 GPUs, BF16, tensor parallel 4,
context 8,192, temperature 0, seed 0, thinking disabled. RapidOCR 3.4.2 read all
seven pages at 300 dpi; the successful retry reused that OCR unchanged.
Prompt SHA-256:
`114a9c3a9d15dbad470eb23c99701123db7a7c2ca2d64d9e67ede6558c47557a`.

The [successful job][hf-job] completed after earlier OpenCV import and
chat-template failures. Total estimated compute was **$2.50**, with a conservative
wall-time estimate of **$2.67**, within the $5 cap. These are estimates, not a
billing receipt; private-bucket storage is excluded. All jobs ended. No additional
paid execution was performed for this review. A mutable container tag and logged
dependency warning limit exact environment reproduction; pin a digest next time.

### VAT logic investigation

Earlier D5 logic accepted any reconciling subtotal/VAT candidate pair and passed
when grounding left insufficient values. The v5 reread logic rejected only if
all VAT candidates disagreed; a disagreement between first and second totals did
not always exclude the second VAT candidate. These were source/synthetic
findings, not proof of the original production decision for a particular invoice.

Final code improves recovery but retains a related risk. Isolated local tests
of its exact arithmetic/selection statements produced:

| Synthetic doc-77 input | v14 arithmetic-only outcome | New architecture VAT hard flag |
| --- | --- | --- |
| Correct VAT 128.19 | Reject | Yes: 271.16 residual |
| Missing VAT | No VAT rejection | None |
| Calculated VAT 399.35 | No VAT rejection | None |
| Candidates 128.19 and 399.35 | No VAT rejection: one balances | None: selects 399.35 |

[v14 `InvoiceValidator.decide`][v14-validator] requires **all** verified
candidates to exceed 0.05 before rejecting a mismatch. [New `fuse`][new-extract]
chooses the VAT candidate with minimum residual; that block lacks the explicit
`amount_in_text` grounding applied to subtotal and total. [New `audit`][new-audit]
flags VAT sum error above **0.011**. Rate/amount disagreement can add a finding,
but is not itself a hard rule.

The tests omit upstream OCR/model processing and other rejection rules. They
do not contradict the recorded correct results; they demonstrate that a
balancing candidate alone does not prove faithful extraction.

## Comparison with the final team solutions

| Stage | Independent benchmark | `new_architecture` | Parallel deterministic v14 |
| --- | --- | --- | --- |
| Input | Ground-truth JSON; extension also receives saved VAT residuals | PDFs, text layer, PP-OCRv6, QR | PDFs, Latin RapidOCR, QR |
| Apertus | None | Verbatim spans, strict JSON; deterministic parsing | Two TF-IDF examples, strict JSON; current invoice ID excluded |
| OCR recovery | None | Layout/orientation, no per-line flip, Tesseract and zoom rescue | Header/footer, 350-dpi ID reread, contrast-enhanced second read |
| Finance | Baseline markup >10%; extension adds VAT residual validation | Printed VAT side channel, sum/rate/decimal-shift features | VAT candidates, neutral verification, multi-rate handling |
| Decision | Ten-rule baseline; extension adds VAT residual rule and explicit review status | Hard rules, TabPFN otherwise, optional Apertus adjudication | Deterministic validation; later polish cannot change decision |
| Training result | Baseline 387/400 on GT fields; extension 400/400 with saved residuals, one pay case requiring VAT review | Recomputed 400/400 on saved features/OOF | Reported extraction 0.9985, BA 0.9906, combined 0.9891; 3 false approvals and 1 false rejection |

The v14 reported counts imply `396/400 = 99%` decision accuracy and
`(167/168 + 229/232)/2 = 99.0554%` balanced accuracy. Its final training predictions
and cache are absent, so per-ID overlap with our 13 cannot be established for
that branch. The new architecture's different 400/400 result cannot replace it.

| Revision / relevant paths and functions | Responsibility |
| --- | --- |
| New `elsinore/ingest.py`: `_run_ocr`, `relayout`, `add_secondary_ocr`, `add_zoom_ocr` | Layout reconstruction and missed-text recovery; `use_cls=False` avoids 180-degree flips of short numbers |
| New `elsinore/extract.py`: `SYSTEM`, `llm_spans`, `fuse`, `extract_doc` | Printed spans, QR fusion, legal form/date/number/reference parsing, IBAN prefix recovery and missing-field rescue |
| New `elsinore/audit.py`: `audit`, `norm_number`, `hard_flags` | Database and duplicate checks, IBAN/UID checksums, financial features; VAT hard rejection at residual >0.011 |
| New `elsinore/classify.py`: `hybrid`, `cross_validate` | Hard flags override to probability 1; stratified and vendor-grouped CV |
| New `elsinore/orchestrator.py`: `route` | Hard reject; probability <0.15 approves, >0.85 rejects; middle cases may request Apertus adjudication |
| v14 `src/extractor.py`: `ApertusExtractor.extract`, `_verify_amounts` | Rereads missing/conflicting VAT; grounds reread candidates; protects non-null single-rate subtotal from replacement |
| v14 `src/pipeline.py`, `src/polish.py::polish`, `src/issue_date.py` | Decision first; subsequent field cleanup uses QR numbers, terms, issue-date labels, second reads and confirmed subtotal |

The saved new-architecture test trail has 108 hard rejections, 92 low-risk
approvals, and no adjudications. Its 26 VAT arithmetic flags include 13 unique
training catches; the implied-rate hard flag catches 12, none uniquely. In
particular, doc-972's rate-disagreement finding is not the hard rule that resolves it.

The [v14 report][v14-report] credits later public gains to extraction cleanup:
0.99538 (v10), 0.99807 (v11), 0.99923 (v12), 0.99961 (v13), 1.00000 (v14).
It reports **20 training fields fixed, zero broken**: field counts, not twenty
newly correct decisions, and not replayed here. The last subtotal rule accepts a
printed labeled value confirmed through a configured VAT rate; it does not
establish that the printed VAT amount itself reconciles.

The [new report][new-readme] records a separate 0.98426 → 0.99884 → 1.00000
history ending with IBAN prefix recovery. Neither final extraction polish nor
the last public-score step should be credited as the cause of our 13 VAT detections.

## Rejected hypotheses

Recomputed on independent ground-truth training fields:

| Proposed rejection | Observation | Conclusion |
| --- | --- | --- |
| Exact vendor name/street/city mismatch | Flags 31 / 6 / 18 valid invoices; catches none of the 13 | Blanket rejection is unsafe with printed typos and sparse master data |
| Invalid date order, nonpositive amounts, total below subtotal, unsupported currency | Catches no remaining error | No incremental benefit shown here |
| Invalid RF/QR reference; alternate vendor/date/total/currency duplicate signature; currency absent from vendor history | Catches no remaining error | Explorations, not claimed fixes |
| Universal 8.1% VAT assumption | Five errors already show approximately that markup | Need printed VAT, not a presumed rate |
| Absolute total >10,000 | Rejects 96 valid invoices to catch 5 misses | Too many false rejections |
| Absolute total >200,000 | Rejects 5 valid invoices, catches no misses | No demonstrated benefit |

These findings concern this sample. Date/reference controls can still be useful
elsewhere. The rejection of blanket name/address corrections also matches the
team's observation that planted spelling errors must remain faithful to the page.

## Limitations and production recommendations

1. **Preserve evidence:** saved residuals cannot reconstruct missing upstream
   operands or expose conflicts hidden before feature generation. Store spans,
   page/box positions, raw candidates, and
   separate normalized values. Missing or conflicting VAT should route to review.
   Do not select a candidate merely because it balances; retain OCR disagreements.
2. **Separate extraction from finance:** use Decimal arithmetic, explicit rounding,
   and reconciliation of VAT bases/rates, printed VAT, subtotal, total, and QR.
   Support legitimate multi-rate/zero-rate/foreign tax, discounts and credit notes.
   Neither a 10% heuristic nor a Swiss rate list is a universal tax validator.
3. **Revalidate corrections:** v14 decides before polishing fields. Preserve the
   decision-input snapshot and flag later identity/amount/date changes that could
   alter validation. Final fields and decisions need an explainable relationship.
4. **Measure generalization:** rules were designed on these 400 invoices. Such
   training-informed controls persist across CV folds; vendor GroupKFold does not
   remove that bias. Use a frozen holdout, new vendors/templates, and OCR corruption
   tests. Public perfection does not establish private-test or production accuracy.
5. **Preserve reproducibility:** record submission hash, commit and Kaggle receipt;
   retain private OCR/extraction/audit caches and exact model/container versions.
   v14 also depends on the same 40-file training OCR example set: changing it changes
   prompts and cache keys. Temperature zero alone does not ensure identical reruns.
6. **Operational checks:** validate input schemas and existing DB paths; refresh
   master data deliberately, reject duplicate normalized UIDs, check country-specific
   IBAN lengths and account ownership. Classification is separate from authorizing
   the actual payment.

## Individual contribution

Roya Salehi's documented contribution is the independent analysis, ten-rule
benchmark and reusable `DecisionEngine`, measured rule contributions, rejected
hypotheses, investigation of all 13 false approvals, source-level VAT failure
analysis, and independently executed Apertus 70B three-PDF experiment. This review
connects those findings to the team's recorded detections and provides reproducible
calculations and jury material. The completed extension adds rule 11, preserves
the baseline, verifies 400/400 with saved financial features, and supplies 19
offline tests and five reproducible SVG visualizations.

The team's OCR pipelines, final extraction corrections, TabPFN implementation,
and perfect public submission are team work. Evidence supports complementary
analysis and validation; it does not establish that this engine produced the
winning submission or that all team rules originated in this analysis.

## Reproduction and evidence register

Run [the README command](README.md#reproduce-the-report). The new script calls
the frozen baseline and extended engine, reads SQLite in read-only mode, computes contributions from
reason lists, aligns all 400 saved IDs/labels, and reads optional Git blobs in
memory. No checkout, model execution or network request is needed. It records
input/blob hashes; generated output stays outside the repository.

Preserved `baseline_decision_engine.py` local-file SHA-256 (Git may normalize CRLF):
`287329f45fb5ab1c4a077b980a1e382f050f7e6c5f37176cd9df79a704df3a71`.
Validation used Python 3.14.6 and pandas 3.0.5 locally, outside the team's declared
pandas `>=2.3,<3` range. The successful checks do not establish compatibility with
every supported environment; no project dependency files were changed.

| Claim | Evidence | Availability / boundary |
| --- | --- | --- |
| Independent 387/400 and rule contributions | Original engine + private training CSV/SQLite; `reproduce_analysis.py` | Recomputed; inputs not committed |
| Extended independent 400/400 | Extended engine + same fields + saved `vat_sum_err` | Recomputed; labels score afterward; 16 unknown VAT inputs, one pay review |
| All 13 recorded team resolutions | New `outputs/features_pred.csv`, `outputs/oof_tabpfn.csv`, `outputs/cv_results.csv` | Read from fetched Git; not copied into this branch |
| Final test decisions/routes | New `outputs/submission.csv`, `outputs/audit_trail.jsonl` | 200 rows available; test labels unavailable |
| Full 400-invoice extraction accuracy | New README says 100%; v14 reports a different result for its pipeline | Raw OCR/LLM/extraction caches unavailable; field accuracy not independently verified |
| v14 final output / per-ID training errors | Technical report and runbook | Final output/cache absent; tracked CSV is earlier |
| Public 1.00000 | User and two final branch reports | Receipt and private-test evidence unavailable |
| Three-PDF results | Private `vat_experiment/outputs/extractions.json`, `evaluation.json`, `outputs/execution.jsonl`, `job.log`, `inputs/experiment.json`, `cost_report.json` | Saved locally and rechecked; only analytical summary included |
| VAT edge cases | Exact source arithmetic blocks with synthetic inputs | Isolated tests, not full pipeline execution |

Relevant checks passed: 19 synthetic unittest cases covering correct/inconsistent/
missing/conflicting/zero-rated VAT, cent tolerance, float noise, invalid inputs,
input immutability, and metadata/join independence; both full training evaluations;
original executable evaluation, Python syntax,
normalization/checksum assertions, reproduced benchmark and team artifact counts,
read-only input hash checks, and missing-database/output-location guards. The
original evaluation prints examples; it is not an assertion-based pytest suite.
The original exploratory predictions were also checked against the engine with
CSV output suppressed. No full team OCR/model test was run without its cache.

VAT artifacts live outside `team-repository`. Model output was evaluated afterward
against labels and visually checked references. This change contains no datasets,
PDFs, databases, raw OCR/model outputs, credentials or tokens. No paid API requests
were made during this final review.

[new]: https://github.com/ahmadtabsho/basel-artificialy/commit/ae7140ae2193530187496f58d89e6bbd0d7bf434
[new-readme]: https://github.com/ahmadtabsho/basel-artificialy/blob/ae7140ae2193530187496f58d89e6bbd0d7bf434/README.md
[new-extract]: https://github.com/ahmadtabsho/basel-artificialy/blob/ae7140ae2193530187496f58d89e6bbd0d7bf434/elsinore/extract.py
[new-audit]: https://github.com/ahmadtabsho/basel-artificialy/blob/ae7140ae2193530187496f58d89e6bbd0d7bf434/elsinore/audit.py
[features]: https://github.com/ahmadtabsho/basel-artificialy/blob/ae7140ae2193530187496f58d89e6bbd0d7bf434/outputs/features_pred.csv
[oof]: https://github.com/ahmadtabsho/basel-artificialy/blob/ae7140ae2193530187496f58d89e6bbd0d7bf434/outputs/oof_tabpfn.csv
[v14]: https://github.com/ahmadtabsho/basel-artificialy/commit/572b1c6fc50c38ab1548ae864a663a432ceeef13
[v14-report]: https://github.com/ahmadtabsho/basel-artificialy/blob/572b1c6fc50c38ab1548ae864a663a432ceeef13/technical_report.md
[v14-validator]: https://github.com/ahmadtabsho/basel-artificialy/blob/572b1c6fc50c38ab1548ae864a663a432ceeef13/src/validator.py
[vat-prompt]: https://github.com/ahmadtabsho/basel-artificialy/blob/f663d2cd87a7c939137272a11cd675d80a8d4b71/src/apay/vat.py
[hf-job]: https://huggingface.co/jobs/royasalehi66/6b12f32f5f905d98005649a6
