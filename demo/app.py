"""PrismAI accounts-payable desk: watch invoices arrive, get read, checked and decided.

Runs the real pipeline (src/) one invoice at a time and streams each stage to the browser:
read (OCR + QR-bill), extract (Apertus), re-read IDs, check against the books, decide, clean up.

    .venv/bin/python -m demo.app            # then open http://localhost:8765

The demo batch is test invoices from the final run: OCR and Apertus answers come from the cache,
so the demo makes no Apertus call and shows exactly what the submission decided. A PDF you upload
is read for real: OCR on this machine, Apertus through the gateway in .env.
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pymupdf

from src import checks
from src.cache_ocr import get_or_read_doc
from src.config import load_settings
from src.examples import ExampleIndex
from src.extractor import ApertusExtractor, build_db_accent_lookup
from src.id_reread import reread_ids
from src.llm_cache import CachedApertusClient
from src.pipeline import _get_or_read_footer_ocr
from src.polish import Register, polish, train_dates, train_references
from src.validator import InvoiceValidator
from src.vendor_dates import VendorBillingDayFixer

from demo.scan import RULE_FIELDS, locate, scan, warm_up

HERE = Path(__file__).resolve().parent
PORT = 8765

# Honest invoices and fraud caught by different rules, interleaved.
DEMO_BATCH = [
    "doc-0b5cf9cdbd23",  # pay
    "doc-06f217fb0498",  # blacklisted vendor
    "doc-06c726884981",  # pay
    "doc-0f4b0132c7d3",  # IBAN not registered for the vendor
    "doc-00429da844c7",  # IBAN check digits invalid
    "doc-14c7344968ad",  # pay
    "doc-1ab20fe682f6",  # number already paid
    "doc-13a59dfdc03f",  # VAT not added to the total
    "doc-04eb38afe645",  # invalid UID, unknown vendor
]

# Every rule of src/validator.py, grouped the way an accountant would check them.
CHECKS = [
    ("fields", "All required fields printed", ["missing_fields"]),
    ("iban", "IBAN check digits valid", ["iban_invalid"]),
    ("uid", "Vendor UID check digits valid", ["uid_invalid"]),
    ("vendor", "Vendor in the register", ["vendor_unknown"]),
    ("blacklist", "Vendor not blacklisted", ["blacklisted"]),
    ("owner", "IBAN belongs to this vendor", ["iban_not_registered", "iban_country_differs",
                                              "uid_differs_from_iban_owner"]),
    ("vat", "Subtotal + VAT = total", ["vat_sum_mismatch", "vat_not_added", "vat_ratio_implausible"]),
    ("qr", "QR-bill matches the invoice", ["qr_amount_mismatch", "qr_iban_without_qrr",
                                          "qrr_without_qr_iban"]),
    ("duplicate", "Not paid before", ["duplicate_paid_number", "duplicate_in_batch", "same_amount_paid"]),
    ("dates", "Due date after issue date", ["due_before_issued"]),
    ("amount", "Total is positive", ["non_positive_total"]),
]

PLAIN = {
    "missing_fields": "A required field is not printed: {detail}",
    "iban_invalid": "The IBAN fails its check digits: a digit was changed",
    "uid_invalid": "The vendor UID fails its check digits",
    "vendor_unknown": "This vendor is not in the company register",
    "blacklisted": "The vendor is blacklisted ({detail})",
    "iban_not_registered": "This IBAN is not the one registered for the vendor: payment redirection",
    "iban_country_differs": "The IBAN is from another country than the vendor's",
    "uid_differs_from_iban_owner": "The IBAN belongs to a different vendor",
    "vat_sum_mismatch": "Subtotal + VAT does not give the printed total",
    "vat_not_added": "The VAT was never added: the total equals the subtotal",
    "vat_ratio_implausible": "The VAT is not a plausible rate of the subtotal",
    "qr_amount_mismatch": "The QR-bill amount differs from the printed total",
    "qr_iban_without_qrr": "A QR-IBAN is used without a QR reference",
    "qrr_without_qr_iban": "A QR reference is used without a QR-IBAN",
    "duplicate_paid_number": "This invoice number was already paid",
    "duplicate_in_batch": "The same invoice appears twice in this batch",
    "same_amount_paid": "The same amount was already paid to this vendor",
    "due_before_issued": "The due date is before the issue date",
    "non_positive_total": "The total is zero or negative",
}


def plain(reason: str) -> str:
    key, _, detail = reason.partition(":")
    return PLAIN.get(key, reason).format(detail=detail.replace("_", " ")) if key in PLAIN else reason


class Desk:
    """The pipeline objects, built once."""

    def __init__(self) -> None:
        s = self.settings = load_settings()
        self.llm_dir = s.repo_root / "cache" / "llm"
        client = CachedApertusClient(base_url=s.llm_base_url, api_key=s.llm_api_key,
                                     model=s.llm_name, cache_dir=self.llm_dir)
        self.examples = ExampleIndex(s.data_dir, s.cache_dir)
        self.extractor = ApertusExtractor(client=client, accent_lookup=build_db_accent_lookup(s.db_path),
                                          date_fixer=VendorBillingDayFixer(s.db_path),
                                          example_index=self.examples, shots=2)
        self.validator = InvoiceValidator(s.db_path)
        self.register = Register(s.db_path)
        self.refs = train_references(s.data_dir / "train.csv")
        self.history = train_dates(s.data_dir / "train.csv")
        self.batch_counts: Counter = Counter()
        final = s.repo_root / "logs" / "test_v11b.csv"   # duplicates are counted over the whole test batch
        if final.exists():
            for e in pd.read_csv(final)["extraction"].dropna():
                e = json.loads(e)
                if e.get("number") and e["issuer"].get("uid"):
                    self.batch_counts[(checks.normalize_uid(e["issuer"]["uid"]), checks.compact(e["number"]))] += 1
        self.lock = threading.Lock()
        self.scan_lock = threading.Lock()

    def pdf_path(self, doc_id: str) -> tuple[Path, str]:
        up = HERE / "uploads" / f"{doc_id}.pdf"
        if up.exists():
            return up, "upload"
        return self.settings.data_dir / "test" / f"{doc_id}.pdf", "test"

    def run(self, doc_id: str, emit, pace: float) -> None:
        pdf, split = self.pdf_path(doc_id)
        s = self.settings
        with self.scan_lock:  # the GPU scans one page at a time; timings stay honest
            live = scan(pdf)
        emit("scan", live)
        t0 = time.time()
        doc = get_or_read_doc(pdf, s.cache_dir, split, dpi=180)
        qr = doc.swiss_qr
        emit("read", {
            "pages": doc.page_count, "scanned": not doc.is_text_pdf, "seconds": round(time.time() - t0, 2),
            "chars": sum(len(p) for p in doc.pages_text),
            "snippet": " ".join(doc.pages_text[0].split())[:420] if doc.pages_text else "",
            "qr": None if qr is None else {"iban": qr.iban, "creditor": qr.creditor_name, "amount": qr.amount,
                                           "currency": qr.currency, "reference": qr.reference,
                                           "message": qr.additional_info},
        })
        time.sleep(pace)

        footer = ""
        if not doc.is_text_pdf and not checks.printed_vendor_uids_in(doc.full_text):
            footer = _get_or_read_footer_ocr(pdf, s.cache_dir, split)
        shots = [e.issuer.name for _, e in self.examples.nearest(doc.full_text, k=2)]
        before = sum(1 for _ in self.llm_dir.glob("*.json"))
        t0 = time.time()
        with self.lock:  # one Apertus conversation at a time keeps the log readable
            analysis = self.extractor.extract(doc, extra_footer_text=footer)
        calls = sum(1 for _ in self.llm_dir.glob("*.json")) - before
        ex = analysis.extraction
        emit("extract", {"fields": fields(ex), "calls": calls, "seconds": round(time.time() - t0, 2),
                         "examples": shots, "vat_total": analysis.extras.vat_total})
        time.sleep(pace)

        changes = reread_ids(ex, pdf, s.cache_dir)
        emit("reread", {"changes": changes, "fields": fields(ex)})
        time.sleep(pace * 0.6)

        t0 = time.perf_counter()
        disposition, reasons = self.validator.decide(analysis, doc=doc, batch_counts=self.batch_counts)
        check_ms = (time.perf_counter() - t0) * 1000
        keys = [r.partition(":")[0] for r in reasons]
        flds = fields(ex)
        where = locate(flds, live["boxes"])
        bad: dict[str, list[str]] = {}
        for r in reasons:
            for name in RULE_FIELDS.get(r.partition(":")[0], []):
                bad.setdefault(name, []).append(plain(r))
        emit("marks", {"marks": [
            {"field": name, "ok": name not in bad, "why": bad.get(name, []),
             "value": next(f["value"] for f in flds if f["name"] == name), "boxes": spans}
            for name, spans in where.items()]})
        emit("check", {"ms": round(check_ms, 1), "checks": [
            {"id": cid, "label": label,
             "ok": not any(k in rule_keys for k in keys),
             "why": [plain(r) for r in reasons if r.partition(":")[0] in rule_keys]}
            for cid, label, rule_keys in CHECKS]})
        time.sleep(pace * 1.6)

        emit("decide", {"disposition": disposition.value, "reasons": [plain(r) for r in reasons],
                        "vendor": ex.issuer.name, "total": ex.total, "currency": ex.currency})
        time.sleep(pace * 0.5)

        fixes = polish(ex, "\n".join(doc.pages_text), doc.qr_payloads, self.register, self.refs, doc_id, self.history)
        emit("polish", {"changes": fixes, "fields": fields(ex)})


def fields(ex) -> list[dict]:
    a = ex.issuer.address
    address = ", ".join(str(x) for x in [" ".join(str(y) for y in (a.street, a.house_number) if y),
                                         " ".join(str(y) for y in (a.zip, a.city) if y), a.country] if x)
    rows = [("Vendor", ex.issuer.name), ("Address", address or None), ("UID", ex.issuer.uid),
            ("Invoice number", ex.number), ("Issued", ex.issued_on), ("Due", ex.due_on),
            ("IBAN", ex.payment.iban), ("Reference", ex.payment.reference),
            ("Subtotal", ex.subtotal), ("Total", ex.total), ("Currency", ex.currency)]
    return [{"name": n, "value": None if v is None else str(v)} for n, v in rows]


DESK: Desk | None = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):  # quiet console
        pass

    def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/":
            return self._send((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/logo.jpeg" and (HERE / "logo.jpeg").exists():
            return self._send((HERE / "logo.jpeg").read_bytes(), "image/jpeg")
        if url.path == "/api/batch":
            ups = sorted(p.stem for p in (HERE / "uploads").glob("*.pdf")) if (HERE / "uploads").exists() else []
            return self._send(json.dumps({"batch": DEMO_BATCH, "uploads": ups}).encode(), "application/json")
        if url.path.startswith("/api/page/"):
            doc_id = url.path.rsplit("/", 1)[-1].removesuffix(".png")
            pdf, _ = DESK.pdf_path(doc_id)
            with pymupdf.open(pdf) as d:
                png = d[min(int(q.get("p", ["0"])[0]), d.page_count - 1)].get_pixmap(dpi=int(q.get("dpi", ["110"])[0])).tobytes("png")
            return self._send(png, "image/png")
        if url.path == "/api/run":
            doc_id = q["id"][0]
            pace = float(q.get("pace", ["0.9"])[0])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            def emit(stage: str, data: dict) -> None:
                msg = f"event: {stage}\ndata: {json.dumps(data, default=str)}\n\n"
                self.wfile.write(msg.encode())
                self.wfile.flush()

            try:
                DESK.run(doc_id, emit, pace)
            except Exception as exc:  # show the error in the page instead of a broken stream
                emit("fail", {"error": f"{type(exc).__name__}: {exc}"})
            emit("end", {})
            return
        self._send(b"not found", "text/plain", 404)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/upload":
            return self._send(b"not found", "text/plain", 404)
        size = int(self.headers.get("Content-Length", 0))
        if size > 20 * 1024 * 1024:
            return self._send(b'{"error":"PDF larger than 20 MB"}', "application/json", 413)
        data = self.rfile.read(size)
        if not data.startswith(b"%PDF"):
            return self._send(b'{"error":"not a PDF"}', "application/json", 400)
        (HERE / "uploads").mkdir(exist_ok=True)
        doc_id = f"upload-{int(time.time())}"
        (HERE / "uploads" / f"{doc_id}.pdf").write_bytes(data)
        self._send(json.dumps({"id": doc_id}).encode(), "application/json")


def main() -> None:
    global DESK
    print("Loading the pipeline (register, examples, cache)...", flush=True)
    DESK = Desk()
    print(f"OCR model loaded on the {warm_up()}", flush=True)
    logo = DESK.settings.repo_root / "demo" / "logo.jpeg"
    if not logo.exists():
        for cand in (DESK.settings.repo_root.parent / "basel-artificialy" / "prismAILogo.jpeg",):
            if cand.exists():
                shutil.copy(cand, logo)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    print(f"PrismAI desk ready: http://localhost:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
