# Final test: from new PDFs to a submission in one command

Our best submission (v14, public leaderboard **1.00000**) is exactly this pipeline. When the final
test set arrives:

```bash
cd tacdin                                     # branch exp/final-analysis
.venv/bin/python -m src.final_run \
    --pdfs /path/to/final/pdfs \
    --template /path/to/final/submission.csv \
    --out ../basel-artificialy/submissions/final.csv
```

Then upload `final.csv` on Kaggle. Nothing is ever edited by hand.

## What the command does

1. **Checks** the gateway key (`.env`), the GPU, and that `cache/ocr_latin/train` holds exactly the
   40 OCR files that fix the few-shot prompts. If one check fails it stops and says why.
2. **Stages** the PDFs in `data/final/` (the template's ids and order are kept).
3. **Runs** `src.pipeline --split final --limit 0 --shots 2 --reread-ids --polish`: GPU OCR and
   QR decoding, a second OCR read, Apertus extraction with two worked examples, IBAN/UID re-read,
   the 19 decision rules, and the grounded clean-up.
4. **Retries once** for any invoice that failed (cached work is reused: no repeated Apertus calls).
5. **Validates** every row (JSON against the schema, `pay`/`not_pay`) and writes the CSV in the
   template's order. If anything is still wrong, it writes nothing and points to the log
   `logs/final_run.log`.

## Timing (RTX 4060, measured)

| Step | 200 invoices |
| --- | --- |
| OCR + QR (469 ms per page) | ~3 min |
| Second read | ~3 min |
| Apertus (8 in parallel, ~2.1 s per invoice) | ~7 min |
| Decide + clean-up | seconds |
| **Total** | **~15 min** |

On a company server with 2× H100 running Apertus itself, the same 200 invoices would take an estimated 3–4 minutes
(about 3,000–5,000 invoices an hour). The estimate and how it was made are in the README, under "Speed on a company server".

## Dry runs done (2026-12-04)

- Test set through the command: **byte-identical** to v14 (`md5 34ad42b0...`), 0 Apertus calls.
- 4 labelled PDFs in a fresh split (fresh OCR, live Apertus): score **1.0000**, 23 s.

## If something goes wrong

- *Interrupted*: run the same command again; it continues from the cache.
- *"cache/ocr_latin/train holds N files"*: restore the 40 files (see README, reproducibility trap);
  the full train OCR lives in `cache/ocr_latin/train_full_gpu`.
- *No GPU*: it still works on the CPU, about 15 s per page instead of 0.5 s.
- *Gateway errors*: check `LLM_API_KEY`/`LLM_BASE_URL` in `.env`, then rerun.
