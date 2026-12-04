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


# OCR reads the Swiss thousands apostrophe as other quote marks (5′267.65 is U+2032), and
# typesetting uses thin / no-break spaces as separators.
APOSTROPHES = str.maketrans({c: "'" for c in "\u2019\u2032\u2018\u00b4`\u02bc"}
                            | {c: " " for c in "\u2009\u202f\u00a0"})
COLUMN_GAP = re.compile(r"[ \t]{2,}")  # two spaces or more separate table cells, not digits


def numbers_in(text: str) -> set[float]:
    """Every amount printed in the text, read in each plausible notation
    (1'234.50, 1.234,50, 1,234.50, 1 234,50, 235.-).

    A number is never read across a column gap: on wide text-layer PDFs
    "173.160,00           14.025,96" is two amounts, not one.
    """
    text = COLUMN_GAP.sub("\n", text.translate(APOSTROPHES))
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


def normalize(ex: InvoiceExtraction, text: str) -> InvoiceExtraction:
    ex = ex.model_copy(deep=True)
    ex.issuer.name = clean_text(ex.issuer.name)
    ex.number = clean_text(ex.number)
    if ex.number and not re.search(r"\d", ex.number):  # "Facture", "Invoice": a label, not a number
        ex.number = None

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
