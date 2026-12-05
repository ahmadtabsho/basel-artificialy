# PrismAI accounts payable desk (live demo)

Watch invoices arrive in the inbox and go through the real pipeline one by one: the page is read
(OCR + Swiss QR-bill), Apertus extracts the fields, a bad IBAN or UID is read again, eleven checks
run against the company books, and the invoice is stamped **PAY** or **NOT PAY** with its reasons.

```bash
cd /path/to/repo                 # the exp/final-analysis branch
.venv/bin/python -m demo.app     # then open http://localhost:8765
```

- **Open today's mail** loads nine test invoices: three honest ones, and six that fail different
  rules (blacklisted vendor, IBAN not the vendor's, IBAN check digits, already paid, VAT never
  added, invalid UID). Their OCR and Apertus answers come from the cache, so the demo makes no
  Apertus call and every decision matches the final submission (v11).
- **Upload a PDF** reads a new invoice for real: OCR on this machine, Apertus through the gateway
  in `.env`.
- **Real timings:** each page is scanned live on the GPU (render, QR decode, OCR) and the
  milliseconds are shown; median over 50 test invoices: 469 ms per page, 976 ms per scanned
  invoice, 90 ms for a digital PDF. The decision still uses the cached reading, so it matches v11.
- **Marks on the page:** every word the OCR finds lights up as the scan passes; after the checks,
  each field is boxed where it is printed, green when it passes, red and magnified with its
  reason when a rule fails on it (`demo/scan.py`).
- The speed menu has a slower "Presenter pace" for live demos. A presenter link runs a chosen
  batch by itself: `http://localhost:8765/?ids=doc-0b5cf9cdbd23,doc-04eb38afe645,doc-00429da844c7&pace=0.7&auto=1`.
