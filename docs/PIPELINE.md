# To Pay, or Not to Pay: pipeline, status and action plan

Hack Apertus Basel · team PrismAI · Artificialy challenge · updated **Fri 2026-12-04 ~18:00** · deadline **Sat 2026-12-05 14:30 (sprintd)**

Sources: `best_till_now` (Track B: `working.md`, `experiments/log.jsonl`) · `feat/v5-vat-recheck-dates` (Track A: `experiments/LOG.md`, `log.csv`) · Ahmad's report "What we built, what worked, what didn't" · tracking report https://claude.ai/artifact/545QKGg2etxppBgcqSbQiW.
Morning plan (PLAN.md) and storyline / deck flow (STORY.md) are kept in Yunie's notes, not in this repo.

---

## TL;DR

| | |
|---|---|
| **Best score** | **0.95035** Kaggle public, Track B (`best_till_now`, Vinkas7). Track A's best is 0.925 (v5, Ahmad). |
| **What we submit** | **Track B.** Higher score, and its own estimate (0.946) predicted the board within 0.004. Track A's estimates overshot by 0.026–0.027. |
| **Thesis** | *Apertus reads. Code decides. Every "no" comes with a reason.* |
| **What's left** | 13 wrong decisions on train (Track B), 4 ideas from Track A to port, repo still private, technical report empty, deck / video not started. |
| **Rule for tonight** | Change Track B only if its **5-fold estimate rises and no new good invoice is refused**. One public decision ≈ 0.01, so the public score alone can't tell us. |

---

## 1. How we got here

### 1.1 Score per Kaggle submission

```mermaid
xychart-beta
  title "Kaggle public score, in submission order"
  x-axis ["S0 team", "S1 A v1", "S2 A v2", "S3 A v3", "S4 A v4", "B best", "S5 A v5"]
  y-axis "public score" 0.75 --> 0.96
  bar [0.777, 0.886, 0.908, 0.905, 0.922, 0.950, 0.925]
```

### 1.2 Timeline, 4 December

```mermaid
timeline
  title Friday 4 December
  11:49 : Track B oracle - rules + classifiers on true fields, BA 0.970
  13:08-13:27 : Track A dev loop E1 to E5 - 0.346 to 0.964 on 44 invoices
  before 14:49 : S0 first submission - public 0.777
  14:49 : S1 Track A v1 - public 0.886
  14:58-15:09 : Track B first full runs - train 0.913 to 0.946
  15:09 : D5 VAT-block check (Yunie) - 13 of 13 hidden frauds, 1 of 60 good refused
  15:30 : S2 Track A v2 total grounding - public 0.908
  15:50 : S3 Track A v3 VAT block + 300-dpi re-read - public 0.905 (3 bugs)
  16:05 : S4 Track A v4 VAT fixes - public 0.922
  16:31 : Track B best_till_now - public 0.95035
  16:38 : S5 Track A v5 billing-day dates - public 0.925
```

### 1.3 Every measured step

| Time | Track | Step | Measured on | Score |
|---|---|---|---|---|
| 11:49 | B | rules + classifiers on true fields (oracle ceiling) | train, 5-fold | BA 0.970 |
| 13:08 | A | E1 PDF text layer only | dev 44 | 0.346 |
| 13:15 | A | E2 Docling OCR | dev 44 | 0.488 |
| 13:23 | A | E3 keep footers, no example UID in prompt | dev 44 | 0.850 |
| 13:27 | A | E5 clean-up + 300-dpi footer OCR | dev 44 | 0.964 |
| — | team | **S0** first submission | public | **0.777** |
| 14:49 | A | **S1** v1 pipeline | held-out 356 / public | 0.870 / **0.886** |
| 14:58 | B | first full run, text in pictures kept | train 400 | 0.913 |
| 15:07 | B | drop values not printed; classifier fitted on real readings | train 400 | 0.943 |
| 15:09 | B | `reference_invalid` demoted to classifier input | train 400 | 0.946 |
| 15:09 | Yunie | D5 VAT-block check | D5 samples | 13/13 caught, 1/60 good refused |
| 15:30 | A | **S2** v2 total grounding + due-date terms | held-out / public | 0.897 / **0.908** |
| — | A | F6 invoice-number clean-up | held-out | 0.909 |
| — | A | F7 VAT block + 300-dpi second read | held-out | 0.945 |
| 15:50 | A | **S3** v3 (= F7) | public | **0.905** |
| 16:05 | A | **S4** v4 VAT fixes (multi-rate, any reading, printed net) | held-out / public | 0.948 / **0.922** |
| 16:31 | B | **best_till_now** (+ amounts re-read) | train 5-fold / public | 0.946 / **0.95035** |
| 16:38 | A | **S5** v5 vendor billing-day dates + VAT read fallback | held-out / public | 0.952 / **0.925** |

