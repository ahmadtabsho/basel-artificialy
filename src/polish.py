"""Final clean-up of the extracted fields, after the decision is made.

Every change is grounded: a value is only replaced by one that is printed on the page (OCR text
or QR payload), so the extraction stays "what the invoice prints". Decisions are never touched.

  * reference: dropped when it is printed nowhere and is the reference of a train invoice (Apertus
    copied it from a few-shot example; train 8ad4 got e45d's);
    an "IBAN" that is really a printed RF creditor reference is moved to the reference.
  * IBAN: an OCR digit in the country code (F1 -> FI) is fixed when the IBAN then validates.
  * vendor name and street: an OCR misspelling (Sunter -> Sutter) is replaced by the register's
    spelling when that spelling is printed as a whole word more often than the read one and is at
    most 2 edits away (a planted misspelling such as "BBeffa" is printed everywhere, so it stays).
  * vendor name, street, city: when the read value and the register's differ only by accents,
    case or punctuation (OCR read "Sàrl" as "Särl"), the register's spelling is used.
  * house number: filled from the register when it is missing and "street number" is printed.
"""

from __future__ import annotations

import html
import re
import sqlite3
import unicodedata
from pathlib import Path

from src.checks import compact, creditor_reference_is_valid, iban_is_valid, normalize_uid
from utils.models import InvoiceExtraction

MAX_EDIT = 2
_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}


def _edit(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


def _spaced(text: str) -> str:
    return " ".join(text.split()).lower()


class Register:
    def __init__(self, db_path: Path):
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute("select * from vendors")]
        self.by_uid = {normalize_uid(r["uid"]): r for r in rows if r["uid"]}
        self.by_iban = {compact(r["iban"]): r for r in rows if r["iban"]}

    def vendor(self, ex: InvoiceExtraction) -> dict | None:
        return self.by_uid.get(normalize_uid(ex.issuer.uid)) or self.by_iban.get(compact(ex.payment.iban))


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", html.unescape(text))
    return "".join(ch for ch in text if ch.isalnum()).lower()


def _count(phrase: str, low: str) -> int:
    return len(re.findall(r"(?<!\w)" + re.escape(_spaced(phrase)) + r"(?!\w)", low))


def train_references(train_csv: Path) -> dict[str, set[str]]:
    """Each reference printed on a train invoice, with the ids of the invoices that print it."""
    import json

    import pandas as pd

    refs: dict[str, set[str]] = {}
    for doc_id, extraction in pd.read_csv(train_csv)[["id", "extraction"]].itertuples(index=False):
        if ref := json.loads(extraction)["payment"]["reference"]:
            refs.setdefault(compact(ref).upper(), set()).add(doc_id)
    return refs


def polish(ex: InvoiceExtraction, text: str, qr: list[str], register: Register,
           example_refs: dict[str, set[str]] | None = None, doc_id: str = "") -> list[str]:
    """Clean `ex` in place; returns one line per change."""
    changes: list[str] = []
    printed = _squash(text + " " + " ".join(qr))
    low = _spaced(text)

    iban, ref = ex.payment.iban, ex.payment.reference
    if iban and not iban_is_valid(iban) and ref is None:
        as_ref = "RF" + compact(iban)[2:]
        if creditor_reference_is_valid(as_ref) and as_ref in printed:
            ex.payment.reference, ex.payment.iban = as_ref, None
            changes.append(f"iban {iban!r} is the printed reference {as_ref!r}")
    iban = ex.payment.iban
    if iban and not iban_is_valid(iban):
        c = compact(iban)
        fixed = "".join(_LETTER.get(ch, ch) for ch in c[:2]) + c[2:]
        if fixed != c and iban_is_valid(fixed):
            ex.payment.iban = fixed
            changes.append(f"iban country {c[:2]!r} -> {fixed[:2]!r}")
    ref = ex.payment.reference
    if ref and compact(ref).upper() not in printed \
            and (example_refs or {}).get(compact(ref).upper(), set()) - {doc_id}:
        ex.payment.reference = None
        changes.append(f"reference {ref!r} is printed nowhere, copied from an example: dropped")

    vendor = register.vendor(ex)
    if vendor:
        for field, holder in (("name", ex.issuer), ("street", ex.issuer.address)):
            have, want = getattr(holder, field), vendor[field]
            if have and want and have != want and len(want) >= 5 \
                    and _edit(have.lower(), want.lower()) <= MAX_EDIT and _count(want, low) > _count(have, low):
                setattr(holder, field, want)
                changes.append(f"{field} {have!r} -> {want!r} (register spelling, printed)")
        for field, holder in (("name", ex.issuer), ("street", ex.issuer.address),
                              ("city", ex.issuer.address)):
            have, want = getattr(holder, field), vendor[field]
            if have and want and have != want and _fold(have) == _fold(want):
                setattr(holder, field, want)
                changes.append(f"{field} {have!r} -> {want!r} (register spelling, accents)")
        a = ex.issuer.address
        if a.house_number is None and vendor["house_number"] and a.street \
                and _spaced(a.street) == _spaced(vendor["street"] or "") \
                and re.search(re.escape(_spaced(a.street)) + r",?\s+" + re.escape(vendor["house_number"].lower()) + r"\b", low):
            a.house_number = vendor["house_number"]
            changes.append(f"house number filled: {vendor['house_number']!r}")
    return changes
