"""apay: read vendor invoices and decide whether to pay them, with Apertus.

Stages (each one caches its output under `artifacts/`, so a rerun is cheap and reproducible):

    1. documents  PDF  -> page images + text layer
    2. qrbill     page images -> Swiss QR-bill payload (exact IBAN, reference, amount, issuer)
    3. ocr        page images -> page text (pluggable backend: text layer, docling, ...)
    4. extract    text (+ QR facts) -> InvoiceExtraction, via Apertus
    5. decide     extraction + company DB -> pay / not_pay, deterministic rules
"""
