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
  * house number: filled from the register when it is missing and "street number" is printed,
    or, without a register entry, when exactly one number is printed right after the street.
  * currency: replaced when the code read is printed nowhere and exactly one other is printed.
  * invoice number: taken from the QR-bill message ("Invoice 00001") when it differs; on train the
    true number is in the message of all 230 QR-bills that carry one.
  * vendor name: taken from the QR-bill creditor when it differs (the QR is machine-read).
  * due date: issue date + the printed term ("30 giorni netto") when exactly one term is printed and
    the due date read is printed nowhere or equals the issue date.
  * issue date (src/issue_date.py): when the date read is a delivery or service date, the date
    printed after an issue-date label; or, for a vendor whose train invoices all fall on one day
    of the month, that day of the same month, with the due date at the vendor's usual term.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from src import issue_date
from src.checks import uid_is_valid, compact, creditor_reference_is_valid, iban_is_valid, normalize_uid
from utils.models import InvoiceExtraction

MAX_EDIT = 2
CURRENCY_MARKS = {"CHF": r"\bCHF\b|\bS?Fr\.", "EUR": r"\bEUR\b|€", "USD": r"\bUSD\b|US\$",
                  "GBP": r"\bGBP\b|£"}
TERM = re.compile(r"(\d{1,3})\s*(?:giorni|gg\.?|tage|tagen|jours|days|day|dagen)\b", re.I)
QR_NUMBER = re.compile(r"(?:invoice|rechnung|facture|fattura|nr\.?|n°|no\.?)\s*[:#]?\s*"
                       r"([A-Za-z0-9][\w/.\-]*\d[\w/.\-]*)", re.I)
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


def _qr_lines(qr: list[str]) -> list[str] | None:
    for payload in qr:
        lines = payload.replace("\r", "").split("\n")
        if len(lines) > 29 and lines[0] == "SPC":
            return lines
    return None


def _due_from_term(ex: InvoiceExtraction, text: str) -> list[str]:
    from src.vendor_dates import dates_in_text

    if ex.issued_on is None or ex.due_on is None:
        return []
    if ex.due_on in dates_in_text(text) and ex.due_on != ex.issued_on:  # due = issue with a term > 0 is a misread
        return []
    terms = {int(n) for n in TERM.findall(" ".join(text.split()))} - {0}
    if len(terms) != 1:
        return []
    due = ex.issued_on + timedelta(days=terms.pop())
    if due == ex.due_on:
        return []
    why = "the issue date" if ex.due_on == ex.issued_on else "printed nowhere"
    change = f"due_on {ex.due_on} -> {due} (issue date + printed term; {ex.due_on} is {why})"
    ex.due_on = due
    return [change]


def _printed_as_uid(uid: str, text: str) -> bool:
    """The UID's nine digits printed as a UID: in groups of three, not inside a longer number."""
    d = re.sub(r"\D", "", uid)
    if len(d) != 9:
        return True
    rx = re.compile(r"(?<!\d)" + r"[\s.\-]*".join([d[0:3], d[3:6], d[6:9]]) + r"(?![\s.\-]*\d)")
    return bool(rx.search(text))


_SUB_LABEL = re.compile(
    r"(total netto|netto|zwischensumme|nettobetrag|summe netto|total exkl|exkl\.? mwst|montant hors tva|total ht|"
    r"sous-total|hors tva|subtotal|sub-total|net total|total excl|excl\.? vat|totale imponibile|imponibile|"
    r"totale escl|subtotale|totale netto)", re.I)
_SUB_AMOUNT = re.compile(r"(?<![\d.,'’°])(\d{1,3}(?:[ '’°.,]\d{3})+|\d+)(?:[.,](\d{2}))?(?![\d])")
_VAT_RATES = (0.081, 0.026, 0.038, 0.077, 0.025, 0.037, 0.0, 0.2, 0.19, 0.21, 0.22, 0.17, 0.1, 0.055, 0.07, 0.16,
              0.23, 0.13, 0.06)


def _confirmed_subtotal(total: float, texts: list[str]) -> float | None:
    """An amount printed after a subtotal label that gives the total through one VAT rate, to the cent.

    OCR sometimes prints a thousands mark as "°" ("Total netto 1°350.00 CHF", test 8003), and the
    amount is then dropped; the second read has it clean. Used only when the subtotal is empty.
    """
    found = set()
    for text in texts:
        for line in text.splitlines():
            if not (m := _SUB_LABEL.search(line)):
                continue
            for a in _SUB_AMOUNT.finditer(line[m.end():]):
                value = float(re.sub(r"[ '’°.,]", "", a.group(1)) + ("." + a.group(2) if a.group(2) else ""))
                if 0 < value <= total and any(abs(round(value * (1 + r), 2) - total) < 0.011 for r in _VAT_RATES):
                    found.add(round(value, 2))
    return found.pop() if len(found) == 1 else None


