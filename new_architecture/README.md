# PrismAI: invoice pipeline with Apertus, PaddleOCR and TabPFN

Accounts-payable automation for the Hack Apertus challenge: 600 vendor invoices (born-digital PDFs, scans,
faxes, phone photos) become structured fields plus a `pay` / `not_pay` decision with its reason and an audit
trail. Every language-model call goes to **Apertus v1.5 (70B)**, hosted at CSCS in Switzerland, through the
Keera gateway. Everything else runs locally.

**Public leaderboard: 1.00000.** Train: 400/400 invoices extracted and decided correctly.

![Apertus-70B runs the pipeline as an agent](deck/v6/assets/agent.gif)

*Recorded agent run: Apertus calls each step as a tool, then refuses an invoice whose IBAN is not the one on file.*

## How it works

```
PDF ─► 1 READ ───────────► 2 EXTRACT ─────────► 3 CHECK THE BOOKS ─► 4 SCORE ────────► 5 DECIDE
       text layer          Apertus-70B:         SQLite: vendors,     TabPFN v2,        veto rule  → not pay
       PP-OCRv6 (RapidOCR) verbatim spans,      blacklist, paid      in context on     evidence + TabPFN agree → not pay
       Swiss QR-bill       JSON schema          invoices; VAT and    400 labelled      misread / drift / disagreement
       Tesseract + zoom    + code fusion        checksum rules       invoices          → Apertus judge, a person confirms
```

Apertus is at the centre in four roles:

1. **Orchestrates.** In agent mode it calls each step as a tool (`ingest_pdf`, `extract_fields`,
   `audit_against_sqlite`, `predict_risk`, `finalize`) and decides when it knows enough.
2. **Reads.** It copies every field word for word under a strict JSON schema. Code keeps a value only if it
   is printed on the page, and does all normalisation (dates, Swiss and EU number formats, IBAN spacing).
3. **Judges.** Every invoice sent to review (a rule against TabPFN, a possible misread, a layout unlike
   training) goes to Apertus with the exact value the reads disagree on.
4. **Explains.** It writes the reason the clerk sees on the desk and the audit log keeps.

### From the data to the rules (EDA)

We read the data before writing a rule. The labels only say pay or not pay, so every one of the 232 refused
training invoices was traced to the first fact that explains it. All 232 are checkable against the ERP or
with arithmetic; none needed judgement. That list became the rules.

![Why the 232 training invoices were refused](deck/report/fig/refusals.svg)

Other findings that shaped the design: 358 of 400 training PDFs are pictures (OCR sets the ceiling); 72 % of
vendor-master fields are empty but every vendor has its Swiss UID, so vendors are matched on UID and IBAN;
typos are planted and must be returned as printed.

### Rules and TabPFN as one decision (`elsinore/decide.py`)

| Tier | Rules | Effect |
|---|---|---|
| Veto | blacklisted UID/IBAN/name, already paid, IBAN of another vendor, IBAN ≠ master | not pay, whatever a model says, but only on a value that was really read |
| Evidence | VAT does not add up, unknown vendor, missing field, bad checksum, decimal shift | not pay if TabPFN agrees; otherwise a person decides |
| Watch | QR amount differs, wrong addressee, credit note | never paid automatically, never refused blind |

The registry is `audit.RULES`. TabPFN v2 scores every invoice from 61 audit facts with the labelled invoices
as context and no training. A **drift check** (`elsinore/ood.py`) makes it "unsure" when 2 or more facts look
unlike anything in training.

### Misread or fraud? The second read (`elsinore/confirm.py`)

When a rule fires on an IBAN, a UID or an amount, the page is read again by Tesseract and by a 5× zoomed band
(local OCR, no extra Apertus call). The QR-bill counts as a read for amounts.

- **confirmed**: the other reads see the same value, so the rule stands (all 11 one-digit-off UIDs in train);
- **contradicted**: another read sees the registered value, or a digit is smeared or cut off, so a person
  decides with the suggested value (`review:misread[...]`);
