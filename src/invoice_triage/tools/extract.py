"""Read the fields of an invoice off its text with Apertus, as a JSON object of a fixed schema.

The scored fields are those of `utils.models.InvoiceExtraction`. Apertus also reads the VAT lines
and the line items, which are not scored but are needed to check the invoice's arithmetic.
"""

import json
import logging

from pydantic import BaseModel, Field, ValidationError

from utils.metric import SubmissionReader
from utils.models import InvoiceExtraction

from .. import checks
from ..features import ExtractionExtras, VatLine
from ..llm import ApertusClient
from .qr import PaymentQr

logger = logging.getLogger(__name__)

MAX_REPAIRS = 2

SYSTEM_PROMPT = """\
You read vendor invoices received by Elsinore Research AG (Austrasse 39, 4052 Basel), in German, \
French, Italian or English, and return their fields as one JSON object.

Rules:
- Copy every value exactly as the invoice prints it. Never correct anything: if the total is \
wrong, return the wrong total; if a name has a typo, keep the typo.
- A field the invoice does not print is null. Never guess or compute a scored field.
- The issuer is the VENDOR who sends the invoice, never Elsinore Research AG (the recipient). \
Ignore Elsinore's address and its customer VAT number.
- issuer.uid is the vendor's Swiss company identifier: 'CHE-' followed by nine digits in three \
groups of three, copied digit by digit from the invoice, without the tax name MWST/TVA/IVA/VAT \
after it. Elsinore's own number (shown as customer VAT number, N° TVA client, etc.) is never the \
vendor's. It is labelled UID, Unternehmens-Nr., MWST-Nr., \
IDE, No IDE, IDI, IDI svizzero, Company UID or VAT No. It is never a BIC/SWIFT code, an Italian \
P.IVA/partita IVA, a REA number or a German USt-IdNr; if no CHE number is printed, it is null.
- Dates as YYYY-MM-DD. issued_on is the invoice date (Datum, Rechnungsdatum, Date, Date de \
facture, Data fattura, Invoice date, or the date next to the place in the letter head such as \
'Basel, 15.12.2025'). It is never the order date (Auftragsdatum, Bestelldatum, date de commande, \
data ordine, order date), the delivery date or a billing period. OCR may print a column of \
labels followed by a column of values: pair them in order (e.g. 'DATA EMISSIONE', 'DATA DI \
SCADENZA', '11 maggio 2025', '10 giugno 2025' means issued 11 May, due 10 June). Dates of \
delivery notes (Lieferschein, Bolla, bon de livraison) next to line items are never the \
invoice date. due_on is the due date (Fällig, zahlbar bis, Zahlungsziel, échéance, date \
d'échéance, scadenza, due by, due date). A two-digit year means 20xx: 18.08.24 is 2024-08-18. \
Every date is between 2023 and 2027.
- Amounts as plain numbers with a dot for decimals: 1'234.50 or 1.234,50 or 1 234,50 -> 1234.5.
- subtotal is the net total before VAT as printed on its own line (Total excl. VAT, Netto, \
Zwischentotal, Total HT, Totale imponibile, Net total), not the base column of the VAT summary. \
total is the gross total to pay (Total, Gesamtbetrag, Total TTC, Totale da pagare, Totale \
documento). If a label is printed without an amount after it, the field is null: never add, \
subtract or copy another amount to fill it.
- currency is CHF or EUR (Fr. and SFr. mean CHF).
- issuer.address: street without house number, house_number as printed, zip, city, and \
country as an ISO code (CH, DE, FR, IT, AT, LI, ...). The country is CH for a Swiss address even \
if not printed.
- payment.iban: the IBAN to pay to, as printed. payment.reference: only a structured payment \
reference: a 27-digit QR reference (often in groups, e.g. 21 00000 00003 13947 14300 09017) or \
an RF creditor reference (RF + 2 check digits + up to 21 characters). Free text such as \
'Rechnung 00067', 'Fattura 2025-0048', an invoice or order number, or an IBAN is not a \
reference: then the field is null.
- extras.vat_lines: each line of the VAT summary (rate in percent, base, VAT amount) as printed. \
extras.vat_total: the total VAT amount printed. extras.line_item_amounts: the line total (the \
right-most amount column) of every line item, in order, on all pages; empty if there are none.
- A block marked 'Decoded from the payment QR code' is machine-read and exact; use it to read \
IBAN, reference and amount when the printed text is unclear, but keep what the invoice prints \
when the two differ.
"""