---

## 2. The pipeline we submit (Track B, `invoice_triage`)

```mermaid
flowchart TD
  PDF[invoice.pdf] --> OCR["OCR: Docling + RapidOCR, GPU<br/>headers, footers, text in pictures<br/><i>tools/document.py</i>"]
  PDF --> QR["QR-bill: 216 dpi + zxing<br/>exact IBAN, amount, reference<br/><i>tools/qr.py</i>"]
  OCR --> EX["Extraction: Apertus-70B<br/>strict JSON schema + VAT extras<br/>2 most similar train invoices as layout examples<br/><i>tools/extract.py, examples.py</i>"]
  QR --> EX
  EX --> RL["Repair loop: Apertus-70B<br/>invalid values sent back, at most 2x<br/>every call cached by SHA-256<br/><i>llm.py</i>"]
  RL --> RP["Repairs: code<br/>check-digit mending · drop values not printed<br/>re-read amounts if net + VAT ≠ total<br/><i>pipeline.py, checks.py</i>"]
  RP --> FL["Flags vs company DB: code<br/>True / False / unknown + evidence<br/><i>features.py, db.py</i>"]
  FL --> DE{"Decision: code<br/>hard rules → not_pay<br/>else TabPFN v2 on flags (5-fold)<br/><i>decide.py</i>"}
  DE --> OUT["submission.csv + audit.jsonl<br/>every flag, rule hit and who decided"]

  classDef model fill:#ede7fb,stroke:#7c5cd6,color:#222;
  classDef code fill:#eef3ee,stroke:#5c8a5c,color:#222;
  class EX,RL model;
  class OCR,QR,RP,FL,DE,OUT code;
```

Purple = Apertus reads. Green = code. **Apertus never decides.**

**Flags** (each True / False / unknown, with an evidence sentence):

| Group | Flags |
|---|---|
| Vendor identity | `vendor_unknown` · `uid_invalid` · `blacklisted` |
| Bank details | `iban_invalid` · `iban_not_registered` · `iban_country_differs` · `qrr_without_qr_iban` · `qr_iban_without_qrr` · `reference_invalid` (classifier input only) |
| Already paid | `duplicate_paid` · `same_amount_and_date_paid` · `same_amount_paid` · `duplicate_in_batch` |
| Amounts and VAT | `amounts_missing` · `vat_ratio_implausible` · `vat_sum_mismatch` · `vat_rate_mismatch` · `line_items_mismatch` |
| Invoice form | `number_missing` · `due_before_issue` |
| Numeric features | name similarity · amount vs vendor history · payment count · term days |

---

## 3. Track A vs Track B

Same thesis, same OCR and model, built in parallel. **They differ in how they guard the reading and how they decide.**

```mermaid
flowchart LR
  subgraph A["Track A · apay · Ahmad · best public 0.925"]
    direction TB
    A1[OCR + QR] --> A2[Apertus-70B extraction] --> A3["Guards built from train errors<br/>total / number grounding<br/>VAT block + 300-dpi second read<br/>vendor billing-day dates"] --> A4[Hard rules only]
  end
  subgraph B["Track B · invoice_triage · Vinkas7 · best public 0.95035"]
    direction TB
    B1["OCR + QR<br/>+ text in pictures"] --> B2["Apertus-70B extraction<br/>+ layout examples + repair loop"] --> B3["Generic guards<br/>every value must be printed<br/>check-digit mending<br/>amounts re-read"] --> B4["Hard rules,<br/>then TabPFN v2 (5-fold)"]
  end
```