- **inconclusive**: no read says otherwise, so the rule stands.

![Misread or fraud: three reads of the same line](deck/v6/assets/secondread.gif)

## Results

| Submission | Public score | What changed |
|---|---|---|
| v1 | 0.98426 | first full pipeline run |
| v2 | 0.99884 | OCR orientation fix, 13 field fixes found by the dual-OCR cross-check, 1 decision fix |
| v3 | **1.00000** | IBAN country-prefix fix (one invoice) |

Score = extraction score (weighted per field) × balanced accuracy of `pay` / `not_pay`.

| On the 400 labelled training invoices | Score |
|---|---|
| Extraction (15 fields) | **100 %** (400/400 fully correct) |
| Rules + TabPFN v2, 5-fold CV accuracy / log-loss | **100 % / 0.0010** |
| Same, grouped by vendor (unseen vendors) | **100 % / 0.0008** |
| Replay with second reads and drift check, out of fold | 398 automatic decisions, **0 wrong**, 2 to review |
| Rules + LightGBM baseline | 99.75 % / 0.0063 |

Test set (200 invoices): 92 `pay`, 108 `not_pay`, in `outputs/submission.csv` with per-invoice evidence in
`outputs/audit_trail.jsonl`. `scripts/replay_decisions.py` re-runs the decision step with the second reads and
the drift check: **0 test decisions differ** from the submission.

TabPFN against LightGBM (`scripts/tabpfn_robustness.py`): with 40 labelled invoices TabPFN reaches 92 %
accuracy against 80 %; with 20 % of the fields blanked it decides wrongly on 0.25 % of invoices against 18.6 %,
because it sends 42 % to a person instead of guessing.

## Robustness on invoices it never saw

The challenge invoices are generated, so we built 28 test invoices of a real vendor from the master data and
changed one thing at a time. All 28 decided as expected, 415/420 fields right; TabPFN's P(not pay) is at most
0.006 on every honest one and the drift check finds 0 of 61 features unusual.

![14 of the 28 test invoices: page, fields read, TabPFN, decision](deck/v6/assets/formats.gif)

| Set | What changes | Result |
|---|---|---|
| `robustness/stress` (12) | born-digital, scan, phone photo, upside down, fax; new IBAN, VAT off, UID one digit off, paid twice, blacklisted IBAN; a smudged and a cut-off IBAN | 12/12, 177/180 fields |
| `robustness/realworld` (16) | discount (net, gross, SAP `296.30-`, negative line), shipping, 5-Rappen rounding with and without a line, two VAT rates, VAT included, deposit paid, Skonto, credit note, `Fr. 3'203.--`, many order and delivery numbers, receipt stamp, two pages with `Übertrag` | 16/16, 238/240 fields |

| Born-digital | Phone photo | Fax | Smudged IBAN digit |
|---|---|---|---|
| ![](robustness/stress/rb-steiner-de-digital.png) | ![](robustness/stress/rb-steiner-it-photo.png) | ![](robustness/stress/rb-steiner-de-fax.png) | ![](robustness/stress/rb-steiner-de-smudge.png) |

Real-invoice amount lines are read as **adjustments** (discount, charge, rounding, deposit; Skonto offered in
the terms and page carry-forwards are ignored). Fusion keeps the reading under which the invoice adds up, so a
discount is never mistaken for VAT.

## The review desk (`ui/`)

![The review desk running one invoice live](deck/pitch/assets/live.gif)

`python -m ui.server`, then open http://127.0.0.1:8765. Each invoice runs live: scan, Apertus fields boxed on
the page, the checks (with "confirmed by 2 reads" or "possible misread"), TabPFN with its drift table, the
decision and Apertus's explanation. Review, approve, reject, mark paid, correct a field, vendor master with
four-eyes IBAN changes, dashboard, ledger export. See `ui/README.md`.

