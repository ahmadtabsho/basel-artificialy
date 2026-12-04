"""Decode payment QR codes: the Swiss QR-bill (`SPC`) and the SEPA/EPC code (`BCD`).

The decoded values are exact where OCR is not, so they are given to the extraction as hints and
compared with what it reads. They never replace a printed value on their own: the extraction is
scored against what the invoice prints.
"""

from pathlib import Path

import pypdfium2 as pdfium
import zxingcpp
from pydantic import BaseModel

RENDER_SCALE = 3.0  # ~216 dpi: small QR codes on phone photos need the resolution


class PaymentQr(BaseModel):
    """What a payment QR code says, in the fields of an extraction."""

    kind: str  # "swiss_qr_bill" or "epc"
    iban: str | None = None
    creditor_name: str | None = None
    creditor_street: str | None = None
    creditor_house_number: str | None = None
    creditor_zip: str | None = None
    creditor_city: str | None = None
    creditor_country: str | None = None
    amount: float | None = None
    currency: str | None = None
    reference_type: str | None = None
    reference: str | None = None
    message: str | None = None


def _value(lines: list[str], index: int) -> str | None:
    return lines[index].strip() or None if index < len(lines) else None


def _amount(text: str | None) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None


def parse_swiss_qr_bill(payload: str) -> PaymentQr | None:
    """Parse the text of a Swiss QR-bill (Swiss Implementation Guidelines, version 2.x)."""
    lines = payload.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "SPC" or len(lines) < 29:
        return None

    address_type = _value(lines, 4)
    street, house, zip_code, city = (_value(lines, i) for i in (6, 7, 8, 9))
    if address_type == "K":  # combined address: line 1 is street + number, line 2 is zip + town
        house = None
        combined = (_value(lines, 7) or "").split(maxsplit=1)
        zip_code, city = (combined + [None, None])[:2]

    return PaymentQr(
        kind="swiss_qr_bill",
        iban=_value(lines, 3),
        creditor_name=_value(lines, 5),
        creditor_street=street,
        creditor_house_number=house,
        creditor_zip=zip_code,
        creditor_city=city,
        creditor_country=_value(lines, 10),
        amount=_amount(_value(lines, 18)),
        currency=_value(lines, 19),
        reference_type=_value(lines, 27),
        reference=_value(lines, 28),
        message=_value(lines, 29),
    )


def parse_epc(payload: str) -> PaymentQr | None:
    """Parse the text of a SEPA credit transfer QR code (EPC069-12)."""
    lines = payload.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "BCD" or len(lines) < 7:
        return None

    amount_text = _value(lines, 7) or ""
    currency = amount_text[:3] if amount_text[:3].isalpha() else None
    return PaymentQr(
        kind="epc",
        creditor_name=_value(lines, 5),
        iban=_value(lines, 6),
        amount=_amount(amount_text[3:] if currency else amount_text),
        currency=currency,
        reference_type="SCOR" if _value(lines, 9) else None,
        reference=_value(lines, 9),
        message=_value(lines, 10),
    )


def read_payment_qr(pdf_path: Path) -> PaymentQr | None:
    """The first payment QR code found on any page of a PDF, or None."""
    document = pdfium.PdfDocument(pdf_path)
    try:
        for page in document:
            image = page.render(scale=RENDER_SCALE).to_pil()
            for barcode in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode):
                parsed = parse_swiss_qr_bill(barcode.text) or parse_epc(barcode.text)
                if parsed is not None:
                    return parsed
    finally:
        document.close()
    return None
