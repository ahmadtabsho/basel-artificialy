"""Issue date checked against the vendor's billing pattern in the company DB.

48 of the 140 vendors in `paid_invoices` (with 3+ paid invoices) always bill on the same day
of the month. When the date Apertus read falls on another day, it almost always took another
date of the page (delivery, order, period). If exactly one printed date within two months of
it falls on the vendor's day, that is the issue date. On train: 14 dates fixed, 3 broken.

The value is still a printed one (only a date found in the OCR text is used), so extraction
stays "what the invoice prints".
"""

from __future__ import annotations

import re
from datetime import date

from utils.models import InvoiceExtraction

from .decide import CompanyDB, norm

_MONTHS = [
    "jan january januar janvier gennaio janeiro enero",
    "feb february februar février fevrier febbraio fevereiro",
    "mar march märz maerz mars marzo março",
    "apr april avril aprile abril",
    "may mai maggio maio mayo",
    "jun june juni juin giugno junho",
    "jul july juli juillet luglio julho",
    "aug august août aout agosto",
    "sep sept september septembre settembre setembro",
    "oct october oktober octobre ottobre outubro",
    "nov november novembre novembro",
    "dec december dezember décembre decembre dicembre dezembro",
]
MONTH = {name: i + 1 for i, names in enumerate(_MONTHS) for name in names.split()}
MAX_DISTANCE_DAYS = 62


def _date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def dates_in(text: str) -> set[date]:
    """Every date printed as 21.01.2026, 21/01/26, 2026-01-21 or 21 janvier 2026."""
    found = set()
    for d, m, y in re.findall(r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b", text):
        y = int(y) + (2000 if int(y) < 100 else 0)
        found.add(_date(y, int(m), int(d)))
    for y, m, d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
        found.add(_date(int(y), int(m), int(d)))
    for d, name, y in re.findall(r"\b(\d{1,2})\.?\s+([^\W\d_]+)\.?\s+(20\d\d)\b", text):
        if (m := MONTH.get(name.lower())) is not None:
            found.add(_date(int(y), m, int(d)))
    found.discard(None)
    return found


def billing_day(ex: InvoiceExtraction, db: CompanyDB) -> int | None:
    vendor = db.by_uid.get(norm(ex.issuer.uid)) or db.by_iban.get(norm(ex.payment.iban))
    if not vendor:
        return None
    history = [p for p in db.paid if p["vendor_key"] == vendor["vendor_key"]]
    days = {date.fromisoformat(p["issued_on"]).day for p in history}
    return next(iter(days)) if len(history) >= 3 and len(days) == 1 else None


def fix_issue_date(ex: InvoiceExtraction, text: str, db: CompanyDB) -> InvoiceExtraction:
    day = billing_day(ex, db)
    if day is None or ex.issued_on is None or ex.issued_on.day == day:
        return ex
    near = [d for d in dates_in(text)
            if d.day == day and abs((d - ex.issued_on).days) <= MAX_DISTANCE_DAYS]
    if len(near) != 1:
        return ex
    ex = ex.model_copy(deep=True)
    ex.issued_on = near[0]  # the due date is left alone: shifting it with the issue date
    return ex               # was tried and cost more due dates than it fixed (0.943 -> 0.938)