| | Track A: `apay` (Ahmad) | Track B: `invoice_triage` (Vinkas7) |
|---|---|---|
| Latest branch | `feat/v5-vat-recheck-dates` @ 14459cd | **`best_till_now` @ 6dec6c3** |
| Best public | 0.925 (S5) | **0.95035** |
| Own estimate | 0.952 (held-out 356) | 0.946 (all 400, decisions 5-fold) |
| **Estimate → public** | **−0.027** (S4: −0.026) | **+0.004** |
| Extraction | Apertus-70B, JSON schema, QR facts | + 2 nearest train invoices as layout examples, + repair loop (≤ 2×) |
| Guards | specific: total / number grounding, number clean-up rules, billing-day dates | generic: every value must be printed (digits), check-digit mending, QR accents |
| VAT | separate VAT-block read, D5-style "any reading adds up", 300-dpi second read before refusing | VAT lines in extras; amounts re-read when net + VAT ≠ total |
| Decision | hard rules only, each named in a `reasons` column | hard rules, then a classifier on flags |
| Audit | `reasons` column | `audit.jsonl`: every flag with evidence, rule hits, who decided |
| Remaining wrong on train | 13 (v3: 4 good refused, 9 frauds paid) | 13 (8 good refused, 5 frauds paid) |

**Why B wins:** A's guards were designed by looking at train errors, so its held-out number is no longer untouched (Ahmad's own caveat in LOG.md). B's guards are generic, and its classifier is scored with 5-fold cross-validation, so its estimate held up on the board.

**Why A still matters:** its VAT handling, second read and billing-day dates target exactly the errors B still makes (§5).

---

## 4. What we learned

| # | Finding | Evidence |
|---|---|---|
| 1 | **Reading is the bottleneck, not rules.** With perfect reading, simple rules already reach balanced accuracy 0.97. | Oracle, both tracks |
| 2 | **The QR-bill is ground truth** for IBAN, name, address, currency, reference. | 235/235 exact on train |
| 3 | **OCR text beats vision.** Apertus reading the image invented a 7.7 % VAT rate (truth 8.1 %). | VAT experiment |
| 4 | **The answers hide in footers and pictures.** Keeping them moved dev 0.488 → 0.850 (A); B keeps text in pictures. | E2 → E3 |
| 5 | **The model computes when it should copy.** It added up totals and subtotals that aren't printed, so both tracks drop any value that isn't printed. | A F3 +0.027; B 0.913 → 0.943 |
| 6 | **Typos are not fraud.** A vendor-name check refuses 30 good invoices. | Oracle test |
| 7 | **13 frauds hide in the VAT block.** Every field reads right; the VAT simply doesn't add up. A naive check refuses good invoices; "does any reading add up" plus a re-read before refusing does not. | D5: 4/47 → 0/47 good refused |
| 8 | **The company DB repairs reading.** 48 vendors always bill on the same day of the month, which corrects misread issue dates. | A F9: issued_on 0.895 → 0.922 |
| 9 | **Size matters.** Apertus-8B scores 0.658 where 70B scores 0.89. | A F5 |
| 10 | **An honest estimate beats a high one.** Guards tuned on train errors overshoot the board by ~0.027; 5-fold CV landed within 0.004. | S4, S5 vs B |
| 11 | **One public decision ≈ 0.01.** Differences under ~0.01 between submissions are noise. | A's S3 post-mortem |

Rejected, with evidence: vendor-name match (30 good refused) · EUR from Swiss vendor (14) · zero VAT for Swiss vendors (3) · line-item rules (12) · "Invoice no." label rule (−10 net) · VAT = rate × base per line (16) · address differs from DB (6/17) · amount > 10× vendor max (2) · stricter prompt v2 (−0.005) · Apertus-8B (0.658) · vision input (invented VAT rate) · replace misread VAT by rate × base (would clear 6 frauds) · shifting the due date with the billing day (−0.005) · threshold tuning (fits noise).

---

## 5. Issues left

### 5.1 Track B's 13 wrong decisions on train

| Direction | Cause | Count | Fix candidate (from Track A) |
|---|---|---:|---|
| Good invoice refused | IBAN unreadable by OCR | 3 | **P1** 300-dpi second read |
| Good invoice refused | UID unreadable by OCR | 2 | **P1** 300-dpi second read |
| Good invoice refused | net / VAT misread | 3 | **P2** any reading adds up |
| Fraud paid | wrong printed number taken as invoice number | 2 | **P4** number clean-up (A F6) |
| Fraud paid | VAT base read as net | 2 | P2, A's F10 single-rate rule |
| Fraud paid | total read where none is printed | 1 | — |

### 5.2 Project issues

