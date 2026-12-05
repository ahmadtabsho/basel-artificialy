# Elsinore accounts payable desk

A live desk for the invoice pipeline, styled after the `feat/ui-showcase` desk: an inbox on the left, the
invoice on the table in the middle, the clerk's checklist on the right and a ledger along the bottom.
Each invoice runs through the real pipeline, step by step:

1. **Scan.** Each page appears and a teal scanner beam sweeps it top to bottom. Word boxes from PP-OCRv6
   (or the PDF text layer) appear as the beam passes, and a decoded Swiss QR-bill is outlined.
2. **Apertus.** The request (system prompt, document text, schema) and its structured JSON response
   appear in *Apertus, structured* as they happen. Every extracted field is then boxed on the page.
3. **Check books.** 19 checks run against the ERP (vendor master, blacklist, paid invoices), the
   arithmetic and the check digits. Fields that hold turn **green**, soft flags **amber**. A field that
   fails turns **red** and its box is magnified on the page with the reason. Hover any box, or click a
   field on the desk, for the value, the checks, the Apertus explanation and the ground truth.
4. **TabPFN.** The invoice's feature row joins the labelled in-context table. The panel shows
   P(not pay) on a scale with the 0.15 / 0.85 routing thresholds, the device and timing, whether TabPFN
   decided, was overridden by a hard rule, or handed the case to Apertus, and the table entry itself.
5. **Decide.** PAY or NOT PAY is stamped on the page, the verdict panel gives the reasons and the route,
   the card in the inbox is updated and the ledger gains a row. Apertus then explains each red or amber
   field in a schema-constrained JSON response. On train invoices, every field and the decision are
   compared with the labels.

**Open sample mail** runs the sample invoices one after another.

**Layout.** Every page has a side rail: Invoices, Review, Dashboard, Vendors, Method & figures, and your name at the bottom.

The invoices page has three views (toggle in the header):
- **Review** (split): the list, the document with its field boxes, and a detail panel. The panel shows the pipeline steps, plus tabs for Summary, Checks, Apertus, Risk and History, and a footer with the workflow actions.
- **Table**: sortable and paginated, with CSV/JSON export.
- **Board**: columns Processing, To review, Approved, Paid, Stopped.

Status tabs (Inbox, To review, Approved, Paid, Stopped, All) carry live counts.

## The workspace: review, correct, pay, prove

Everything processed is kept in `ui/data/desk.sqlite` (git-ignored). The dataset's `elsinore.sqlite` and `outputs/` are never written.

- **Statuses.** After each run the machine's decision becomes a workflow status:
  - *rejected*: a hard rule or high risk;
  - *approved*: straight-through, every check passed and the risk is low;
  - *to review*: Apertus adjudicated, a soft flag was raised, or the amount is above the approval limit.
- **Review.** The *To review* tab (and `/?tab=review`) lists what needs a person. The workflow panel offers Approve, Reject, Mark paid and Reopen. Approving against the machine, or past a hard rule, needs a reason. Every action records who did it (*Your name*, the avatar at the bottom of the rail) and why.
- **Correct a field.** On the desk, *Correct a field* turns the extracted values into inputs. The invoice is then re-checked (audit, TabPFN, decision, explanation) without OCR or re-extraction, and the corrected fields are marked *reviewer*. Corrections stick to the invoice for later runs.
- **Learning from reviews.** Invoices a person approved, rejected or paid join TabPFN's labelled context as extra rows. There is no retraining; it can be switched off on the dashboard.
- **Paid history.** A paid invoice enters the paid history that the "already paid" check reads, so paying it twice is caught. Its own re-check is not affected.
- **Background intake.** Uploading several PDFs, or a ZIP, queues them on the server and reads them one after another. The tab can be closed. One PDF on its own still runs live on the desk.
- **Ledger.** Persistent, with CSV and JSON export (`/api/export/ledger.csv`, `.json`). Click a row to reopen the stored run instantly. *Audit report* opens a printable page with the page boxes, all checks, the fields, TabPFN, the Apertus JSON and the action history.
- **`/dashboard`.**
  - Invoices read and amounts.
  - Straight-through rate.
  - Review backlog.
  - Frauds stopped by rule, with the amounts kept.
  - Open invoices by due date.
  - Median compute.
  - Recent activity.
  - Review rules: the approval limit, whether flags force review, and learning from reviews.