def _count(phrase: str, low: str) -> int:
    return len(re.findall(r"(?<!\w)" + re.escape(_spaced(phrase)) + r"(?!\w)", low))


def train_dates(train_csv: Path) -> dict[str, list[tuple[str, date, date | None]]]:
    """Per IBAN, the (id, issue date, due date) of each train invoice, from the labels."""
    import pandas as pd

    history: dict[str, list[tuple[str, date, date | None]]] = {}
    for doc_id, extraction in pd.read_csv(train_csv)[["id", "extraction"]].itertuples(index=False):
        e = json.loads(extraction)
        if e["payment"]["iban"] and e["issued_on"]:
            due = date.fromisoformat(e["due_on"]) if e["due_on"] else None
            history.setdefault(compact(e["payment"]["iban"]), []).append(
                (doc_id, date.fromisoformat(e["issued_on"]), due))
    return history


def _billing_day(ex: InvoiceExtraction, text: str, history, doc_id: str) -> list[str]:
    """Same month, vendor's billing day, when the date read is a delivery or service date."""
    past = [h for h in history.get(compact(ex.payment.iban), []) if h[0] != doc_id]
    days = {h[1].day for h in past}
    if len(past) < 2 or len(days) != 1 or ex.issued_on is None:
        return []
    day, read = days.pop(), ex.issued_on
    if read.day == day or read not in issue_date.delivery_dates(text):
        return []
    if read in issue_date.labelled_issue_dates(text):  # printed as the issue date: the page wins
        return []
    try:
        new = read.replace(day=day)
    except ValueError:
        return []
    if new < read:
        return []
    changes = [f"issued_on {read} -> {new} (vendor bills on day {day}; {read} is a delivery date)"]
    ex.issued_on = new
    terms = {(h[2] - h[1]).days for h in past if h[2]}
    if len(terms) == 1 and (due := new + timedelta(days=terms.pop())) != ex.due_on:
        changes.append(f"due_on {ex.due_on} -> {due} (vendor's usual term)")
        ex.due_on = due
    return changes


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
           example_refs: dict[str, set[str]] | None = None, doc_id: str = "",
           history: dict | None = None, second_text: str = "") -> list[str]:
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

    flat = " ".join(text.split())
    a = ex.issuer.address
    if a.house_number is None and a.street:
        found = set(re.findall(re.escape(a.street) + r",?\s+(\d{1,4}[a-zA-Z]?)\b", flat))
        if len(found) == 1:
            a.house_number = found.pop()
            changes.append(f"house number {a.house_number!r} printed after the street")

    if ex.currency:
        count = {code: len(re.findall(mark, flat)) for code, mark in CURRENCY_MARKS.items()}
        printed_codes = [code for code, n in count.items() if n]
        if count.get(ex.currency, 0) == 0 and len(printed_codes) == 1:
            changes.append(f"currency {ex.currency} -> {printed_codes[0]} (only one printed)")
            ex.currency = printed_codes[0]

    if (labelled := issue_date.fix_issue_date(ex.issued_on, text)) is not None:
        changes.append(f"issued_on {ex.issued_on} -> {labelled} (labelled issue date)")
        ex.issued_on = labelled
    if (column := issue_date.column_issue_date(text)) is not None and column != ex.issued_on:
        changes.append(f"issued_on {ex.issued_on} -> {column} (under the issue-date label of a column table)")
        ex.issued_on = column
    for field, new in issue_date.missed_line_dates(text, second_text).items():
        if getattr(ex, field) != new:
            changes.append(f"{field} {getattr(ex, field)} -> {new} (labelled on a line only the second read found)")
            setattr(ex, field, new)
    if (uid := ex.issuer.uid) and not uid_is_valid(uid) and not _printed_as_uid(uid, text + "\n" + second_text):
        # Fails its check digits and no read prints it as a UID: made up (test 9252 builds it from IBAN digits).
        changes.append(f"issuer.uid {uid} -> None (printed in no read and fails its check digits)")
        ex.issuer.uid = None
    if ex.subtotal is None and ex.total and (sub := _confirmed_subtotal(float(ex.total), [text, second_text])):
        changes.append(f"subtotal None -> {sub} (labelled amount; x VAT rate = the total)")
        ex.subtotal = sub
    changes += _billing_day(ex, text, history or {}, doc_id)
    changes += _due_from_term(ex, text)

    if (lines := _qr_lines(qr)) is not None:
        if (m := QR_NUMBER.search(lines[29])) and (number := m.group(1).rstrip(".")) != ex.number:
            changes.append(f"number {ex.number!r} -> {number!r} (QR-bill message {lines[29]!r})")
            ex.number = number
        if lines[5] and ex.issuer.name and lines[5] != ex.issuer.name:
            changes.append(f"name {ex.issuer.name!r} -> {lines[5]!r} (QR-bill creditor)")
            ex.issuer.name = lines[5]
    return changes
