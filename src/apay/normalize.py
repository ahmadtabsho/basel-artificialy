"""Deterministic clean-up of the model's extraction, from formats observed on all 400 train answers.

* issuer.uid is always a Swiss UID `CHE-ddd.ddd.ddd` (371/400) or null (29/400), even for
  foreign vendors who also print a local VAT id -> we search the OCR text for it ourselves.
* payment.reference is a 27-digit QR reference, an ISO 11649 `RF..` reference, or null.
* street never contains the house number; house_number is always set.
"""

from __future__ import annotations

import html
import re
from datetime import timedelta

from utils.models import InvoiceExtraction

ELSINORE_UID = "CHE-030.006.295"  # the customer's own number, printed on every invoice
UID_RE = re.compile(r"CHE[\s\-–.]*(\d{3})[\s.]*(\d{3})[\s.]*(\d{3})")
QRR_RE = re.compile(r"\d{27}")
RF_RE = re.compile(r"RF\d{2}[0-9A-Z]{1,21}")
# Payment terms ("Net 30 days", "Zahlbar innerhalb von 10 Tagen", "30 jours", "60 giorni").
# The answers always carry a due date; when only terms are printed it is issued_on + N days
# (243/245 train invoices with terms text). Small numbers are line-item durations, not terms.
TERMS_RE = re.compile(
    r"(\d{1,3})\s*(?:-\s*)?(?:days?|Tage[n]?|jours?|giorni|gg\.?|Kalendertage[n]?)\b", re.IGNORECASE)
TYPICAL_TERMS = {7, 10, 14, 15, 20, 21, 30, 45, 60, 90}
HOUSE_AFTER = re.compile(r"^(?P<street>.*?\D)[\s,]*(?P<no>\d+\s?[a-zA-Z]?)$")
HOUSE_BEFORE = re.compile(r"^(?P<no>\d+\s?[a-zA-Z]?)[\s,]+(?P<street>\D.*)$")


NUMBER_RE = re.compile(r"\d[\d'’ .,]*\d|\d")


def numbers_in(text: str) -> set[float]:
    """Every amount printed in the text, read in each plausible notation
    (1'234.50, 1.234,50, 1,234.50, 1 234,50, 235.-)."""
    out: set[float] = set()
    for m in NUMBER_RE.finditer(text):
        s = m.group(0).replace("’", "'").replace(" ", "").replace("'", "")
        cands = set()
        if "," in s and "." in s:
            last_comma = s.rfind(",") > s.rfind(".")
            cands.add(s.replace(".", "").replace(",", ".") if last_comma else s.replace(",", ""))
        elif "," in s:
            head, tail = s.rsplit(",", 1)
            cands.add(head.replace(",", "") + "." + tail if len(tail) in (1, 2) else s.replace(",", ""))
            cands.add(s.replace(",", ""))
        elif "." in s:
            head, tail = s.rsplit(".", 1)
            if len(tail) == 3:
                cands.add(s.replace(".", ""))
            cands.add(head.replace(".", "") + "." + tail)
        else:
            cands.add(s)
        for c in cands:
            try:
                out.add(round(float(c), 2))
            except ValueError:
                pass
    for m in re.finditer(r"(\d[\d'’]*)\.[-–]", text):
        out.add(float(m.group(1).replace("'", "").replace("’", "")))
    return out


def find_uid(text: str) -> str | None:
    """The vendor's CHE UID in the text: the first one that is not Elsinore's."""
    for m in UID_RE.finditer(text):
        uid = "CHE-{}.{}.{}".format(*m.groups())
        if uid != ELSINORE_UID:
            return uid
    return None


def split_street(street: str | None, number: str | None) -> tuple[str | None, str | None]:
    if not street or number:
        return street, number
    street = street.strip()
    for pattern in (HOUSE_AFTER, HOUSE_BEFORE):
        if m := pattern.match(street):
            return m["street"].strip(" ,"), m["no"].replace(" ", "")
    return street, number


def terms_days(text: str) -> int | None:
    for m in TERMS_RE.finditer(text):
        if int(m.group(1)) in TYPICAL_TERMS:
            return int(m.group(1))
    return None