- **`/vendors`.**
  - The vendor master, with search and add (UID and IBAN check digits verified).
  - IBAN changes with **four-eyes approval**: the approver must differ from the requester, and changes can be reverted.
  - The blacklist.
  - Desk changes are merged into what the checks read (`vendors.py` replaces `audit.db()` from `ui/` only). The labelled invoices behind TabPFN are always built from the dataset alone.

`/report` is the results page, styled after the showcase comparison page (a QR-bill slip: receipt part and
payment part). It covers the submission path, the pipeline, the hard rules on the train set, every figure
with its source, and the stack.

## Run

```bash
pip install fastapi uvicorn python-multipart     # on top of the pipeline's requirements.txt
python -m ui.server                              # from the repository root
# open http://127.0.0.1:8765   and   http://127.0.0.1:8765/report   (--host / --port to change)
```

The first start builds the ERP feature table in memory and loads the TabPFN weights (about 15 s on the
GPU). The inbox fills when that is done.

## Two modes, same desk

| | What runs |
|---|---|
| **Replay** (any of the 600 dataset invoices: inbox samples, or type a `doc-…` id) | OCR and extraction come from `cache/ocr` and `cache/extract`, the batch run's own results, paced so the scan can be watched. Audit, TabPFN, routing and the Apertus explanation run for real every time. |
| **Live** (*Upload a PDF*, or drag one onto the invoice) | Everything runs live: PP-OCRv6 page by page (with the Tesseract rescue pass if a mandatory field is empty), Apertus extraction, audit, TabPFN, routing and explanation. A 3-page scan takes about 70 s on this machine. Results are cached under `cache/` as `up-<sha>`. |

Presenter links:
- `/#run=doc-0533b72473e4` runs one invoice.
- `/?open=doc-0533b72473e4` reopens its stored run without running it again.
- `/?ids=doc-a,doc-b` queues several in order.
- `/?auto=1` opens today's mail straight away.

The pace selector (presenter, normal, fast) controls how fast replays play.

## Files

| Path | Purpose |
|---|---|
| `server.py` | FastAPI: desk, report, dashboard, vendors, audit pages; `/api/jobs` and its Server-Sent Events; workspace API (invoices, actions, re-audit, intake queue, exports, dashboard, vendors, blacklist, settings) |
| `store.py` | The workspace in SQLite: invoices and their status, stored runs, actions, settings, intake queue, vendor overlay tables |
| `vendors.py` | Vendor master, IBAN changes (four-eyes), blacklist and paid history as the desk maintains them, merged into the checks |
| `live.py` | Runs the pipeline for one document and emits events; records every Apertus call by wrapping `elsinore.apertus.chat` |
| `pages.py` | Page render (same scale and rotation as the OCR), word boxes, QR position, locating each field's printed value |
| `checks.py` | Audit features → named checks (with a plain-language failure sentence) and a green / amber / red status per field; ground-truth comparison |
| `risk.py` | TabPFN in-context inference for one invoice plus the table entry and context shown on the desk |
| `explain.py` | Apertus per-field explanation (strict JSON schema), with a deterministic fallback |
| `static/` | `base.css` (tokens, rail, controls) and `common.js` (rail, icons, helpers) shared by every page; `index.html`, `styles.css`, `app.js` (invoices: review, table, board); `dashboard.html`, `vendors.html`, `audit.html` with `pages.css`; `report.html` |

The only change to the pipeline is two optional progress hooks on `elsinore.ingest.ingest_pdf`
(`on_page_start`, `on_page`). They don't change its output.

Figures on the report come from `/api/stats`: README results, `outputs/submission.csv`,
`outputs/cv_results.csv` and the in-memory feature table. A number that appears twice comes from the
same source.
