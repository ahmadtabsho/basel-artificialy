"""Stage 5: pay / not_pay, by deterministic, explainable rules over the company DB.

Each rule returns a reason string when it fires. Any reason -> not_pay. The rule set is
derived from train (see notebooks/01_eda_rules.ipynb). On the ground-truth extractions of
train they give balanced accuracy 0.972 with no `pay` invoice refused.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from utils.models import InvoiceExtraction

from .qrbill import QrBill
from .vat import VatBlock
from .vat import check as vat_check


def norm(s: str | None) -> str:
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


@dataclass
class CompanyDB:
    vendors: list[dict]
    blacklist: list[dict]
    paid: list[dict]
    by_uid: dict[str, dict] = field(default_factory=dict)
    by_iban: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> CompanyDB:
        con = sqlite3.connect(path)
        con.row_factory = sqlite3.Row
        rows = lambda t: [dict(r) for r in con.execute(f"select * from {t}")]
        db = cls(rows("vendors"), rows("blacklist"), rows("paid_invoices"))
        db.by_uid = {norm(v["uid"]): v for v in db.vendors}
        db.by_iban = {norm(v["iban"]): v for v in db.vendors}
        return db


def iban_valid(iban: str) -> bool:
    """ISO 13616 mod-97 check."""
    s = iban[4:] + iban[:4]
    try:
        return int("".join(str(int(c, 36)) for c in s)) % 97 == 1
    except ValueError:
        return False


def che_uid_valid(uid: str) -> bool | None:
    """Swiss UID mod-11 check; None for non-Swiss ids (no check known)."""
    digits = re.sub(r"\D", "", uid)
    if not uid.upper().startswith("CHE") or len(digits) != 9:
        return None
    check = 11 - sum(int(d) * w for d, w in zip(digits[:8], (5, 4, 3, 2, 7, 6, 5, 4))) % 11
    check = 0 if check == 11 else check
    return check != 10 and check == int(digits[8])


# Highest Swiss VAT rate is 8.1 % (ratio 1.081). Every planted error on train is >= 1.107, so
# 1.10 leaves room for a misread subtotal without losing a single true refusal.
MAX_VAT_RATIO = 1.10


def reasons(ex: InvoiceExtraction, db: CompanyDB, qr: QrBill | None = None,
            vat: VatBlock | None = None) -> list[str]:
    """Every rule below fires on 0 of the 168 `pay` invoices of train (ground-truth audit)."""
    out: list[str] = []
    uid, iban, name = norm(ex.issuer.uid), norm(ex.payment.iban), norm(ex.issuer.name)

    # 1. Required fields
    for label, value in (("invoice number", ex.number), ("total", ex.total),
                         ("vendor UID", ex.issuer.uid), ("IBAN", ex.payment.iban)):
        if value is None:
            out.append(f"missing {label}")

    # 2. Checksums
    if ex.payment.iban and not iban_valid(ex.payment.iban.replace(" ", "")):
        out.append("IBAN checksum invalid")
    if ex.issuer.uid and che_uid_valid(ex.issuer.uid) is False:
        out.append("UID checksum invalid")

    # 3. Blacklist
    for b in db.blacklist:
        if (b["uid"] and norm(b["uid"]) == uid) or (b["iban"] and norm(b["iban"]) == iban) \
                or (b["name"] and norm(b["name"]) == name):
            out.append(f"blacklisted: {b['reason']}")

    # 4. Vendor master data
    vendor = db.by_uid.get(uid) if uid else None
    by_iban = db.by_iban.get(iban) if iban else None
    if vendor is None and by_iban is None:
        out.append("unknown vendor")
    vendor = vendor or by_iban
    if vendor:
        if iban and vendor["iban"] and norm(vendor["iban"]) != iban:
            out.append("IBAN differs from vendor master data")
        if uid and vendor["uid"] and norm(vendor["uid"]) != uid:
            out.append("UID differs from vendor master data (IBAN of another vendor)")
        history = [p for p in db.paid if p["vendor_key"] == vendor["vendor_key"]]
        if ex.number and any(norm(p["invoice_number"]) == norm(ex.number) for p in history):
            out.append("already paid (same invoice number)")
        if ex.total is not None and any(abs(p["total"] - ex.total) < 0.01 for p in history):
            out.append("already paid (same amount)")

    # 5. Arithmetic: total = subtotal + VAT
    if ex.subtotal and ex.total is not None:
        ratio = ex.total / ex.subtotal
        if not (0.9999 <= ratio <= MAX_VAT_RATIO):
            out.append(f"total/subtotal = {ratio:.3f} is not a VAT markup")

    # 6. Payment slip disagrees with the printed invoice
    if qr and qr.amount is not None and ex.total is not None and abs(qr.amount - ex.total) > 0.005:
        out.append("QR amount differs from printed total")

    # 7. D5: the printed VAT block adds up (see vat.py)
    if vat is not None:
        printed_total = qr.amount if qr and qr.amount is not None else ex.total
        out += vat_check(vat, total=printed_total)
    return out


def decide(ex: InvoiceExtraction, db: CompanyDB, qr: QrBill | None = None,
           vat: VatBlock | None = None) -> tuple[str, list[str]]:
    r = reasons(ex, db, qr, vat)
    return ("not_pay" if r else "pay"), r