def clean_text(value: str | None) -> str | None:
    return html.unescape(value).strip() if isinstance(value, str) else value


# Labels of numbers that are NOT the invoice number: delivery note, customer, order.
OTHER_NUMBER_LABEL = re.compile(
    r"(deliver\w*|lieferung|lieferschein|livraison|consegna|customer|kunden|client\w*|"
    r"order|bestell\w*|auftrag|commande|ordine)\s*(no\.?|nr\.?|n°|number|nummer|numéro)?"
    r"[\s.:#]*$", re.IGNORECASE)
INVOICE_WORD = re.compile(r"^(facture|rechnung|invoice|fattura|nr\.?|no\.?|n°)\s*", re.IGNORECASE)
INVOICE_PREFIX = re.compile(r"^(INV|RE|RG|FA)[-/]", re.IGNORECASE)


def clean_number(number: str | None, text: str) -> str | None:
    """On all 400 train invoices an invoice number has no space and starts with a digit.

    * Scan watermarks glue letters in front ("DA R RADRA 00050"): keep the last token.
    * A glued label ("FACTURE0020/2024") is dropped.
    * A value starting with letters is a delivery note (BL..., LS-...) or a phone number
      (T 023...), unless it carries an invoice prefix (INV-, RE-).
    * A value printed only after a delivery/customer/order label is not the invoice number.
    The last two leave the number missing, which is a refusal reason in its own right.
    """
    if not number:
        return number
    number = INVOICE_WORD.sub("", number.split()[-1])
    if not number or not re.search(r"\d", number):
        return None
    if not number[0].isdigit() and not INVOICE_PREFIX.match(number):
        return None
    hits = [text[max(0, m.start() - 200):m.start()] for m in re.finditer(re.escape(number), text)]
    if hits and all(_after_other_label(h) for h in hits):
        return None
    return number


def _after_other_label(before: str) -> bool:
    """True if the text right before a value is a delivery/customer/order label.

    Not when that label is the last of a stack of labels (column layout: "Invoice #",
    "Invoice date", ..., "Delivery no." and then the values): the value under it may be any.
    """
    lines = [x.strip() for x in before.splitlines() if x.strip()]
    if not lines:
        return False
    stacked = len(lines) >= 3 and not any(re.search(r"\d", x) for x in lines[-3:])
    tail = re.sub(r"\s+", " ", " ".join(lines[-2:]))[-40:]
    return not stacked and bool(OTHER_NUMBER_LABEL.search(tail))


def normalize(ex: InvoiceExtraction, text: str) -> InvoiceExtraction:
    ex = ex.model_copy(deep=True)
    ex.issuer.name = clean_text(ex.issuer.name)
    ex.number = clean_text(ex.number)
    if ex.number and not re.search(r"\d", ex.number):  # "Facture", "Invoice": a label, not a number
        ex.number = None
    ex.number = clean_number(ex.number, text)

    # UID: trust the text over the model; keep the model's value only if it has the right shape.
    found = find_uid(text)
    model_uid = find_uid(ex.issuer.uid or "")
    ex.issuer.uid = found or model_uid

    a = ex.issuer.address
    a.street, a.house_number = split_street(clean_text(a.street), clean_text(a.house_number))
    a.city = clean_text(a.city)

    # Grounding: the total must be printed somewhere. The model otherwise computes one
    # (subtotal + VAT) on invoices whose planted error is a missing total: 14 invented vs 2
    # true totals the OCR garbled, on train. merge_qr() restores a total the QR-bill proves.
    if ex.total is not None and round(ex.total, 2) not in numbers_in(text):
        ex.total = None

    if ex.due_on is None and ex.issued_on is not None and (days := terms_days(text)):
        ex.due_on = ex.issued_on + timedelta(days=days)

    if ex.payment.iban:
        ex.payment.iban = re.sub(r"\s", "", ex.payment.iban).upper()
    if ex.payment.reference:
        ref = re.sub(r"\s", "", ex.payment.reference).upper()
        ex.payment.reference = ref if (QRR_RE.fullmatch(ref) or RF_RE.fullmatch(ref)) else None
    return ex
