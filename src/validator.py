from __future__ import annotations

import sqlite3
from collections import Counter
from pathlib import Path

from src import checks
from src.document_reader import DocumentContent
from src.extractor import InvoiceAnalysis
from utils.constants import Disposition
from utils.models import InvoiceExtraction

MAX_VAT_RATIO = 1.10
VAT_TOLERANCE = 0.05


def _norm_alnum(s: str | None) -> str:
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


class InvoiceValidator:
    """Deterministic accounts-payable validator implementing all 16 verified zero-FP rules."""

    def __init__(self, db_path: Path) -> None:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            self.vendors = [dict(r) for r in conn.execute("SELECT * FROM vendors").fetchall()]
            self.blacklist = [dict(r) for r in conn.execute("SELECT * FROM blacklist").fetchall()]
            self.paid = [dict(r) for r in conn.execute("SELECT * FROM paid_invoices").fetchall()]
        finally:
            conn.close()

        self.by_uid = {checks.normalize_uid(v["uid"]): v for v in self.vendors if v["uid"]}
        self.by_iban = {checks.compact(v["iban"]): v for v in self.vendors if v["iban"]}
        self.paid_by_vk: dict[int, list[dict]] = {}
        for p in self.paid:
            self.paid_by_vk.setdefault(p["vendor_key"], []).append(p)

    def decide(
        self,
        analysis: InvoiceAnalysis,
        doc: DocumentContent | None = None,
        batch_counts: Counter[tuple[str, str]] | None = None,
    ) -> tuple[Disposition, list[str]]:
        """Return (`pay` or `not_pay`, list of triggered rule reasons)."""
        ext: InvoiceExtraction = analysis.extraction
        reasons: list[str] = []

        uid = checks.normalize_uid(ext.issuer.uid)
        iban = checks.compact(ext.payment.iban)
        name_norm = _norm_alnum(ext.issuer.name)
        num_norm = checks.compact(ext.number)

        # 1. Required fields (each fires on 0/168 `pay` invoices in train)
        missing = [
            fname
            for fname, fval in [
                ("number", ext.number),
                ("currency", ext.currency),
                ("issuer.name", ext.issuer.name),
                ("issuer.uid", ext.issuer.uid),
                ("subtotal", ext.subtotal),
                ("total", ext.total),
                ("payment.iban", ext.payment.iban),
            ]
            if fval is None
        ]
        if missing:
            reasons.append("missing_fields:" + ",".join(missing))

        # 2. Checksums (IBAN mod-97 & Swiss UID mod-11)
        if iban and not checks.iban_is_valid(iban):
            reasons.append("iban_invalid")
        if uid and not checks.uid_is_valid(uid):
            reasons.append("uid_invalid")

        # 3. Blacklist (UID, IBAN, or legal name)
        for b in self.blacklist:
            if (
                (b["uid"] and checks.normalize_uid(b["uid"]) == uid)
                or (b["iban"] and checks.compact(b["iban"]) == iban)
                or (b["name"] and _norm_alnum(b["name"]) == name_norm)
            ):
                reasons.append(f"blacklisted:{b['reason']}")

        # 4. Vendor master data & cross-vendor IBAN/UID checks + paid_invoices duplicates
        vendor_by_uid = self.by_uid.get(uid) if uid else None
        vendor_by_iban = self.by_iban.get(iban) if iban else None
        if uid and vendor_by_uid is None:
            reasons.append("vendor_unknown")
        vendor = vendor_by_uid or vendor_by_iban
        if vendor is not None:
            if iban and vendor["iban"] and checks.compact(vendor["iban"]) != iban:
                reasons.append("iban_not_registered")
            if uid and vendor["uid"] and checks.normalize_uid(vendor["uid"]) != uid:
                reasons.append("uid_differs_from_iban_owner")

            history = self.paid_by_vk.get(vendor["vendor_key"], [])
            if num_norm and any(checks.compact(p["invoice_number"]) == num_norm for p in history):
                reasons.append("duplicate_paid_number")
            if ext.total is not None and any(abs(p["total"] - ext.total) < 0.01 for p in history):
                reasons.append("same_amount_paid")

        # 5. Country & Swiss QR-IBAN / QRR pairing rules
        if iban and ext.issuer.address.country:
            if iban[:2] != ext.issuer.address.country.value:
                reasons.append("iban_country_differs")

        ref_kind = checks.reference_kind(ext.payment.reference)
        qr_iban = checks.is_qr_iban(iban) if iban else False
        if ref_kind == "qrr" and iban and not qr_iban:
            reasons.append("qrr_without_qr_iban")
        if qr_iban and ref_kind != "qrr":
            reasons.append("qr_iban_without_qrr")

        # 6. Duplicate within current batch
        if num_norm and uid and batch_counts and batch_counts[(uid, num_norm)] > 1:
            reasons.append("duplicate_in_batch")

        # 7. Date consistency
        if ext.issued_on and ext.due_on and ext.due_on < ext.issued_on:
            reasons.append("due_before_issued")

        # 8. QR payment slip vs printed invoice total
        if doc is not None and ext.total is not None:
            qr_amt_str = (doc.swiss_qr.amount if doc.swiss_qr else None) or (
                doc.epc_qr.amount if doc.epc_qr else None
            )
            if qr_amt_str:
                try:
                    if abs(float(qr_amt_str) - ext.total) > 0.01:
                        reasons.append("qr_amount_mismatch")
                except ValueError:
                    pass

        # 9. Arithmetic & VAT consistency
        if ext.total is not None and ext.total <= 0:
            reasons.append("non_positive_total")
        if ext.subtotal is not None and ext.total is not None and ext.subtotal > 0:
            ratio = ext.total / ext.subtotal
            if not (0.9999 <= ratio <= MAX_VAT_RATIO):
                reasons.append(f"vat_ratio_implausible:{ratio:.4f}")

            vats = analysis.verified_vats
            if abs(ext.total - ext.subtotal) <= 0.02:
                if any(v > 0.02 for v in vats):
                    reasons.append(f"vat_not_added:{ext.subtotal}+{vats}=={ext.total}")
            elif vats:
                if all(abs(ext.subtotal + v - ext.total) > VAT_TOLERANCE for v in vats):
                    reasons.append(f"vat_sum_mismatch:{ext.subtotal}+{vats}!={ext.total}")

        disposition = Disposition.NOT_PAY if reasons else Disposition.PAY
        return disposition, reasons
