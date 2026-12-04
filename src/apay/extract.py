"""Stage 4: text (+ QR-bill facts) -> InvoiceExtraction.

Policy, from what the train data shows:
  * When a Swiss QR-bill decodes, its IBAN, reference, issuer name/address and currency match
    the ground truth exactly (235/235 on train), so those fields come from the QR, not the LLM.
  * The *total* is read off the printed invoice by Apertus: on a few invoices the QR amount
    differs from the printed total (likely a planted error), and the scored value is the
    printed one. The disagreement itself is kept for the decision stage.
  * Everything else (number, dates, UID, subtotal) comes from Apertus.
"""

from __future__ import annotations

import json
import logging

from pydantic import ValidationError

from utils.models import InvoiceExtraction

from . import llm
from .normalize import normalize
from .qrbill import QrBill

log = logging.getLogger(__name__)

# Part of the cache key, so answers of different prompts never mix. "v2" (stricter rules on
# number/total/subtotal) was tried on train 2026-12-04 and scored lower (held-out 0.892 vs 0.897).
PROMPT_VERSION = "v1"

SYSTEM = """You read vendor invoices for the accounts-payable team of Elsinore Research AG \
(Basel). Elsinore is the CUSTOMER: never return Elsinore's own name, address or VAT number. \
Return only the fields of the VENDOR who issued the invoice.

Rules:
- Copy values exactly as printed, even if they look wrong. Never compute or correct a value.
- Dates as YYYY-MM-DD (the invoice may write 21.01.2026, 21/01/26, 21 janvier 2026, ...).
- Amounts as plain numbers: 1'234.50, 1.234,50 and Fr. 1 234.50 are all 1234.5.
- subtotal = net total before VAT; total = gross amount to pay.
- uid = the VENDOR's company id (UID / VAT no. / MWST-Nr. / N° TVA / P. IVA), usually in the \
footer or letterhead. Copy it as printed without a trailing MWST/TVA/IVA/VAT. Never return \
Elsinore's own number (CHE-030.006.295). If you cannot find it, null; never invent one.
- number = only the invoice number itself, without words like 'Invoice', 'Rechnung', 'Facture'.
- iban without spaces. reference = the payment reference printed with the payment details \
(a 27-digit QR reference or an RF creditor reference); an order or customer number is not one.
- country as ISO-2 code (CH, DE, FR, IT, AT, ...). currency CHF or EUR.
- A field the invoice does not show is null.
Answer with one JSON object that follows the schema, nothing else."""


def _user_prompt(text: str, qr: QrBill | None) -> str:
    parts = [f"JSON schema:\n{json.dumps(InvoiceExtraction.model_json_schema())}"]
    if qr:
        parts.append("Payment slip (QR code, exact): " + json.dumps(
            {k: v for k, v in qr.to_dict().items() if k != "raw"}, ensure_ascii=False))
    parts.append(f"Invoice text:\n{text}")
    return "\n\n".join(parts)


def merge_qr(ex: InvoiceExtraction, qr: QrBill | None) -> InvoiceExtraction:
    if not qr:
        return ex
    ex = ex.model_copy(deep=True)
    ex.payment.iban = qr.iban
    ex.payment.reference = qr.reference
    ex.issuer.name = qr.creditor_name
    a = ex.issuer.address
    a.street, a.house_number, a.zip, a.city = (
        qr.creditor_street, qr.creditor_house_number, qr.creditor_zip, qr.creditor_city)
    if qr.creditor_country:
        a.country = qr.creditor_country
    if qr.currency:
        ex.currency = qr.currency
    # The total is never filled from the QR-bill: a total missing from the printed invoice is a
    # refusal reason in its own right, and a QR amount that disagrees with it is another.
    return ex


def coerce(raw: dict) -> InvoiceExtraction:
    """Validate the model's JSON; drop any field that fails instead of losing the invoice."""
    try:
        return InvoiceExtraction.model_validate(raw)
    except ValidationError as err:
        for e in err.errors():
            node = raw
            for key in e["loc"][:-1]:
                node = node.get(key, {}) if isinstance(node, dict) else {}
            if isinstance(node, dict):
                node.pop(e["loc"][-1], None)
        try:
            return InvoiceExtraction.model_validate(raw)
        except ValidationError:
            log.warning("extraction unreadable after cleanup: %s", raw)
            return InvoiceExtraction()


def extract(text: str, qr: QrBill | None) -> InvoiceExtraction:
    raw = llm.chat_json(SYSTEM, _user_prompt(text, qr), schema=InvoiceExtraction.model_json_schema())
    return merge_qr(normalize(coerce(raw), text), qr)
