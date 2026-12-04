"""Stage 2: decode the Swiss QR-bill, the exact machine-readable copy of the payment slip.

Spec: Swiss Implementation Guidelines QR-bill v2.x. The payload is one field per line.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import zxingcpp
from PIL import Image

from .documents import Document


@dataclass
class QrBill:
    iban: str
    creditor_name: str
    creditor_street: str | None
    creditor_house_number: str | None
    creditor_zip: str | None
    creditor_city: str | None
    creditor_country: str | None
    amount: float | None
    currency: str | None
    reference_type: str | None
    reference: str | None
    message: str | None
    raw: str

    def to_dict(self) -> dict:
        return asdict(self)


def _blank(s: str) -> str | None:
    return s.strip() or None


def parse(payload: str) -> QrBill | None:
    lines = payload.splitlines()
    if len(lines) < 31 or lines[0] != "SPC":
        return None
    lines += [""] * (34 - len(lines))
    addr_type = lines[4]  # S = structured, K = combined (street+no / zip+city lines)
    street, number, zip_, city = lines[6], lines[7], lines[8], lines[9]
    if addr_type == "K":
        street, number = lines[6], ""
        zip_, _, city = lines[7].partition(" ")
    try:
        amount = float(lines[18]) if lines[18].strip() else None
    except ValueError:
        amount = None
    return QrBill(
        iban=lines[3].replace(" ", ""),
        creditor_name=lines[5].strip(),
        creditor_street=_blank(street),
        creditor_house_number=_blank(number),
        creditor_zip=_blank(zip_),
        creditor_city=_blank(city),
        creditor_country=_blank(lines[10]),
        amount=amount,
        currency=_blank(lines[19]),
        reference_type=_blank(lines[27]),
        reference=_blank(lines[28]),
        message=_blank(lines[29]),
        raw=payload,
    )


def decode_image(image: Image.Image) -> QrBill | None:
    for result in zxingcpp.read_barcodes(image):
        if result.text.startswith("SPC"):
            return parse(result.text)
    return None


def decode(doc: Document) -> QrBill | None:
    """The slip is normally on the last page, so search from the back."""
    for page in reversed(doc.pages):
        if bill := decode_image(page.image):
            return bill
    return None
