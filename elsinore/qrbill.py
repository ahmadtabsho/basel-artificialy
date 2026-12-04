"""Swiss QR-bill (SPC 0200) payload parser.

The QR code on the payment slip is the single most reliable source on the page: it is
machine-encoded, so it carries the IBAN, creditor name/address, amount, currency,
reference and (usually) the invoice number without any OCR error. Typos in the creditor
name are encoded exactly as printed.

Spec: Swiss Implementation Guidelines QR-bill v2.x, section 4.3.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class QRAddress:
    kind: str | None = None          # "S" structured, "K" combined
    name: str | None = None
    street: str | None = None        # S: street;  K: address line 1
    house_number: str | None = None  # S: house no; K: address line 2
    zip: str | None = None
    city: str | None = None
    country: str | None = None


@dataclass
class QRBill:
    raw: str
    iban: str | None = None
    creditor: QRAddress = field(default_factory=QRAddress)
    amount: float | None = None
    currency: str | None = None
    debtor: QRAddress = field(default_factory=QRAddress)
    ref_type: str | None = None      # QRR / SCOR / NON
    reference: str | None = None
    message: str | None = None       # "unstructured message", e.g. "Rechnung 00067"
    trailer: str | None = None
    bill_info: str | None = None     # structured billing info (//S1/...)

    def to_dict(self) -> dict:
        return asdict(self)


def _addr(lines: list[str]) -> QRAddress:
    kind, name, a1, a2, zp, city, ctry = (lines + [""] * 7)[:7]
    a = QRAddress(kind=kind or None, name=name or None, country=ctry or None)
    if kind == "K":  # combined address: line1 = street + no, line2 = zip + city
        a.street, rest = a1 or None, a2
        if rest:
            parts = rest.split(" ", 1)
            a.zip, a.city = (parts[0], parts[1]) if len(parts) == 2 else (None, rest)
    else:
        a.street, a.house_number, a.zip, a.city = a1 or None, a2 or None, zp or None, city or None
    return a


def parse(payload: str) -> QRBill | None:
    if not payload or not payload.startswith("SPC"):
        return None
    lines = payload.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines += [""] * (32 - len(lines))
    qb = QRBill(raw=payload)
    qb.iban = lines[3].replace(" ", "") or None
    qb.creditor = _addr(lines[4:11])
    # lines[11:18] = ultimate creditor (reserved, empty)
    try:
        qb.amount = float(lines[18]) if lines[18].strip() else None
    except ValueError:
        qb.amount = None
    qb.currency = lines[19] or None
    qb.debtor = _addr(lines[20:27])
    qb.ref_type = lines[27] or None
    qb.reference = lines[28] or None
    qb.message = lines[29] or None
    qb.trailer = lines[30] or None
    qb.bill_info = lines[31] or None
    return qb