class ExtractionAnswer(InvoiceExtraction):
    """What Apertus returns: the scored fields plus the extras for the checks."""

    extras: ExtractionExtras = Field(default_factory=ExtractionExtras)


class ExtractionResult(BaseModel):
    extraction: InvoiceExtraction
    extras: ExtractionExtras
    repairs: int
    raw_answer: str


PLAUSIBLE_YEARS = range(2023, 2028)


def sanity_problems(answer: "ExtractionAnswer") -> list[str]:
    """What is certainly wrong in a valid answer, said so that the model can fix it."""
    problems = []
    for name in ("issued_on", "due_on"):
        day = getattr(answer, name)
        if day is not None and day.year not in PLAUSIBLE_YEARS:
            problems.append(
                f"{name} {day.isoformat()} is impossible: dates are between 2023 and 2027, and a "
                "two-digit year means 20xx. Read the date again."
            )
    if checks.normalize_uid(answer.issuer.uid) == checks.RECIPIENT_UID:
        problems.append(
            f"issuer.uid {answer.issuer.uid} is Elsinore's own number, not the vendor's: return "
            "the vendor's CHE number, or null if none is printed."
        )
    if checks.reference_kind(answer.payment.reference) == "other":
        problems.append(
            f"payment.reference {answer.payment.reference!r} is neither a 27-digit QR reference "
            "nor an RF creditor reference: return the printed one of those, or null."
        )
    return problems


def _qr_block(qr: PaymentQr | None) -> str:
    if qr is None:
        return ""
    values = qr.model_dump(exclude_none=True)
    return "\n\nDecoded from the payment QR code:\n" + json.dumps(values, ensure_ascii=False)