| Issue | Why it matters | Severity |
|---|---|---|
| Team repo is **private** | Submission requires a public repo | 🔴 blocker |
| `technical_report.md` is an empty template | ≤ 6-page report is a scored deliverable | 🔴 blocker |
| Deck, 2-min video not made | Scored deliverables; flow and script ready in STORY.md | 🟠 high |
| Two codebases, no merged `main` | Judges need one runnable pipeline and README | 🟠 high |
| Public board = half the test set | Final ranking uses the other half; chasing public scores overfits | 🟠 high |
| "Apertus gives the answers" vs QR / OCR helpers | Unconfirmed with organisers; our position: Apertus reads every field QR doesn't cover, code decides | 🟡 medium |
| Track A estimates overshoot | Can't use A's held-out numbers to choose what to submit | 🟡 medium |

---

## 6. Action plan

### 6.1 Ports from Track A into Track B, ranked

| # | Port | Targets in B | Evidence in A | Needs new OCR? |
|---|---|---|---|---|
| **P1** | 300-dpi second read before refusing on an IBAN / UID flag (act only if both reads agree) | 5 of 8 good refused | F6 → F7 +0.036 held-out (with VAT block) | yes |
| **P2** | "Any reading adds up" for `vat_sum_mismatch`: {printed net, each base} × {VAT total, Σ VAT, each VAT amount} | 3 good refused | D5 4/47 → 0/47; A v4 | no |
| **P3** | Vendor billing-day date repair | issued_on field (weight 1), no decisions | F9 issued_on 0.895 → 0.922 | no |
| **P4** | Invoice-number clean-up (last token, glued labels, letter-start → null) | 2 frauds paid | F6 number 0.968 → 0.990, 4 fixed / 0 broken | no |

P2–P4 can be measured in seconds on B's audit log: `python -m invoice_triage.evaluate --audit runs/train.audit.jsonl`.
**Gate for every port:** keep it only if B's 5-fold estimate rises **and** no new good invoice is refused.

### 6.2 Schedule

```mermaid
gantt
  title Road to 14:30 Saturday
  dateFormat YYYY-MM-DD HH:mm
  axisFormat %a %H:%M
  section Pipeline (Track B)
  P2 + P4 on audit log (no OCR)          :p2, 2026-12-04 18:30, 90m
  P3 billing-day dates                   :p3, after p2, 60m
  P1 300-dpi second read (new OCR)       :p1, 2026-12-04 19:00, 180m
  Full train 5-fold + one test submission :s6, after p1, 60m
  Freeze config, final run, final pick   :crit, fz, 2026-12-05 09:00, 120m
  section Repo
  Merge best_till_now into main, README   :r1, 2026-12-04 19:00, 90m
  Make repo public                        :crit, r2, 2026-12-05 11:00, 15m
  section Story
  Deck draft from STORY.md               :d1, 2026-12-04 18:30, 180m
  Technical report (fill template)       :t1, 2026-12-05 08:00, 240m
  2-min video, invoice 00076             :v1, 2026-12-05 11:00, 120m
  Submit on sprintd                       :milestone, crit, 2026-12-05 14:30, 0m
```

| When | Step | Proposed owner | Done when |
|---|---|---|---|
| Fri 18:30–20:00 | P2 + P4 measured on `train.audit.jsonl` | Vinkas7 | 5-fold estimate vs 0.946, good invoices refused counted |
| Fri 19:00–22:00 | P1 second read on flagged IBAN / UID invoices only | Ahmad (built it in A) | same gate |
| Fri ~22:00 | One test submission with the ports that passed the gate | Vinkas7 | public score logged next to its 5-fold estimate |
| Fri evening | Merge `best_till_now` into `main`; README run instructions; delete `feat/vat-check` | Vinkas7 + Ahmad | `uv run …` reproduces `submission.csv` from cache |
| Fri evening | Deck draft (10 slides), architecture figure from §2 | Yunie | flow reviewed by team |
| Sat by 11:00 | Freeze, final test run; **pick the final submission by 5-fold estimate, not public score** | Vinkas7 | final CSV + audit log committed |
| Sat 08:00–12:00 | `technical_report.md`: §1–§4 of this file are the skeleton | Yunie + all | ≤ 6 pages, PDF |
| Sat 11:00 | Make repo public | Ahmad (owner) | link opens logged out |
| Sat 11:00–13:00 | 2-min video: invoice 00076, the "no" with its reason | Yunie | uploaded, link works |
| Sat 14:30 | sprintd: repo URL, report PDF, video URL, deck | all | submitted |

---

## Appendix A. Track A reference (`apay`)

