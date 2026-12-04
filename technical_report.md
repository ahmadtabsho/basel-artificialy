# Hack Apertus Basel — Artificialy: Technical Report

**Challenge:** *To Pay, or Not to Pay, that is the question* (Elsinore Research AG Accounts Payable Triage)  
**Model:** Apertus v1.5 (`apertus-v1-5-70b` via Keera Gateway)  
**Evaluation Metric:** $\text{Leaderboard Score} = \text{Extraction Score} \times \text{Balanced Accuracy}$  

---

## 1. Problem & Dataset Overview

The task requires reading incoming PDF vendor invoices for **Elsinore Research AG** (Austrasse 39, 4052 Basel), extracting a structured `InvoiceExtraction` JSON payload, and deciding whether each invoice should be paid (`pay`) or rejected (`not_pay`).

Key dataset characteristics (`kaggle/hackapertus-artificialy`):
- **Training set:** 400 PDFs (`168 pay`, `232 not_pay`) — 42 native digital PDFs (10.5%) and 358 scanned/image-only PDFs (89.5%).
- **Test set:** 200 PDFs — 18 native digital PDFs (9%) and 182 scanned/image-only PDFs (91%); 107 carry Swiss QR-bills (`SPC`) and 31 carry European SEPA EPC QR codes (`BCD`).
- **Master database (`elsinore.sqlite`):** `vendors` (140 rows, partial NULLs), `blacklist` (20 rows), and `paid_invoices` (632 historical payments).
- **Strict scoring constraints (`utils/metric.py`):**
  - String fields are normalized only by lowercasing and collapsing whitespace (`" ".join(str(v).lower().split())`), meaning **diacritics (`ä, ö, ü, ß, à, è, é`) are strictly scored**.
  - Extraction is scored against **what is printed on the invoice**, including intentional clerical typos on valid invoices (e.g., `Zürch`, `Lugnao`), rather than overwriting with database strings.

---

## 2. System Architecture

The pipeline is organized under `src/` with clean separation between document ingestion, retrieval, LLM extraction, deterministic grounding, and accounts-payable validation:

| Module | Responsibility |
| :--- | :--- |
| `src/config.py` | Loads `.env` (`LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY`) and resolves dataset/cache paths. |
| `src/document_reader.py` | Extracts native PDF text via PyMuPDF or runs offline **180 DPI European Latin RapidOCR** (`src/assets/latin_ocr/rec.onnx` + `dict.txt`), decodes Swiss QR-Bills (`SPC`) and SEPA EPC QR codes (`BCD`) via `zxing-cpp`, and falls back to **300 DPI header/footer strip OCR** when no vendor `CHE-` UID is found. |
| `src/cache_ocr.py` | Parallel OCR + QR caching to `cache/ocr_latin/` to avoid re-running OCR across iterations. |
| `src/examples.py` | Zero-OCR pure-NumPy sublinear **TF-IDF (unigram + bigram)** cosine retriever (`ExampleIndex`) over 79 ready digital and cached `train` invoices for 2-shot layout guidance. |
| `src/llm_cache.py` | Thread-safe SHA-256 disk-cached OpenAI client (`cache/llm/`) enforcing `response_format={"type": "json_schema", "strict": True}`. |
| `src/checks.py` | Deterministic checksums (IBAN Mod-97 excluding `RF...`, Swiss QR-IBAN IID `30000..31999`, Swiss UID Mod-11, QRR Mod-10, ISO 11649 `RF` Mod-97), 1-char copy repair, OCR leading-digit repair (`l'356.10` → `1'356.10`), and structural European/Swiss/English `numbers_in` parsing. |
| `src/vendor_dates.py` | `VendorBillingDayFixer` correcting `issued_on` when a vendor with a fixed monthly billing day in `paid_invoices` had an order/delivery date picked instead. |
| `src/extractor.py` | `ApertusExtractor` combining 2-shot TF-IDF prompting, strict-schema self-repair, deterministic grounding (`_repair_and_ground`), QR null-amount invariant, neutral 2nd-pass `verify_amounts`, `%0` VAT handling, and multi-rate / copied-total / missing-subtotal recovery. |
| `src/validator.py` | `InvoiceValidator` implementing 16 deterministic zero-false-positive triage rules. |
| `src/pipeline.py` | Parallel CLI runner (`--split`, `--limit`, `--seed`, `--dpi`, `--ocr-workers`, `--llm-workers`, `--shots`, `--output`). |

