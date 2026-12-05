# Reading guide: what PrismAI does, technically, and where to read it

Read the files in this order. Each step says what you will understand after it and roughly how long it takes.
Paths are in this repo (branch `exp/final-analysis`) unless marked otherwise.

## 1. The problem and the score (15 min)

| Read | You learn |
| --- | --- |
| `challenge_description.md` | The task: 600 invoice PDFs (400 labelled train, 200 test). Read every field exactly as printed, then decide `pay` or `not_pay` against the company's books. |
| `utils/metric.py` | The score is **extraction × balanced accuracy**. The extraction weights are: IBAN, total, currency, reference, name and number 3; due date, UID, issue date, subtotal and address 2. So one wrong decision costs about 0.01, and one wrong field about 0.0008 on the public half. |
| `data/elsinore.sqlite` (open with `sqlite3`) | The company's books: 140 vendors, 20 blacklist entries, 632 paid invoices. Train labels: 232 `not_pay`, 168 `pay`. |

## 2. The whole system in four pages (20 min)

| Read | You learn |
| --- | --- |
| `PrismAI_Report.pdf` (or `technical_report.md`) | The pipeline, every rule with the train fields it fixed and broke, the results table from 0.777 to **1.00000**, and the error analysis. |
| `README.md`, section "PrismAI" | The stages with their code, the results table, and the exact commands. |

## 3. The pipeline, stage by stage (1–2 h, in code order)

| Stage | File | What to look for |
| --- | --- | --- |
| Orchestration | `src/pipeline.py` | One command for train and test: the flags `--shots 2 --reread-ids --polish`, the order of the stages, and train scoring. |
| Read the page | `src/document_reader.py` | Digital PDFs use their text layer. Scans go through RapidOCR with the Latin model on the GPU, so umlauts and ß survive. Swiss QR-bills are decoded with zxing. |
| Second read | `src/second_read.py` | A grey, auto-contrast, sharpened re-read at 180 dpi. It recovers lines printed in light ink that the first read skipped (v13). |
| Examples for Apertus | `src/examples.py` | TF-IDF picks the two most similar train invoices as worked examples (2-shot). **Trap:** the result depends on exactly which 40 train OCR files are cached. |
| Apertus | `src/extractor.py`, `src/llm_cache.py` | The prompt, the strict JSON schema, "copy what is printed, never compute", and the cache keyed by the request's SHA-256, which makes every run reproducible. |
| IBAN/UID re-read | `src/id_reread.py` | An IBAN or UID that fails its check digits is read again from a sharper page. The new value is taken only if it passes. |
| Checks | `src/checks.py` | IBAN mod-97, Swiss UID check digit, VAT arithmetic, QR-bill consistency. |
| Decision | `src/validator.py` | The 19 `not_pay` rules: unknown or blacklisted vendor, IBAN or UID not the vendor's, duplicate number or amount, missing fields, VAT sum, due before issue… Any one of them refuses the invoice, with its reason. |
| Clean-up (fields only) | `src/polish.py`, `src/issue_date.py`, `src/vendor_dates.py` | Runs **after** the decision, so it never changes a decision. It replaces a value only with one that is printed on the page: labelled issue dates, column tables, the vendor's billing day, the number from the QR message, due date = issue date + printed term, and the subtotal confirmed by a VAT rate (v14). |
| Final test set | `src/final_run.py`, `FINAL_RUN.md` | One command from new PDFs to a validated CSV. |

## 4. How we decided what to keep (30 min)

| Read | You learn |
| --- | --- |
| `ANALYSIS_final.md` | The error analysis behind v10–v11, and the rules we tried and refused because they broke more train fields than they fixed. |
| `../basel-artificialy/submissions/v11…v14_*.diff.md` | Every field each submission changed, the evidence on the page, and the train result (fixed/broken) of each rule. |
| `git log --oneline exp/final-analysis` | The history in small steps; each commit message states its train and test effect. |

The rule we followed throughout: no test value or decision is ever set by hand. A rule is kept only if it is general,
runs on all 400 train invoices with nothing broken, and Apertus still produces the answers.

## 5. The demo and the pitch (optional, 20 min)

| Read | You learn |
| --- | --- |
| `demo/README.md`, `demo/app.py`, `demo/scan.py` | The live desk: real GPU scan time, fields located on the page, green and red marks, server-sent events. |
| `showcase/` on branch `feat/ui-showcase` | The pitch deck, the comparison page, and the video with its storyboard (`showcase/video/STORYBOARD.md`). |

## Key numbers to remember

| Item | Figure |
| --- | --- |
| Public score, final (v14) | **1.00000**, every decision and field right on the public half (tied for first) |
| Train, all 400 invoices | 0.9891: extraction 0.9985, balanced accuracy 0.9906 (3 bad paid, 1 good refused) |
| Speed | OCR 469 ms per page; Apertus about 2.1 s per invoice, 8 in parallel; checking all 200 takes about 1 s; the whole final run takes about 15 min |
| Reproducibility | The best file rebuilds byte for byte from the cache with 0 Apertus calls |