### A.1 Decision rules (`src/apay/decide.py`)

Any rule fires → `not_pay`, with the reason written out. Each checked to fire on 0 of 168 good train invoices with perfect reading.

| # | Refuse when | Checked against |
|---|---|---|
| 1 | Missing invoice number, total, vendor UID or IBAN | invoice |
| 2 | IBAN fails mod-97 · Swiss UID fails mod-11 | checksums |
| 3 | UID, IBAN or name on the blacklist | `blacklist` |
| 4 | Unknown vendor · IBAN ≠ IBAN on file · UID ≠ owner of that IBAN · already paid (same number or amount) | `vendors`, `paid_invoices` |
| 5 | total / subtotal outside [1, 1.10] | arithmetic |
| 6 | QR amount ≠ printed total | QR-bill |
| 7 | D5: no reading of the printed VAT block adds up to the printed total | `vat.py` |

### A.2 D5, the VAT-block check (Yunie, `feat/vat-check-v2`, ideas merged into A v4)

1. Apertus reads only the totals section of the OCR text, in its own cached call.
2. Any amount printed nowhere is dropped (the model computed it).
3. Total to match = QR amount, else the main extraction's grounded total.
4. Refuse only if no combination of {printed subtotal, each base} and {VAT total, Σ VAT, each non-zero VAT amount} equals the total (± 0.06). Column swaps in flat OCR text become harmless.
5. Too little readable → silent. A false refusal costs as much as a miss.

| Version | Tuning: caught (of 13) · good refused (of 47) | Held-out good refused (of 60) |
|---|---|---|
| D5a naive arithmetic | 11 · 4 | — |
| D5c any reading adds up | 13 · 0 | 1 |
| **D5e + grounding + `numbers_in` fixes** | **13 · 0** | **1** |

The one false refusal (doc-cbc2b69c6550) is a misread total in the main extraction, not the rule.

### A.3 Where the points are

| Weight | Fields | Source |
|---|---|---|
| 3 | IBAN, currency, issuer name, reference | QR-bill when it decodes (59 %, exact), else Apertus |
| 3 | total | Apertus, grounded (dropped if not printed) |
| 3 | invoice number | Apertus + number clean-up |
| 2 | issuer address | QR-bill, else Apertus + street / house-number split |
| 2 | issuer UID | pattern search in OCR text first (300-dpi footer OCR if missing), model fallback |
| 2 | due date | Apertus; else issue date + payment terms |
| 1 | issue date, subtotal | Apertus; issue date repaired by vendor billing day (v5) |

Weakest fields on held-out (A v3): issued_on 0.885 (→ 0.922 with F9), due_on 0.935, subtotal 0.958.

### A.4 Code map

| File | Owner | Role |
|---|---|---|
| `src/apay/{pipeline,extract,normalize,decide,qrbill,documents,llm,config,evaluate}.py`, `ocr/` | Ahmad | core |
| `src/apay/recheck.py`, `vendor_dates.py` | Ahmad | 300-dpi second read, billing-day dates (v5) |
| `src/apay/vat.py`, `scripts/eval_vat.py`, RapidOCR backend, `numbers_in` fixes, `tests/vat_test.py`, `tests/normalize_test.py` | Yunie | D5, local CPU backend, 14 unit tests |
| `src/invoice_analysis/` (`data-analysis`) | Roya | independent oracle rule baseline |

## Appendix B. Branches

| Branch | Status |
|---|---|
| `best_till_now` | **submission base**, Track B, 0.95035 |
| `feat/v5-vat-recheck-dates` | Track A v5 (0.925): source for ports P1–P4 |
| `feat/pipeline-v1`, `v2-public-0.908` | Track A up to v2 |
| `feat/vat-check-v2` | D5 + `numbers_in` fixes on A v2; merged into A v4 by Ahmad |
| `feat/vat-check` | outdated → delete |
| `data-analysis` | Roya's oracle baseline (cross-check) |

## Appendix C. Environment

| Where | What |
|---|---|
| HF Space (Ahmad) | GPU Docling OCR; private bucket `/data` holds full cache and `.env` |
| Kaggle notebook (Vinkas7) | Track B end to end |
| Laptop (Yunie) | `uv sync`, `.env` with Keera key, RapidOCR CPU backend (~5 s/page), cache for 120 train invoices |
| Keera gateway | `https://gateway.keera.ch/api/v1`: `apertus-v1-5-70b`, `-8b`, `-thinking` |