## Running

```bash
pip install -r requirements.txt            # + CUDA torch, + the Tesseract binary
# .env:  KEERA_API_KEY=...   KEERA_BASE_URL=https://gateway.keera.ch/api/v1   DATA_DIR=D:/hackapertus-artificialy
python run.py ingest  --workers 6          # OCR, cached in cache/ocr
python run.py extract --workers 10         # Apertus-70B, cached in cache/extract and cache/llm
python scripts/rescue_missing.py           # second OCR engine for documents with empty fields
python scripts/precompute_second_reads.py  # Tesseract + zoom reads for flagged scans (second-read check)
python run.py eval-extract                 # field accuracy against train.csv
python run.py cv                           # TabPFN vs LightGBM, stratified and vendor-grouped CV
python run.py predict --adjudicate         # outputs/submission.csv + outputs/audit_trail.jsonl
python run.py agent --doc doc-0533b72473e4 # one invoice with Apertus as the agent
```

Checks after any rule or fusion change:

```bash
for t in tests/test_*.py; do python $t; done          # unit tests (also run under pytest)
python scripts/realworld_check.py                       # 600 cached invoices: no extraction or rule may change
python scripts/replay_decisions.py                      # decisions vs the submission, no LLM calls
python scripts/robustness_check.py robustness/stress    # full pipeline on the stress set
python scripts/robustness_check.py robustness/realworld # and on the real-invoice patterns
python scripts/drift_report.py                          # rule and TabPFN drift per period and vendor
```

All Apertus responses are cached by request hash, so reruns give the same answer and cost nothing.

## Files

| Path | Purpose |
|---|---|
| `run.py` | CLI: ingest, extract, eval-extract, cv, predict, agent |
| `elsinore/ingest.py` | text layer, PP-OCRv6, Tesseract, zoomed OCR, QR-bill detection |
| `elsinore/extract.py` | Apertus span extraction, deterministic fusion, adjustments, repair rules |
| `elsinore/audit.py` | SQLite audit, features, rule registry `RULES` |
| `elsinore/confirm.py` | second-read confirmation of fired rules |
| `elsinore/decide.py` | rules + TabPFN routing (veto, evidence, watch, misread, drift) |
| `elsinore/ood.py` | drift check: when TabPFN should say "unsure" |
| `elsinore/classify.py` | TabPFN v2 and the LightGBM baseline, cross-validation |
| `elsinore/orchestrator.py` | batch routing, Apertus judge, agent mode |
| `elsinore/taxid.py` | EU VAT IDs and reverse charge |
| `elsinore/normalize.py` | amount, date, IBAN and UID parsers |
| `elsinore/qrbill.py`, `apertus.py`, `models.py`, `evaluate.py`, `config.py` | QR-bill parser, cached Keera client, schemas, evaluation, settings |
| `ui/` | the review desk (FastAPI + server-sent events) |
| `scripts/make_stress_pdfs.py`, `make_realworld_pdfs.py`, `make_robustness_pdfs.py` | the robustness test invoices |
| `scripts/robustness_check.py`, `realworld_check.py`, `replay_decisions.py`, `drift_report.py` | checks listed above |
| `scripts/crosscheck.py`, `reocr_nocls.py`, `rescue_missing.py`, `precompute_second_reads.py` | extra OCR passes |
| `scripts/tabpfn_robustness.py`, `tabpfn_smoke.py`, `sample_eval.py` | TabPFN study, GPU smoke test, tuning loop |
| `tests/` | unit tests: decisions, second reads, real-invoice amounts, VAT, tax IDs |
| `deck/v6/build_v6_gifs.py` | the GIFs in this README, drawn from real pipeline output |
| `deck/` | pitch, technical report, brand assets |

Not committed: `.env` (API key), `cache/` (OCR, LLM and extraction caches), `ui/data/` (desk workspace),
generated slide files (`*.pptx`, deck PDFs).