---

## 3. Key Technical Improvements & Root-Cause Fixes

1. **European Latin OCR + QR-Bill Decoding (`0.77743` → `0.91196`):**
   - Replaced the default RapidOCR model (which dropped European accents and merged words) with an offline European Latin ONNX recognition model (`src/assets/latin_ocr/rec.onnx` + `dict.txt`) at 180 DPI, plus 300 DPI header/footer strip fallback for small-print UIDs.
   - Added `zxing-cpp` decoding for Swiss QR-Bills (`SPC`, including combined address type `K`) and SEPA EPC QR codes (`BCD`).
   - Added anti-mental-math grounding so computed `subtotal + VAT` totals are rejected if not printed on the invoice.

2. **Strict JSON Schema, Grounding & 16 Deterministic Rules (`0.91196` → `0.94666`):**
   - Enforced `json_schema` (`strict: True`) and removed literal UID examples from `SYSTEM_PROMPT` to prevent placeholder copying.
   - Added `_after_other_label` filtering for `number` (rejecting customer codes, order numbers, and delivery notes) while preserving values sitting under horizontal multi-column invoice headers.
   - Added `VendorBillingDayFixer` (`src/vendor_dates.py`) and `same_amount_paid` duplicate detection against `paid_invoices`.
   - Enforced strict `QRR` (27-digit Mod-10) / `SCOR` (`RF...` Mod-97) reference filtering, preventing French `FR76...` IBANs from being misread as `RF76...` references.
   - Restricted accent restoration from QR/DB strictly to exact `_ascii_compact` letter matches so intentional typos on valid invoices are never overwritten.

3. **2-Shot TF-IDF Layout Retrieval & Katman A Amount/OCR Fixes (Current Branch):**
   - **2-Shot TF-IDF (`src/examples.py`):** Supplies the 2 most structurally similar ground-truth invoices per document without triggering additional OCR.
   - **Structural `numbers_in` & `normalize_ocr_thousands` (`src/checks.py`):** Fixed a regex bug where adjacent numbers separated by double spaces on the same OCR line (e.g., `30'865.50  2'500.11`) were merged into a single invalid token, and fixed OCR `l'356.10` → `1'356.10` thousands misreads.
   - **Multi-Rate, `0%` VAT & Copied-Total Recovery (`src/extractor.py`):**
     - Prevented `0%` VAT lines from reporting their base as tax amount.
     - Recovered `subtotal` from `sum(vat_lines.base)` or unique printed `(subtotal, vat)` pairs on multi-rate invoices, while preserving single-rate net-vs-VAT-base fraud detection.
     - Disentangled LLM copied-total bugs (`subtotal == total` when `total - vat` is printed) from genuine forgotten-VAT frauds (`total - vat` absent from the page).
     - Enforced the QR null-amount invariant (`swiss_qr.amount is None` / `epc_qr.amount is None` → `total = None`), verified across 400/400 `train` PDFs.

---

## 4. Validation & Progression Summary

| Iteration | Kaggle Public LB | Train-40 Validation | Notes |
| :--- | :---: | :---: | :--- |
| Baseline (160 DPI default OCR) | `0.77743` | — | Word-spacing & accent loss, naive VAT |
| 180 DPI Latin OCR + QR + Anti-Mental-Math | `0.91196` | — | Major jump in German/French/Italian accents & QR fields |
| Strict Schema + 16 Rules + `vendor_dates` | `0.94666` | `0.9871` (`cls=1.0000`) | Mod-11 UID, QRR/RF checks, `_after_other_label` |
| **Current Branch (`2-Shot TF-IDF + Katman A`)** | *Pending Upload* | **`0.9958`** (`ext=0.9958`, `cls=1.0000`) | 200/200 valid test predictions (`108 not_pay`, `92 pay`) in `submission.csv` |

---

## 5. Reproducing the Pipeline

```bash
# 1. Configure .env from .env.example (LLM_NAME, LLM_BASE_URL, LLM_API_KEY)
# 2. Validate on 40 train invoices
python -m src.pipeline --split train --limit 40 --seed 999 --llm-workers 8 --shots 2

# 3. Generate 200-invoice test submission.csv
python -m src.pipeline --split test --limit 0 --llm-workers 8 --shots 2 --output submission.csv
```