def _strict(node: object, definitions: dict) -> object:
    """A copy of a JSON schema node fit for constrained decoding.

    Every property becomes required (null stays allowed where it was), no other property is
    allowed, references are inlined, and defaults and titles are dropped. With optional
    properties, constrained decoding lets the model stall on whitespace.
    """
    if isinstance(node, list):
        return [_strict(item, definitions) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _strict(definitions[node["$ref"].split("/")[-1]], definitions)

    result = {
        key: _strict(value, definitions)
        for key, value in node.items()
        if key not in {"default", "title", "$defs"}
    }
    if result.get("type") == "object" and "properties" in result:
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


def answer_schema() -> dict:
    schema = ExtractionAnswer.model_json_schema()
    return _strict(schema, schema.get("$defs", {}))


def extract_fields(
    client: ApertusClient,
    document_text: str,
    qr: PaymentQr | None = None,
    examples: list[tuple[str, InvoiceExtraction]] | None = None,
) -> ExtractionResult:
    """Ask Apertus for the fields, validate them, and ask again with the error if invalid."""
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if examples:
        reference = "\n\n".join(
            f"### Example {number}: text\n{text}\n### Example {number}: correct scored fields\n"
            f"{extraction.model_dump_json()}"
            for number, (text, extraction) in enumerate(examples, start=1)
        )
        messages.append(
            {
                "role": "user",
                "content": (
                    "Reference: other invoices, read correctly. They show where fields sit in a "
                    "layout and how to write them. NEVER copy a value from them: an invoice of "
                    "the same vendor may print a different IBAN, number, date or amount.\n\n"
                    + reference
                ),
            }
        )
        messages.append({"role": "assistant", "content": "Understood. Send the invoice to read."})
    messages.append({"role": "user", "content": f"Invoice:\n{document_text}{_qr_block(qr)}"})

    schema = answer_schema()
    for repair in range(MAX_REPAIRS + 1):
        raw = client.text(messages, json_schema=schema, max_tokens=3000)
        try:
            answer = ExtractionAnswer.model_validate_json(raw)
        except ValidationError as error:
            logger.info("Invalid extraction (repair %d): %s", repair, error.errors()[:3])
            messages += [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": f"That JSON is invalid: {error}. Return the corrected JSON only.",
                },
            ]
            continue
        problems = sanity_problems(answer)
        if problems and repair < MAX_REPAIRS:
            logger.info("Implausible extraction (repair %d): %s", repair, problems)
            messages += [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": " ".join(problems) + " Return the corrected JSON."},
            ]
            continue
        extraction = InvoiceExtraction.model_validate(answer.model_dump(exclude={"extras"}))
        return ExtractionResult(
            extraction=extraction, extras=answer.extras, repairs=repair, raw_answer=raw
        )

    # Still invalid (e.g. an impossible date such as 2025-11-31): keep every value that can be
    # read and drop only the others, as the scorer itself reads a submission.
    logger.warning(
        "No valid extraction after %d repairs; keeping its readable values.", MAX_REPAIRS
    )
    extraction = SubmissionReader._parse_extraction(raw, "extraction") or InvoiceExtraction()
    try:
        extras = ExtractionExtras.model_validate(json.loads(raw).get("extras") or {})
    except (ValueError, AttributeError, ValidationError):
        extras = ExtractionExtras()
    return ExtractionResult(
        extraction=extraction, extras=extras, repairs=MAX_REPAIRS + 1, raw_answer=raw
    )


VERIFY_PROMPT = """\
You check the amounts read off an invoice. The invoice is a scan or a photo turned into text by \
OCR, so tables may be split or their columns shuffled. Find each amount by its label and copy it \
exactly as printed.

- subtotal: the total before VAT, labelled e.g. Netto, Total exkl. MWST, Zwischensumme, Total HT, \
Sous-total, Imponibile, Totale netto, Subtotal, Net total. Not a VAT base of the VAT table, not \
a line amount. null if no such label is printed.
- vat_lines: each line of the VAT summary: rate in percent, base, VAT amount, as printed.
- vat_total: the VAT amount printed as the invoice's total VAT (MWST, TVA, IVA, VAT). With one \
VAT line, its amount.
- total: the amount due including VAT, labelled e.g. Total, Gesamtbetrag, Rechnungsbetrag, \
Total TTC, Montant dû, Totale, Amount due. null if no such label is printed.

Never compute an amount and never correct one: an invoice whose amounts do not add up must be \
returned as printed, because that is what is being checked. Amounts are numbers with a decimal \
point (1'234.50 and 1.234,50 are both 1234.5)."""


class AmountsAnswer(BaseModel):
    """The amounts of an invoice, read again on their own."""

    subtotal: float | None
    vat_lines: list[VatLine]
    vat_total: float | None
    total: float | None


def verify_amounts(client: ApertusClient, document_text: str) -> AmountsAnswer | None:
    """Read the amounts of an invoice again, with a prompt about amounts only.

    Used for invoices whose amounts do not add up: a misread VAT figure looks like a falsified
    one. The prompt does not say which value would make them add up, so a printed error stays.
    """
    schema = AmountsAnswer.model_json_schema()
    messages = [
        {"role": "system", "content": VERIFY_PROMPT},
        {"role": "user", "content": f"Invoice:\n{document_text}"},
    ]
    raw = client.text(
        messages, json_schema=_strict(schema, schema.get("$defs", {})), max_tokens=1500
    )
    try:
        return AmountsAnswer.model_validate_json(raw)
    except ValidationError as error:
        logger.info("Invalid amounts answer: %s", error)
        return None
