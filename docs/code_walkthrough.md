# Code walkthrough: To pay, or not to pay

Every file written for this project, with **its full code** and what it does. The code is copied
from the repository at commit `cb96760`; `utils/` and `tests/scoring_test.py`
are the organisers' and are not repeated here.

## Contents

1. [The big picture](#1-the-big-picture)
2. [What the data showed](#2-what-the-data-showed)
3. [Results so far](#3-results-so-far)
4. [The code, file by file](#4-the-code-file-by-file)
5. [Configuration and build files](#5-configuration-and-build-files)
6. [How to run](#6-how-to-run)

## 1. The big picture

The task: read each invoice PDF (German, French, Italian or English; generated PDF, scan or phone
photo), return its fields as a JSON object, and decide `pay` or `not_pay`. The leaderboard score is
**extraction accuracy × balanced accuracy of the decisions**.

```
 PDF ──► 1. OCR (Docling + RapidOCR, GPU) ─────────────► text (Markdown)       tools/document.py
     └─► 2. QR code (pypdfium2 + zxing-cpp) ───────────► exact IBAN/amount/ref  tools/qr.py
                         │
                         ▼
         3. Extraction: Apertus 70B via the Keera gateway                      tools/extract.py
            strict JSON schema + 2 similar train invoices as examples           tools/examples.py
            + sanity feedback; every answer cached on disk                      llm.py
                         │
                         ▼
         4. Repairs and guards: miscopied IBAN/reference/UID, invented values   pipeline.py
                         │                                                       checks.py
                         ▼
         5. Checks against the company database → one row of flags              features.py, db.py
                         │
                         ▼
         6. Decision: hard rules → not_pay; otherwise TabPFN v2 on the flags     decide.py
                         │
                         ▼
         7. submission.csv (id, extraction, disposition) + audit log            pipeline.py
```

Two principles run through the code:

- **The model reads, the code checks.** Apertus is good at reading messy text; it is bad at
  comparing 27-digit numbers or adding amounts. So comparisons, check digits and arithmetic are
  plain Python, and every decision can be traced to a named check with its evidence.
- **Never correct what the invoice prints.** The score compares the extraction with what is
  printed, even when it is wrong (a wrong total is the right extraction). The code only mends
  values the *model* miscopied, using values that are printed in the same document.

## 2. What the data showed

- `elsinore.sqlite` has **no pay/not_pay labels**: it holds `vendors` (140, mostly incomplete
  records), `blacklist` (20, with reasons) and `paid_invoices` (632 past payments). The labels are
  only in `train.csv` (232 `not_pay`, 168 `pay` of 400).
- On the correct extractions of train, 15 checks each refuse **only** `not_pay` invoices; together
  they explain 218 of the 232 refusals (balanced accuracy 0.97, no good invoice refused). The rest
  are mostly arithmetic printed wrong (net + VAT ≠ total, VAT ≠ rate × base).
- A misspelt vendor name or a different street appears **only on invoices to pay**: not a reason.
- 11 refused invoices print a UID **one digit away from a real vendor's**: a lookalike fraud, so a
  UID is never "corrected" towards the database.
- 358 of 400 train and 182 of 200 test PDFs have **no text layer** (scans, photos): OCR quality
  matters most.

## 3. Results so far

| Run | Extraction | Balanced accuracy | Product |
|---|---|---|---|
| Decision alone, correct extractions, 5-fold CV | — | 0.970 | — |
| 20 train invoices, first run | 0.84 | 0.57 | 0.48 |
| 20 train, page headers and footers kept | ~0.90 | 0.90 | 0.81 |
| 20 train, prompt fixes + guards + few-shot examples | 0.98 | 0.95 | 0.94 |
| 400 train invoices | 0.970 | 0.914 | 0.886 |
| 400 train, text inside pictures exported | 0.977 | 0.934 | 0.913 |
| 400 train, unshown values dropped, classifier on real extractions | 0.980 | 0.951 | 0.931 |
| 400 train, amounts read again when they do not add up | 0.980 | 0.962 | 0.943 |
| **400 train, `reference_invalid` only a feature** | **0.980** | **0.965** | **0.946** |
| **Leaderboard (test)** | | | **0.95035** |

A step-by-step explanation with a worked example is in [`working.md`](../working.md).

## 4. The code, file by file

### 4.1 `src/invoice_triage/__init__.py` (2 lines)

The package marker. `src/` is on the import path (see `pyproject.toml`: `dev-mode-dirs`), so
`import invoice_triage` works from anywhere in the environment.

```python
"""Invoice triage for Elsinore Research AG: read an invoice, check it, decide pay / not_pay."""
```

### 4.2 `src/invoice_triage/config.py` (37 lines)

**Settings of a run, all from the environment.** It loads `.env` (Git ignores it, so the gateway
key never enters the repository) and defines the paths every other module uses:

- `DATA_DIR`: the competition data (`data/` locally, `/kaggle/input/...` on Kaggle).
- `CACHE_DIR`: where OCR results, QR codes and model answers are cached.
- `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY`: the Apertus gateway, the names the README requires.
- `RANDOM_SEED`: one seed for everything (TabPFN, cross-validation folds, the model calls).

```python
"""Paths and settings of a run, read from the environment (and `.env`, which Git ignores)."""

import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv

REPOSITORY_DIR = Path(__file__).resolve().parents[2]
load_dotenv(REPOSITORY_DIR / ".env")

DATA_DIR = Path(os.environ.get("DATA_DIR", REPOSITORY_DIR / "data"))
DATABASE_PATH = DATA_DIR / "elsinore.sqlite"
TRAIN_LABELS_PATH = DATA_DIR / "train.csv"
CACHE_DIR = Path(os.environ.get("CACHE_DIR", REPOSITORY_DIR / "cache"))
EXPERIMENT_LOG_PATH = REPOSITORY_DIR / "experiments" / "log.jsonl"

LLM_NAME = os.environ.get("LLM_NAME", "apertus-v1-5-70b")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://gateway.keera.ch/api/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")

RANDOM_SEED = 0


def git_commit() -> str:
    """The short id of the checked-out commit, for the experiment log."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=REPOSITORY_DIR,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
```

### 4.3 `src/invoice_triage/checks.py` (151 lines)

**Deterministic checks of single values.** Nothing here changes a value; it says whether one is valid.

- `iban_is_valid`: the ISO 13616 mod-97 check of an IBAN.
- `uid_is_valid`: the mod-11 check digit of a Swiss UID (`CHE-123.456.789`), weights 5,4,3,2,7,6,5,4.
- `qr_reference_is_valid`: the recursive mod-10 check digit of a 27-digit Swiss QR reference.
- `creditor_reference_is_valid`: the ISO 11649 mod-97 check of an `RF…` reference.
- `is_qr_iban`: a QR-IBAN (institution id 30000–31999) must be paired with a QR reference.
- `reference_kind`: `none`, `qrr`, `scor` or `other`. In train a reference is only ever one of the
  first three, so `other` means a misread.
- `valid_ibans_in`, `valid_qr_references_in`, `valid_vendor_uids_in`: every valid value printed
  in a text. These are the candidates for mending a miscopied value. `valid_vendor_uids_in` skips
  `RECIPIENT_UID`, Elsinore's own UID, which some invoices print as the customer's VAT number.
- `repair_copied_value`: mends a value **the model miscopied**. A valid value is kept. An invalid
  one is replaced only by the *one* valid printed value that starts with it (a dropped last
  character) or differs by one character (a misread one).

```python
"""Deterministic checks of single values: check digits and the ways a value is written.

None of these change what an invoice prints; they only say whether a value is valid.
"""

import re

from utils.constants import UID_VAT_SUFFIX

# Swiss UID check digit: weights of the first eight digits, modulo 11.
_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)
# Swiss QR reference: recursive modulo 10 table.
_QRR_TABLE = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)
# A QR-IBAN carries an institution id (IID) between these bounds.
_QR_IID_RANGE = range(30000, 32000)


def compact(value: str | None) -> str:
    """The value without any whitespace, upper-cased; empty for None."""
    return "".join((value or "").split()).upper()


def normalize_uid(uid: str | None) -> str:
    """A UID written one way: single spaces, no trailing tax name (MWST, TVA, IVA, VAT)."""
    return UID_VAT_SUFFIX.sub("", " ".join((uid or "").split())).upper()


def _mod97(text: str) -> int:
    return int("".join(str(int(character, 36)) for character in text)) % 97


def iban_is_valid(iban: str | None) -> bool:
    """Whether an IBAN passes its ISO 13616 mod-97 check."""
    value = compact(iban)
    if len(value) < 15 or not value.isalnum() or not value[:2].isalpha():
        return False
    return _mod97(value[4:] + value[:4]) == 1


def is_qr_iban(iban: str | None) -> bool:
    """Whether a Swiss/Liechtenstein IBAN is a QR-IBAN, which must carry a QR reference."""
    value = compact(iban)
    return value[:2] in {"CH", "LI"} and value[4:9].isdigit() and int(value[4:9]) in _QR_IID_RANGE


def uid_is_valid(uid: str | None) -> bool:
    """Whether a Swiss UID (CHE-123.456.789) passes its mod-11 check digit."""
    value = normalize_uid(uid)
    if not value.startswith("CHE"):
        return False
    digits = [int(character) for character in value if character.isdigit()]
    if len(digits) != 9:
        return False
    check = 11 - sum(w * d for w, d in zip(_UID_WEIGHTS, digits[:8], strict=True)) % 11
    check = 0 if check == 11 else check
    return check != 10 and check == digits[8]


def qr_reference_is_valid(reference: str | None) -> bool:
    """Whether a 27-digit Swiss QR reference passes its recursive mod-10 check digit."""
    value = compact(reference)
    if len(value) != 27 or not value.isdigit():
        return False
    carry = 0
    for character in value[:-1]:
        carry = _QRR_TABLE[(carry + int(character)) % 10]
    return (10 - carry) % 10 == int(value[-1])


def creditor_reference_is_valid(reference: str | None) -> bool:
    """Whether an ISO 11649 creditor reference (RF…) passes its mod-97 check."""
    value = compact(reference)
    if not value.startswith("RF") or len(value) < 5 or not value.isalnum():
        return False
    return _mod97(value[4:] + value[:4]) == 1


_IBAN_CANDIDATE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_QRR_CANDIDATE = re.compile(r"\b\d{2}(?:[ ]?\d){25}\b")


def valid_ibans_in(text: str) -> list[str]:
    """Every IBAN printed in a text that passes its check digits, compacted, in order."""
    found: list[str] = []
    for match in _IBAN_CANDIDATE.finditer(text.upper()):
        candidate = compact(match.group())
        # A match may run into the next word: try the longest valid prefix.
        for end in range(len(candidate), 14, -1):
            if iban_is_valid(candidate[:end]):
                if candidate[:end] not in found:
                    found.append(candidate[:end])
                break
    return found


def valid_qr_references_in(text: str) -> list[str]:
    """Every 27-digit QR reference printed in a text that passes its check digit."""
    found: list[str] = []
    for match in _QRR_CANDIDATE.finditer(text):
        candidate = compact(match.group())
        if qr_reference_is_valid(candidate) and candidate not in found:
            found.append(candidate)
    return found


_UID_CANDIDATE = re.compile(r"CHE[-\s]?\d{3}[.\s]?\d{3}[.\s]?\d{3}")
# The recipient's own UID, printed on some invoices as the customer's VAT number.
RECIPIENT_UID = "CHE-030.006.295"


def valid_vendor_uids_in(text: str) -> list[str]:
    """Every valid Swiss UID printed in a text, but the recipient's, as CHE-123.456.789."""
    found: list[str] = []
    for match in _UID_CANDIDATE.finditer(text.upper()):
        digits = "".join(character for character in match.group() if character.isdigit())
        uid = f"CHE-{digits[:3]}.{digits[3:6]}.{digits[6:]}"
        if uid_is_valid(uid) and uid != RECIPIENT_UID and uid not in found:
            found.append(uid)
    return found


def repair_copied_value(value: str | None, valid_candidates: list[str], is_valid) -> str | None:
    """Mend a value the model miscopied from the text, never one the invoice misprints.

    A value that passes its check is kept. One that fails is replaced only when exactly one valid
    value printed in the text is close to it (it starts with the value, or differs by one
    character), which is what a dropped or misread character looks like.
    """
    if not value or is_valid(value):
        return value
    target = compact(value)
    close = [
        candidate
        for candidate in valid_candidates
        if candidate.startswith(target)
        or (len(candidate) == len(target) and sum(a != b for a, b in zip(candidate, target)) == 1)
    ]
    return close[0] if len(close) == 1 else value


def reference_kind(reference: str | None) -> str:
    """`none`, `qrr`, `scor` or `other`: which kind of payment reference is printed."""
    value = compact(reference)
    if not value:
        return "none"
    if value.startswith("RF"):
        return "scor"
    if value.isdigit() and len(value) == 27:
        return "qrr"
    return "other"
```

### 4.4 `src/invoice_triage/db.py` (91 lines)

**Read-only access to the company database.** The SQLite file is opened with `mode=ro` (the dump
is never modified) and loaded once into memory:

- `vendor(uid)`: the vendor master record for a UID, or `None` (unknown vendor).
- `paid_invoices(vendor)`: the vendor's past payments, for duplicates and amount history.
- `blacklist_hits(name, uid, iban)`: blacklist entries sharing the name, the UID or the IBAN.

UIDs and IBANs are compared in one normal form (`checks.normalize_uid`, `checks.compact`), so
spacing and a trailing `MWST` do not matter.

```python
"""Read-only access to the company records: vendors, blacklist, paid invoices."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .checks import compact, normalize_uid
from .config import DATABASE_PATH


@dataclass(frozen=True)
class Vendor:
    """A vendor of the master data; any field but the UID may be unknown (None)."""

    vendor_key: int
    uid: str
    name: str | None
    iban: str | None
    street: str | None
    house_number: str | None
    zip: str | None
    city: str | None
    country: str | None


@dataclass(frozen=True)
class PaidInvoice:
    invoice_number: str
    issued_on: str
    total: float
    currency: str
    paid_on: str


@dataclass(frozen=True)
class BlacklistEntry:
    name: str
    uid: str
    iban: str
    reason: str


class CompanyDatabase:
    """The dump of the company database, opened read-only and loaded once into memory."""

    def __init__(self, path: Path = DATABASE_PATH) -> None:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            vendors = [
                Vendor(*row)
                for row in connection.execute(
                    "SELECT vendor_key, uid, name, iban, street, house_number, zip, city, country "
                    "FROM vendors"
                )
            ]
            self.blacklist = [
                BlacklistEntry(*row)
                for row in connection.execute("SELECT name, uid, iban, reason FROM blacklist")
            ]
            paid_rows = connection.execute(
                "SELECT vendor_key, invoice_number, issued_on, total, currency, paid_on "
                "FROM paid_invoices ORDER BY vendor_key, issued_on, invoice_number"
            ).fetchall()
        finally:
            connection.close()

        self._vendor_by_uid = {normalize_uid(vendor.uid): vendor for vendor in vendors}
        self._paid_by_vendor: dict[int, list[PaidInvoice]] = {}
        for vendor_key, *fields in paid_rows:
            self._paid_by_vendor.setdefault(vendor_key, []).append(PaidInvoice(*fields))

    def vendor(self, uid: str | None) -> Vendor | None:
        return self._vendor_by_uid.get(normalize_uid(uid))

    def paid_invoices(self, vendor: Vendor | None) -> list[PaidInvoice]:
        return self._paid_by_vendor.get(vendor.vendor_key, []) if vendor else []

    def blacklist_hits(
        self, name: str | None, uid: str | None, iban: str | None
    ) -> list[BlacklistEntry]:
        """The blacklist entries that share the name, the UID or the IBAN of an invoice."""
        name_key = " ".join((name or "").lower().split())
        uid_key, iban_key = normalize_uid(uid), compact(iban)
        return [
            entry
            for entry in self.blacklist
            if (name_key and " ".join(entry.name.lower().split()) == name_key)
            or (uid_key and normalize_uid(entry.uid) == uid_key)
            or (iban_key and compact(entry.iban) == iban_key)
        ]
```

### 4.5 `src/invoice_triage/features.py` (240 lines)

**One invoice → one row of flags.** This is where the database is used. Each flag is `True` when
a check **fails** (a reason not to pay), `False` when it passes, `None` when it cannot be decided
(for example, the vendor's registered IBAN is unknown). Every failure also writes a sentence to
`evidence`, for the audit log.

| Flag | What fails it |
|---|---|
| `vendor_unknown` | the UID is not in `vendors` |
| `uid_invalid`, `iban_invalid` | check digits wrong, or value missing |
| `blacklisted` | name, UID or IBAN on the blacklist |
| `iban_not_registered` | the vendor has a registered IBAN and this one differs |
| `iban_country_differs` | IBAN country ≠ address country |
| `number_missing` | no invoice number |
| `reference_invalid`, `qrr_without_qr_iban`, `qr_iban_without_qrr` | reference check digits or pairing |
| `duplicate_paid`, `same_amount_and_date_paid`, `same_amount_paid` | already in `paid_invoices` |
| `duplicate_in_batch` | the same vendor + number twice among the invoices being processed |
| `amounts_missing`, `vat_ratio_implausible` | no total or subtotal; total/subtotal − 1 outside 0–20% |
| `vat_sum_mismatch` | net + printed VAT ≠ total |
| `vat_rate_mismatch` | a printed VAT amount ≠ its rate × its base |
| `line_items_mismatch` | line items do not add up to the net total |
| `due_before_issue` | due date before issue date |

Numeric features for the classifier: `name_similarity` (to the registered name),
`log_total_vs_vendor_median` (how unusual the amount is for this vendor), `paid_history_count`,
`payment_term_days`.

`ExtractionExtras` holds values that are **read but not scored**: the VAT lines, the VAT total
and the line-item amounts. The line-item **sum is computed in Python** (`line_items_total`),
because the model added them up wrongly when asked.

```python
"""Turn one extracted invoice into flags: what the company records and the invoice itself say about it.

Each flag is True when the check *fails* (a reason not to pay), False when it passes, and None when
it cannot be decided (e.g. the vendor's registered IBAN is unknown). Flags feed both the hard rules
and the tabular classifier; the evidence strings feed the Apertus judge and the audit log.
"""

import math
from collections import Counter
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from utils.models import InvoiceExtraction

from . import checks
from .db import CompanyDatabase

# The VAT rates an invoice of this world may print (CH now and before 2024, and the reduced ones).
KNOWN_VAT_RATES = (0.0, 0.081, 0.026, 0.038, 0.077, 0.025, 0.037)
AMOUNT_TOLERANCE = 0.011  # one cent of rounding, plus float noise
MAX_PLAUSIBLE_VAT_RATIO = 0.2


class VatLine(BaseModel):
    """One line of the VAT summary an invoice prints: rate, base and amount."""

    rate_percent: float | None = None
    base: float | None = None
    amount: float | None = None


class ExtractionExtras(BaseModel):
    """Values read off the invoice that are not scored but are needed to check its arithmetic."""

    vat_lines: list[VatLine] = Field(default_factory=list)
    vat_total: float | None = Field(default=None, description="Total VAT amount printed.")
    line_item_amounts: list[float] = Field(
        default_factory=list,
        description="The amount (line total, net) of each line item, as printed, in order.",
    )

    @property
    def line_items_total(self) -> float | None:
        """The sum of the line items, computed here: a model is not trusted to add."""
        return round(sum(self.line_item_amounts), 2) if self.line_item_amounts else None


class InvoiceFlags(BaseModel):
    """The result of every check on one invoice."""

    vendor_unknown: bool
    uid_invalid: bool
    iban_invalid: bool
    blacklisted: bool
    iban_not_registered: bool | None
    iban_country_differs: bool | None
    number_missing: bool
    reference_invalid: bool | None
    qrr_without_qr_iban: bool
    qr_iban_without_qrr: bool
    duplicate_paid: bool | None
    same_amount_and_date_paid: bool | None
    same_amount_paid: bool | None
    duplicate_in_batch: bool
    amounts_missing: bool
    vat_ratio_implausible: bool | None
    vat_sum_mismatch: bool | None
    vat_rate_mismatch: bool | None
    line_items_mismatch: bool | None
    due_before_issue: bool | None
    name_similarity: float | None
    log_total_vs_vendor_median: float | None
    paid_history_count: int
    payment_term_days: int | None
    evidence: list[str] = Field(default_factory=list)

    def failed(self) -> list[str]:
        """The names of the boolean checks that failed."""
        return [
            name for name, value in self.model_dump(exclude={"evidence"}).items() if value is True
        ]

    def as_features(self) -> dict[str, float]:
        """The flags as numbers for a tabular model; an undecided check is NaN."""
        values = self.model_dump(exclude={"evidence"})
        return {name: math.nan if value is None else float(value) for name, value in values.items()}


def batch_keys(extractions: Sequence[InvoiceExtraction]) -> Counter[tuple[str, str]]:
    """How often each (vendor UID, invoice number) appears in a batch of invoices."""
    return Counter(_duplicate_key(extraction) for extraction in extractions if extraction.number)


def _duplicate_key(extraction: InvoiceExtraction) -> tuple[str, str]:
    return checks.normalize_uid(extraction.issuer.uid), checks.compact(extraction.number)


def _differs(printed: object, registered: object) -> bool | None:
    """Whether a printed value differs from the registered one; None if either is unknown."""
    if printed is None or registered is None:
        return None
    return " ".join(str(printed).lower().split()) != " ".join(str(registered).lower().split())


def compute_flags(
    extraction: InvoiceExtraction,
    database: CompanyDatabase,
    batch_counts: Counter[tuple[str, str]] | None = None,
    extras: ExtractionExtras | None = None,
) -> InvoiceFlags:
    """Run every check on one invoice."""
    evidence: list[str] = []
    issuer, payment = extraction.issuer, extraction.payment
    vendor = database.vendor(issuer.uid)
    history = database.paid_invoices(vendor)
    iban = checks.compact(payment.iban)

    if vendor is None:
        evidence.append(f"UID {issuer.uid!r} is not in the vendor master data.")
    blacklist_hits = database.blacklist_hits(issuer.name, issuer.uid, payment.iban)
    for hit in blacklist_hits:
        evidence.append(f"Blacklisted ({hit.reason}): {hit.name}, {hit.uid}, {hit.iban}.")

    iban_not_registered = None
    if vendor is not None and vendor.iban and iban:
        iban_not_registered = checks.compact(vendor.iban) != iban
        if iban_not_registered:
            evidence.append(f"IBAN {iban} differs from the registered IBAN {vendor.iban}.")

    country = issuer.address.country.value if issuer.address.country else None
    iban_country_differs = None if not iban or not country else iban[:2] != country
    if iban_country_differs:
        evidence.append(f"IBAN country {iban[:2]} differs from the address country {country}.")

    kind = checks.reference_kind(payment.reference)
    reference_invalid = {
        "none": None,
        "qrr": not checks.qr_reference_is_valid(payment.reference),
        "scor": not checks.creditor_reference_is_valid(payment.reference),
        "other": None,
    }[kind]
    qr_iban = checks.is_qr_iban(iban)

    number_key = checks.compact(extraction.number)
    duplicate_paid = same_amount_paid = same_amount_and_date_paid = None
    if vendor is not None:
        duplicate_paid = any(checks.compact(p.invoice_number) == number_key for p in history)
        total = extraction.total
        same_amount = [p for p in history if total is not None and abs(p.total - total) < 0.005]
        same_amount_paid = bool(same_amount)
        issued = extraction.issued_on.isoformat() if extraction.issued_on else None
        same_amount_and_date_paid = any(p.issued_on == issued for p in same_amount)
        if duplicate_paid:
            evidence.append(f"Invoice number {extraction.number} of this vendor is already paid.")
        if same_amount_and_date_paid:
            evidence.append("An invoice with the same total and issue date is already paid.")

    duplicate_in_batch = bool(
        extraction.number and batch_counts and batch_counts[_duplicate_key(extraction)] > 1
    )

    subtotal, total = extraction.subtotal, extraction.total
    amounts_missing = subtotal is None or total is None
    vat_ratio_implausible = None
    if not amounts_missing and subtotal:
        ratio = total / subtotal - 1
        vat_ratio_implausible = not (-AMOUNT_TOLERANCE <= ratio <= MAX_PLAUSIBLE_VAT_RATIO)

    vat_sum_mismatch = vat_rate_mismatch = line_items_mismatch = None
    if extras is not None:
        if extras.vat_total is not None and not amounts_missing:
            vat_sum_mismatch = abs(subtotal + extras.vat_total - total) > AMOUNT_TOLERANCE
            if vat_sum_mismatch:
                evidence.append(f"Net {subtotal} + VAT {extras.vat_total} != total {total}.")
        decidable = [
            line
            for line in extras.vat_lines
            if None not in (line.rate_percent, line.base, line.amount)
        ]
        if decidable:
            vat_rate_mismatch = any(
                abs(line.base * line.rate_percent / 100 - line.amount) > 0.05 for line in decidable
            )
            if vat_rate_mismatch:
                evidence.append("A printed VAT amount does not match its rate times its base.")
        if extras.line_items_total is not None and subtotal is not None:
            line_items_mismatch = abs(extras.line_items_total - subtotal) > AMOUNT_TOLERANCE
            if line_items_mismatch:
                evidence.append(
                    f"Line items sum to {extras.line_items_total}, the net total is {subtotal}."
                )

    issued, due = extraction.issued_on, extraction.due_on
    median_paid = _median([p.total for p in history])

    return InvoiceFlags(
        vendor_unknown=vendor is None,
        uid_invalid=not checks.uid_is_valid(issuer.uid),
        iban_invalid=not checks.iban_is_valid(payment.iban),
        blacklisted=bool(blacklist_hits),
        iban_not_registered=iban_not_registered,
        iban_country_differs=iban_country_differs,
        number_missing=not extraction.number,
        reference_invalid=reference_invalid,
        qrr_without_qr_iban=kind == "qrr" and not qr_iban,
        qr_iban_without_qrr=qr_iban and kind != "qrr",
        duplicate_paid=duplicate_paid,
        same_amount_and_date_paid=same_amount_and_date_paid,
        same_amount_paid=same_amount_paid,
        duplicate_in_batch=duplicate_in_batch,
        amounts_missing=amounts_missing,
        vat_ratio_implausible=vat_ratio_implausible,
        vat_sum_mismatch=vat_sum_mismatch,
        vat_rate_mismatch=vat_rate_mismatch,
        line_items_mismatch=line_items_mismatch,
        due_before_issue=None if not (issued and due) else due < issued,
        name_similarity=(
            fuzz.ratio(issuer.name.lower(), vendor.name.lower()) / 100
            if vendor and vendor.name and issuer.name
            else None
        ),
        log_total_vs_vendor_median=(
            math.log(total / median_paid) if total and total > 0 and median_paid else None
        ),
        paid_history_count=len(history),
        payment_term_days=(due - issued).days if isinstance(issued, date) and due else None,
        evidence=evidence,
    )


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
```

### 4.6 `src/invoice_triage/decide.py` (140 lines)

**The decision.**

1. **Hard rules** (`HARD_RULES`): checks that refused no invoice to pay in train. If one fails,
   the answer is `not_pay`, decided by a named rule. `vat_rate_mismatch` and `line_items_mismatch`
   are kept out on purpose: they depend on reading many numbers right, and one missed line item
   would refuse a good invoice, so they are only classifier features. `reference_invalid` too:
   it never fires on the correct train extractions and only refused a good invoice by a misread.
2. **Classifier** for what the rules let through: `TabPFN v2` by default. TabPFN learns *in
   context*: `fit()` only stores the labelled rows (the train invoices' flags), and a pretrained
   transformer reads them together with the new row to give P(not_pay). No weights change.
   v2 is used because its weights need no licence login. `logreg` and `tree` are baselines to
   compare with. `device="auto"` uses the GPU when there is one.

`DecisionModel(hard_rules=...)` takes another rule set, so `evaluate.py` can compare them.

```python
"""The pay / not_pay decision: hard rules first, then a tabular classifier on the flags."""

from collections.abc import Sequence

import numpy as np
from pydantic import BaseModel

from utils.constants import Disposition

from .config import RANDOM_SEED
from .features import InvoiceFlags

# Checks whose failure alone refuses an invoice. Each must refuse no invoice to pay in train
# (see `python -m invoice_triage.evaluate`, which reports every rule's hits per class).
# `vat_rate_mismatch` and `line_items_mismatch` depend on reading many numbers right, so they
# are only features of the classifier until a run on extracted train shows them safe.
# `reference_invalid` refuses no invoice on the correct train extractions and caught no refused
# one on a full run, where it refused one to pay (a misread reference): a feature only.
HARD_RULES: tuple[str, ...] = (
    "vendor_unknown",
    "uid_invalid",
    "iban_invalid",
    "blacklisted",
    "iban_not_registered",
    "iban_country_differs",
    "number_missing",
    "qrr_without_qr_iban",
    "qr_iban_without_qrr",
    "duplicate_paid",
    "same_amount_and_date_paid",
    "duplicate_in_batch",
    "amounts_missing",
    "vat_ratio_implausible",
    "vat_sum_mismatch",
    "due_before_issue",
)


class Decision(BaseModel):
    disposition: Disposition
    not_pay_probability: float | None
    hard_rule_hits: list[str]
    decided_by: str


def hard_rule_hits(flags: InvoiceFlags, rules: Sequence[str] = HARD_RULES) -> list[str]:
    failed = set(flags.failed())
    return [rule for rule in rules if rule in failed]


def feature_matrix(flags: Sequence[InvoiceFlags]) -> tuple[np.ndarray, list[str]]:
    rows = [f.as_features() for f in flags]
    names = list(rows[0])
    return np.array([[row[name] for name in names] for row in rows], dtype=float), names


def make_classifier(kind: str):
    """A classifier on the flag features: `tabpfn` (default), `logreg` or `tree`."""
    if kind == "tabpfn":
        from tabpfn import TabPFNClassifier
        from tabpfn.constants import ModelVersion

        # v2 weights: not licence-gated, so a run needs no login (see technical_report.md).
        return TabPFNClassifier.create_default_for_version(
            ModelVersion.V2, device="auto", random_state=RANDOM_SEED
        )

    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline

    if kind == "logreg":
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler

        return make_pipeline(
            SimpleImputer(strategy="constant", fill_value=0.5, keep_empty_features=True),
            StandardScaler(),
            LogisticRegression(max_iter=1000, class_weight="balanced"),
        )
    if kind == "tree":
        from sklearn.tree import DecisionTreeClassifier

        return make_pipeline(
            SimpleImputer(strategy="constant", fill_value=-1, keep_empty_features=True),
            DecisionTreeClassifier(max_depth=6, class_weight="balanced", random_state=RANDOM_SEED),
        )
    raise ValueError(f"Unknown classifier {kind!r}.")


class DecisionModel:
    """Hard rules, then a classifier fitted on labelled flags for what the rules let through."""

    def __init__(
        self,
        classifier: str | None = "tabpfn",
        threshold: float = 0.5,
        hard_rules: Sequence[str] = HARD_RULES,
    ) -> None:
        self.classifier_kind = classifier
        self.threshold = threshold
        self.hard_rules = tuple(hard_rules)
        self._classifier = None

    def fit(
        self, flags: Sequence[InvoiceFlags], dispositions: Sequence[Disposition]
    ) -> "DecisionModel":
        if self.classifier_kind is not None:
            features, _ = feature_matrix(flags)
            labels = np.array([d is Disposition.NOT_PAY for d in dispositions], dtype=int)
            self._classifier = make_classifier(self.classifier_kind).fit(features, labels)
        return self

    def decide(self, flags: Sequence[InvoiceFlags]) -> list[Decision]:
        probabilities: list[float | None] = [None] * len(flags)
        if self._classifier is not None:
            features, _ = feature_matrix(flags)
            probabilities = list(self._classifier.predict_proba(features)[:, 1])

        decisions = []
        for invoice_flags, probability in zip(flags, probabilities, strict=True):
            hits = hard_rule_hits(invoice_flags, self.hard_rules)
            if hits:
                disposition, decided_by = Disposition.NOT_PAY, "hard_rule"
            elif probability is not None and probability >= self.threshold:
                disposition, decided_by = Disposition.NOT_PAY, f"classifier:{self.classifier_kind}"
            else:
                disposition = Disposition.PAY
                decided_by = (
                    f"classifier:{self.classifier_kind}" if probability is not None else "no_rule"
                )
            decisions.append(
                Decision(
                    disposition=disposition,
                    not_pay_probability=None if probability is None else float(probability),
                    hard_rule_hits=hits,
                    decided_by=decided_by,
                )
            )
        return decisions
```

### 4.7 `src/invoice_triage/evaluate.py` (123 lines)

**How the decision is measured: k-fold cross-validation on train.**

- Without arguments, the flags come from the **correct extractions** in `train.csv`: the score
  measures the decision alone, free of reading errors (0.970).
- With `--audit runs/train400.audit.jsonl`, the flags come from a **pipeline run**: reading errors
  included, the score to expect on test.

It prints how often each hard rule fires per class (a rule that hits `pay` invoices is unsafe),
then the balanced accuracy of every rule set × classifier, and appends the result to
`experiments/log.jsonl` with the commit: that log is the record of the experiments.

```python
"""Measure the decision layer on train with k-fold cross-validation.

By default the flags come from the ground-truth extractions of `train.csv`: the score measures
the decision alone, free of reading errors. With `--audit`, they come from the audit log of a
pipeline run on train: the score is then the one to expect on test, reading errors included.

    uv run python -m invoice_triage.evaluate --folds 5
    uv run python -m invoice_triage.evaluate --audit runs/train400.audit.jsonl
"""

import argparse
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedKFold

from utils.constants import Disposition
from utils.metric import SubmissionReader

from .config import EXPERIMENT_LOG_PATH, RANDOM_SEED, TRAIN_LABELS_PATH, git_commit
from .db import CompanyDatabase
from .decide import HARD_RULES, DecisionModel
from .features import InvoiceFlags, batch_keys, compute_flags


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument(
        "--classifiers",
        nargs="+",
        default=["none", "logreg", "tree", "tabpfn"],
        help="classifiers to compare after the hard rules; `none` is rules only",
    )
    parser.add_argument("--no-log", action="store_true", help="do not append to the experiment log")
    parser.add_argument("--audit", type=Path, help="flags from this audit log of a train run")
    parser.add_argument(
        "--soft",
        nargs="*",
        default=["vat_sum_mismatch"],
        help="hard rules also tried as classifier features only (one rule set per name)",
    )
    arguments = parser.parse_args()

    truths = SubmissionReader.read_ground_truths(
        pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
    )
    if arguments.audit:
        recorded = {
            record["id"]: InvoiceFlags.model_validate(record["flags"])
            for record in map(json.loads, arguments.audit.open(encoding="utf-8"))
        }
        truths = [truth for truth in truths if truth.id in recorded]
        flags = [recorded[truth.id] for truth in truths]
    else:
        database = CompanyDatabase()
        counts = batch_keys([truth.extraction for truth in truths])
        flags = [compute_flags(truth.extraction, database, counts) for truth in truths]
    labels = np.array([truth.disposition is Disposition.NOT_PAY for truth in truths], dtype=int)

    print("Hard rule hits per class (a rule must never hit `pay`):")
    for rule in HARD_RULES:
        hits = np.array([rule in f.failed() for f in flags])
        print(
            f"  {rule:28s} not_pay={int((hits & (labels == 1)).sum()):4d}  pay={int((hits & (labels == 0)).sum()):3d}"
        )

    folds = StratifiedKFold(arguments.folds, shuffle=True, random_state=RANDOM_SEED)
    rule_sets = {"all_rules": HARD_RULES} | {
        f"soft_{name}": tuple(rule for rule in HARD_RULES if rule != name)
        for name in arguments.soft
    }
    results = {}
    for (rule_set, rules), kind in itertools.product(rule_sets.items(), arguments.classifiers):
        predictions = np.zeros_like(labels)
        for train_index, test_index in folds.split(np.zeros(len(labels)), labels):
            model = DecisionModel(None if kind == "none" else kind, hard_rules=rules).fit(
                [flags[i] for i in train_index],
                [truths[i].disposition for i in train_index],
            )
            decisions = model.decide([flags[i] for i in test_index])
            predictions[test_index] = [d.disposition is Disposition.NOT_PAY for d in decisions]
        score = balanced_accuracy_score(labels, predictions)
        missed = [truths[i].id for i in np.where((labels == 1) & (predictions == 0))[0]]
        false_refusals = [truths[i].id for i in np.where((labels == 0) & (predictions == 1))[0]]
        results[f"{rule_set}/{kind}"] = {
            "balanced_accuracy": round(score, 4),
            "missed_not_pay": len(missed),
            "refused_pay": len(false_refusals),
        }
        print(
            f"{rule_set:26s} {kind:8s} balanced accuracy {score:.4f}  missed not_pay {len(missed):3d}  refused pay {len(false_refusals):3d}"
        )

    if not arguments.no_log:
        EXPERIMENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with EXPERIMENT_LOG_PATH.open("a", encoding="utf-8") as log:
            log.write(
                json.dumps(
                    {
                        "time": datetime.now(UTC).isoformat(timespec="seconds"),
                        "commit": git_commit(),
                        "experiment": (
                            f"decision_cv_on_{arguments.audit.name}"
                            if arguments.audit
                            else "decision_oracle_cv"
                        ),
                        "folds": arguments.folds,
                        "results": results,
                    }
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
```

### 4.8 `src/invoice_triage/report.py` (105 lines)

**The run report.** `python -m invoice_triage.report runs/X.csv` scores a train run as the
leaderboard does, counts misread fields, and lists every wrong decision with the rules that fired,
the repairs made and the fields misread. The summary goes to `experiments/log.jsonl`.

```python
"""Report a pipeline run on train: the score, what was read wrong, and why decisions failed.

    uv run python -m invoice_triage.report runs/train400.csv

Reads the run's CSV and its audit log (`<name>.audit.jsonl`), scores them as the leaderboard does,
then lists per-field errors and every wrong decision with the rules, repairs and misread fields
behind it. The summary is appended to the experiment log.
"""

import argparse
import collections
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from utils.constants import Disposition
from utils.metric import Scorer, SubmissionReader

from .config import EXPERIMENT_LOG_PATH, TRAIN_LABELS_PATH, git_commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("predictions", type=Path, help="CSV written by the pipeline on train")
    parser.add_argument("--no-log", action="store_true", help="do not append to the experiment log")
    arguments = parser.parse_args()

    truths = {
        truth.id: truth
        for truth in SubmissionReader.read_ground_truths(
            pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        )
    }
    predictions = SubmissionReader.read_predictions(
        pd.read_csv(arguments.predictions, dtype=str, keep_default_na=False)
    )
    audit_path = arguments.predictions.with_suffix(".audit.jsonl")
    records = {
        record["id"]: record
        for record in map(json.loads, audit_path.open(encoding="utf-8"))
        if record["id"] in truths
    }

    run = Scorer.run(list(truths.values()), predictions, only_submitted=True)

    field_errors: collections.Counter[str] = collections.Counter()
    misread: dict[str, list[str]] = {}
    for prediction in predictions:
        scores = Scorer.score_extraction(truths[prediction.id].extraction, prediction.extraction)
        misread[prediction.id] = [field.value for field, s in scores.field_scores.items() if s < 1]
        field_errors.update(misread[prediction.id])

    refused_pay, missed_not_pay = [], []
    for prediction in predictions:
        truth = truths[prediction.id].disposition
        if truth is Disposition.PAY and prediction.disposition is Disposition.NOT_PAY:
            refused_pay.append(prediction.id)
        elif truth is Disposition.NOT_PAY and prediction.disposition is not Disposition.NOT_PAY:
            missed_not_pay.append(prediction.id)

    print(
        f"{run.invoice_count} invoices: extraction {run.extraction_score:.4f} x "
        f"balanced accuracy {run.classification_score:.4f} = {run.leaderboard_score:.4f}"
    )
    print(f"refused pay {len(refused_pay)}, missed not_pay {len(missed_not_pay)}")
    print("misread fields:", ", ".join(f"{f} {n}" for f, n in field_errors.most_common()))

    def describe(invoice_id: str) -> str:
        record = records.get(invoice_id, {})
        decision = record.get("decision") or {}
        probability = decision.get("not_pay_probability")
        return (
            f"  {invoice_id} rules={decision.get('hard_rule_hits')} "
            f"p={'-' if probability is None else f'{probability:.2f}'} "
            f"misread={misread[invoice_id]} repairs={record.get('repairs')}"
        )

    print("\nrefused pay:")
    print("\n".join(map(describe, refused_pay)) or "  none")
    print("\nmissed not_pay:")
    print("\n".join(map(describe, missed_not_pay)) or "  none")

    if not arguments.no_log:
        EXPERIMENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with EXPERIMENT_LOG_PATH.open("a", encoding="utf-8") as log:
            entry = {
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
                "commit": git_commit(),
                "experiment": f"pipeline_run_{arguments.predictions.stem}",
                "invoices": run.invoice_count,
                "extraction": round(run.extraction_score, 4),
                "balanced_accuracy": round(run.classification_score, 4),
                "score": round(run.leaderboard_score, 4),
                "refused_pay": len(refused_pay),
                "missed_not_pay": len(missed_not_pay),
                "misread_fields": dict(field_errors.most_common()),
            }
            log.write(json.dumps(entry) + "\n")


if __name__ == "__main__":
    main()
```

### 4.9 `src/invoice_triage/llm.py` (87 lines)

**The Apertus client.** The gateway speaks the OpenAI API, so the `openai` package is used with
`LLM_BASE_URL`.

- Temperature 0 and a fixed seed.
- With `json_schema`, the answer is forced to follow a JSON schema (constrained decoding).
- **Every request is cached** under `cache/llm/<sha256 of the request>.json`: a rerun gives the same
  answers without calling the gateway, which makes the submission reproducible and reruns free.
- Gateway errors are retried with back-off.

```python
"""The Apertus client: OpenAI-compatible gateway, temperature 0, every response cached on disk.

The cache makes a rerun reproducible and free: a request already answered is read back, keyed by
the hash of the whole request (model, messages, schema, parameters).
"""

import hashlib
import json
import logging
import threading
import time
from typing import Any

from openai import APIError, OpenAI

from .config import CACHE_DIR, LLM_API_KEY, LLM_BASE_URL, LLM_NAME, RANDOM_SEED

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4


class ApertusClient:
    def __init__(self, model: str = LLM_NAME, cache_dir=CACHE_DIR / "llm") -> None:
        if not LLM_API_KEY:
            raise RuntimeError("LLM_API_KEY is not set: copy .env.example to .env and fill it in.")
        self.model = model
        self._client = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=300)
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 2048,
        **parameters: Any,
    ) -> dict[str, Any]:
        """One chat completion, as the gateway returns it (a dict), from the cache if known."""
        request: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "seed": RANDOM_SEED,
            "max_tokens": max_tokens,
            **parameters,
        }
        if json_schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": json_schema},
            }

        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = self._cache_dir / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["response"]

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.chat.completions.create(**request).model_dump()
                break
            except APIError as error:
                if attempt == MAX_ATTEMPTS:
                    raise
                logger.warning("Gateway error (%s), retry %d: %s", self.model, attempt, error)
                time.sleep(2**attempt)

        finish_reason = response["choices"][0].get("finish_reason")
        if finish_reason != "stop":
            logger.warning(
                "Answer cut short (finish_reason=%s, max_tokens=%d).", finish_reason, max_tokens
            )

        # Written to a temporary file, then renamed: a reader in another thread never sees half.
        temporary = path.with_suffix(f".{threading.get_ident()}.tmp")
        temporary.write_text(
            json.dumps({"request": request, "response": response}, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
        return response

    def text(self, messages: list[dict[str, Any]], **kwargs: Any) -> str:
        return self.chat(messages, **kwargs)["choices"][0]["message"]["content"] or ""
```

### 4.10 `src/invoice_triage/tools/__init__.py` (2 lines)

The `tools` package: each module reads or checks one thing. They are the tools a future Apertus
orchestrator would call; today `pipeline.py` calls them in a fixed order.

```python
"""The tools of the pipeline: each reads or checks one thing, deterministically where it can."""
```

### 4.11 `src/invoice_triage/tools/document.py` (90 lines)

**PDF → text with Docling.**

- `has_text_layer`: a generated PDF has text inside it; a scan or photo does not. OCR is forced
  only for the latter.
- `_converter`: Docling's pipeline for layout + tables, with **RapidOCR** (`latin` model, which
  covers de/fr/it/en) on the **GPU when available** (`AcceleratorDevice.AUTO`).
- `convert_document`: the full Docling document is **cached as JSON**. Changing how it is turned
  into text never means running OCR again.
- `read_document`: exports Markdown with two settings that were found to matter:
  - `included_content_layers={BODY, FURNITURE}`: Docling drops page headers and footers by
    default, and that is where vendors print their UID. Fixing this took the 20-invoice score
    from 0.48 to 0.81.
  - `traverse_pictures=True`: text Docling places inside a picture (a letterhead next to a logo)
    is skipped by default; it held the UID on several invoices.

```python
"""Turn an invoice PDF into text with Docling, cached on disk.

A PDF with a text layer is read from it; a scan or a phone photo (no text layer) is OCR'd on
every page. The Markdown keeps the tables of line items and totals in rows.
"""

import logging
from functools import cache
from pathlib import Path

import pypdfium2 as pdfium

from ..config import CACHE_DIR

logger = logging.getLogger(__name__)

MIN_TEXT_LAYER_CHARACTERS = 50
OCR_LANGUAGE = "latin"  # one recogniser for de, fr, it and en


def has_text_layer(pdf_path: Path) -> bool:
    document = pdfium.PdfDocument(pdf_path)
    try:
        characters = sum(len(page.get_textpage().get_text_range().strip()) for page in document)
    finally:
        document.close()
    return characters >= MIN_TEXT_LAYER_CHARACTERS


@cache
def _converter(force_ocr: bool):
    # Docling is heavy to import and to load: only when a document is not cached yet.
    from docling.datamodel.accelerator_options import (
        AcceleratorDevice,
        AcceleratorOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        RapidOcrOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions()
    # The GPU when there is one (layout, tables and OCR), the CPU otherwise.
    options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.AUTO)
    options.do_ocr = force_ocr
    options.do_table_structure = True
    options.images_scale = 2.0
    options.ocr_options = RapidOcrOptions(
        lang=[OCR_LANGUAGE], backend="torch", force_full_page_ocr=force_ocr
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def convert_document(pdf_path: Path, cache_dir: Path = CACHE_DIR / "docling"):
    """The Docling document of an invoice (layout + OCR), from the cache when converted before.

    The whole document is cached, not one export of it, so that changing how it is turned into
    text never means running the OCR again.
    """
    from docling_core.types.doc import DoclingDocument

    cache_path = cache_dir / f"{pdf_path.stem}.json"
    if cache_path.exists():
        return DoclingDocument.load_from_json(cache_path)

    force_ocr = not has_text_layer(pdf_path)
    document = _converter(force_ocr).convert(pdf_path).document
    cache_dir.mkdir(parents=True, exist_ok=True)
    document.save_as_json(cache_path)
    return document


def read_document(pdf_path: Path) -> str:
    """The text of an invoice as Markdown, page headers and footers included.

    Docling exports only the body by default, but vendors print their UID, bank details and
    company register in the footer, so the footer ("furniture") is kept. Text Docling places
    inside a picture (a letterhead next to a logo, often with the UID) is kept too.
    """
    from docling_core.types.doc.common.content_layer import ContentLayer

    return convert_document(pdf_path).export_to_markdown(
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE},
        traverse_pictures=True,
    )
```

### 4.12 `src/invoice_triage/tools/qr.py` (109 lines)

**Payment QR codes.** Pages are rendered at about 216 dpi and searched with `zxing-cpp`.

- `parse_swiss_qr_bill`: the Swiss QR-bill (`SPC` payload): IBAN, creditor name and address,
  amount, currency, reference type and reference, message.
- `parse_epc`: the SEPA credit transfer code (`BCD`) on EU invoices.

QR values are exact where OCR is not. They are given to Apertus as **labelled hints** and used to
mend miscopied values, but never silently replace what the invoice prints: a tampered invoice may
print one IBAN and encode another.

```python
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
```

### 4.13 `src/invoice_triage/tools/extract.py` (268 lines)

**The extraction with Apertus.**

- `SYSTEM_PROMPT`: the rules learnt from the errors of each run. Copy as printed and never
  correct; the vendor is never Elsinore; how UIDs are labelled in each language (and that a BIC
  or Italian P.IVA is not one); invoice date, not order or delivery date; two-digit years are
  20xx; subtotal from its own line, not the VAT table; a label without an amount is null; a
  reference is only a QR or RF reference.
- `ExtractionAnswer`: the scored `InvoiceExtraction` (from `utils/models.py`) plus `extras`.
- `_strict` / `answer_schema`: the schema made fit for constrained decoding. Every property is
  required (null still allowed) and no other property is allowed. With optional properties the
  model got stuck emitting whitespace.
- `sanity_problems`: what is certainly wrong in a valid answer (a year outside 2023–2027,
  Elsinore's UID as the vendor's, a free-text reference). It is sent back to the model to fix.
- `extract_fields`: builds the messages (optional few-shot reference block, the invoice text and
  the QR hints), asks, validates with Pydantic, and sends the error back up to `MAX_REPAIRS` times.
  If the answer is still invalid, it keeps every readable value and drops only the bad ones,
  reusing the scorer's own `SubmissionReader._parse_extraction`.

```python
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
```

### 4.14 `src/invoice_triage/tools/examples.py` (51 lines)

**Few-shot examples by similarity: in-context learning for the extraction.** Vendors reuse their
templates, so the train invoice whose text is most like the current one often has the same layout.
`ExampleIndex` builds a TF-IDF index over the OCR text of the 400 train invoices. `nearest` returns
the k most similar (never the invoice itself) with their correct fields. `extract_fields` shows
them as a reference with an explicit rule to never copy values from them, since a fraud invoice may
change the IBAN of a familiar vendor.

```python
"""Few-shot examples for the extraction: the train invoices whose text is most like this one.

Vendors reuse their templates, so the nearest train invoice often has the same layout: it shows
the model where each field sits and how it is written. An invoice is never its own example.
"""

from collections.abc import Callable
from pathlib import Path

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from utils.models import InvoiceExtraction

from ..config import DATA_DIR, TRAIN_LABELS_PATH

MAX_EXAMPLE_CHARACTERS = 6000


class ExampleIndex:
    """The OCR text and the correct extraction of every train invoice, searchable by similarity."""

    def __init__(self, read_text: Callable[[Path], str]) -> None:
        labels = pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        self._ids = list(labels["id"])
        self._extractions = {
            row.id: InvoiceExtraction.model_validate_json(row.extraction)
            for row in labels.itertuples()
        }
        self._texts = [read_text(DATA_DIR / "train" / f"{i}.pdf") for i in self._ids]
        self._vectorizer = TfidfVectorizer(sublinear_tf=True, min_df=1, ngram_range=(1, 2))
        self._matrix = self._vectorizer.fit_transform(self._texts)

    def nearest(
        self, text: str, k: int = 2, exclude_id: str | None = None
    ) -> list[tuple[str, InvoiceExtraction]]:
        """The k most similar train invoices, as (text, correct extraction)."""
        scores = linear_kernel(self._vectorizer.transform([text]), self._matrix)[0]
        ranked = sorted(range(len(self._ids)), key=lambda index: -scores[index])
        examples = []
        for index in ranked:
            if self._ids[index] == exclude_id:
                continue
            examples.append(
                (self._texts[index][:MAX_EXAMPLE_CHARACTERS], self._extractions[self._ids[index]])
            )
            if len(examples) == k:
                break
        return examples
```

### 4.15 `src/invoice_triage/pipeline.py` (400 lines)

**The whole flow, from PDFs to the submission.**

`main()`:
1. OCR of every PDF, one at a time on the GPU (cached). `--ocr-only` stops here.
2. Extraction with Apertus, `--workers` invoices in parallel, each with `--shots` examples.
3. Flags for every invoice. `batch_keys` counts vendor + number over the batch for duplicates.
4. Decisions. On train (`decide_train`), each invoice is decided by a model fitted on the other
   folds of this run's own flags, so the train score is honest. On test (`decide_test`), the model
   is fitted on the flags of a train run, read with `flags_from_train_audit` from the audit log
   given with `--train-audit` (required): the classifier sees the same reading errors as test.
5. Writes the CSV in the Kaggle format, and `<name>.audit.jsonl` with everything known about each
   invoice: QR data, extraction, repairs, flags with evidence, rule hits, probability, decided by.

`repair_copy_errors()` runs after extraction. **Every change it makes is logged in `repairs`**:
- **IBAN**: an invalid one is mended from the valid IBANs printed in the text or the QR code
  (deduplicated). One whose digits the invoice does not show (`_iban_is_printed`) is replaced by
  the one IBAN the invoice shows, or dropped: Apertus had filled in the vendor's usual IBAN from
  the examples on invoices that print none, hiding their refusal. An empty IBAN takes the one IBAN
  the invoice shows.
- **Invoice number**: one without a digit (the word "Invoice"), or not printed in the text or the
  QR message (copied from an example), is no number.
- **Name, street, city**: the QR code's value replaces the extracted one only when they differ by
  accents, spaces or punctuation (`Sàrl` read as `Sarl`). A real spelling difference is kept.
- **UID**: kept if it looks like a Swiss UID, is not Elsinore's and its digits are printed, even
  with a wrong check digit (some invoices print one). Otherwise it is replaced by the one vendor UID
  in the text, or none. Then it is written `CHE-123.456.789`, the only form in train.
- **Reference**: a miscopied QR reference is mended first; then anything but a QR or RF reference
  becomes null.
- **Amounts**: a subtotal or total whose digits the text does not print was computed by the
  model, not read, so it becomes null, unless the total equals the QR code's amount.

`reread_amounts()` runs when net + VAT ≠ total: Apertus reads the amounts again with
`verify_amounts` (a prompt about amounts only, which never says which value would make them add
up). A value read again replaces the first only if its digits are printed, so a falsified amount
stays falsified. On train it cleared 4 of 8 good invoices refused for a misread VAT figure and none
of 31 with falsified amounts.

```python
"""From invoice PDFs to a submission: read, extract, check, decide.

    uv run python -m invoice_triage.pipeline --split train --limit 20
    uv run python -m invoice_triage.pipeline --split test --out submission.csv

Every stage is cached (cache/), so a rerun only redoes what changed and gives the same CSV.
This is the fixed-order pipeline (`--no-agent` mode of the plan): the baseline the Apertus
orchestrator is compared with.
"""

import argparse
import json
import logging
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from pydantic import BaseModel
from sklearn.model_selection import StratifiedKFold

from utils.constants import Disposition, SubmissionColumn
from utils.logging_setup import setup_logger
from utils.metric import SubmissionReader
from utils.models import InvoiceExtraction

from . import checks
from .config import CACHE_DIR, DATA_DIR, LLM_NAME, RANDOM_SEED, TRAIN_LABELS_PATH
from .db import CompanyDatabase
from .decide import Decision, DecisionModel
from .features import (
    AMOUNT_TOLERANCE,
    ExtractionExtras,
    InvoiceFlags,
    batch_keys,
    compute_flags,
)
from .llm import ApertusClient
from .tools.document import read_document
from .tools.examples import ExampleIndex
from .tools.extract import extract_fields, verify_amounts
from .tools.qr import PaymentQr, read_payment_qr

logger = logging.getLogger(__name__)


class InvoiceRecord(BaseModel):
    """Everything the pipeline knows about one invoice; one line of the audit log."""

    id: str
    qr: PaymentQr | None = None
    extraction: InvoiceExtraction
    extras: ExtractionExtras
    repairs: list[str] = []
    flags: InvoiceFlags | None = None
    decision: Decision | None = None


def cached_qr(pdf_path: Path) -> PaymentQr | None:
    path = CACHE_DIR / "qr" / f"{pdf_path.stem}.json"
    if path.exists():
        content = json.loads(path.read_text(encoding="utf-8"))
        return None if content is None else PaymentQr.model_validate(content)
    qr = read_payment_qr(pdf_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(qr.model_dump() if qr else None), encoding="utf-8")
    return qr


def _digits(text: str) -> str:
    return "".join(character for character in text if character.isdigit())


def _letters(text: str) -> str:
    """The letters and digits of a text, without accents, lower-cased."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if c.isalnum() and not unicodedata.combining(c)).lower()


def _amount_is_printed(amount: float, text_digits: str) -> bool:
    """Whether the digits of an amount appear in the text, written with cents or without."""
    with_cents = _digits(f"{abs(amount):.2f}")
    without_cents = _digits(f"{abs(amount):.2f}".rstrip("0").rstrip("."))
    return with_cents in text_digits or without_cents in text_digits


def _is_printed_vendor_uid(uid: str, text: str) -> bool:
    """Whether a UID looks like a Swiss UID, is not the recipient's, and is printed in the text."""
    digits = _digits(uid)
    return (
        checks.normalize_uid(uid).startswith("CHE")
        and len(digits) == 9
        and checks.normalize_uid(uid) != checks.RECIPIENT_UID
        and digits in _digits(text)
    )


def _iban_is_printed(iban: str, text: str, qr: PaymentQr | None) -> bool:
    """Whether the invoice shows this IBAN: in its QR code, or its digits in the text.

    Digits only, because OCR splits IBANs into groups and misreads their letters.
    """
    if qr and qr.iban and checks.compact(qr.iban) == checks.compact(iban):
        return True
    digits = _digits(checks.compact(iban)[2:])
    return len(digits) >= 10 and digits in _digits(text)


def repair_copy_errors(extraction: InvoiceExtraction, text: str, qr: PaymentQr | None) -> list[str]:
    """Mend values the model miscopied, and drop values the invoice does not show; say what."""
    repairs = []

    # IBAN. Candidates: the valid IBANs the text prints, and the QR code's (once).
    ibans = checks.valid_ibans_in(text)
    if qr and qr.iban and checks.iban_is_valid(qr.iban):
        ibans = list(dict.fromkeys([*ibans, checks.compact(qr.iban)]))
    iban = extraction.payment.iban
    repaired = checks.repair_copied_value(iban, ibans, checks.iban_is_valid)
    # An IBAN the invoice does not show (copied from an example of the same vendor, or made
    # up) hides a missing or changed bank account: replace it by the one IBAN the invoice
    # shows, or drop it. An empty one takes the one IBAN the invoice shows.
    if (repaired and not _iban_is_printed(repaired, text, qr)) or (not repaired and ibans):
        repaired = ibans[0] if len(ibans) == 1 else None
    if repaired != iban:
        repairs.append(f"iban {iban!r} -> {repaired!r}")
        extraction.payment.iban = repaired

    # An invoice number has a digit and is printed (in the text or the QR code's message); a
    # word such as 'Invoice', or a number copied from an example, is no number.
    number = extraction.number
    shown = _letters(text + " " + (qr.message or "" if qr else ""))
    if number is not None and (
        not any(c.isdigit() for c in number) or _letters(number) not in shown
    ):
        repairs.append(f"number {number!r} -> None")
        extraction.number = None

    # OCR drops accents (Sàrl -> Sarl); the QR code carries them exactly. Take its value only
    # when the two differ by accents, spaces or punctuation: a real difference is kept.
    if qr:
        address = extraction.issuer.address
        for owner, field, qr_value in (
            (extraction.issuer, "name", qr.creditor_name),
            (address, "street", qr.creditor_street),
            (address, "city", qr.creditor_city),
        ):
            value = getattr(owner, field)
            if value and qr_value and value != qr_value and _letters(value) == _letters(qr_value):
                repairs.append(f"{field} {value!r} -> {qr_value!r}")
                setattr(owner, field, qr_value)

    # The UID: keep one the text prints, even with a wrong check digit (some invoices print one).
    # Replace one that is not a printed UID: the recipient's own, a BIC or other code read as a
    # UID, or digits the text does not print (invented). Its replacement is the one vendor UID
    # the text prints, or none.
    uid = extraction.issuer.uid
    if uid is None or not _is_printed_vendor_uid(uid, text):
        uids = checks.valid_vendor_uids_in(text)
        replacement = uids[0] if len(uids) == 1 else None
        if replacement != uid:
            repairs.append(f"uid {uid!r} -> {replacement!r}")
            extraction.issuer.uid = replacement

    # A Swiss UID is written one way: CHE-123.456.789 (OCR drops dots, glues on the tax name).
    if extraction.issuer.uid and len(_digits(extraction.issuer.uid)) == 9:
        digits = _digits(extraction.issuer.uid)
        canonical = f"CHE-{digits[:3]}.{digits[3:6]}.{digits[6:]}"
        if canonical != extraction.issuer.uid:
            repairs.append(f"uid {extraction.issuer.uid!r} -> {canonical!r}")
            extraction.issuer.uid = canonical

    # A miscopied QR reference (a dropped or misread digit) is mended first; then anything that
    # is neither a QR reference nor an RF creditor reference is dropped.
    reference = extraction.payment.reference
    if reference and checks.compact(reference).isdigit():
        references = checks.valid_qr_references_in(text)
        if qr and qr.reference and checks.qr_reference_is_valid(qr.reference):
            references = list(dict.fromkeys([*references, checks.compact(qr.reference)]))
        repaired = checks.repair_copied_value(reference, references, checks.qr_reference_is_valid)
        if repaired != reference:
            repairs.append(f"reference {reference!r} -> {repaired!r}")
            extraction.payment.reference = repaired
    if checks.reference_kind(extraction.payment.reference) == "other":
        repairs.append(f"reference {extraction.payment.reference!r} -> None")
        extraction.payment.reference = None

    # An amount whose digits the text does not print was computed, not read; a total equal to
    # the QR code's amount is read (OCR may have garbled the printed one).
    text_digits = _digits(text)
    for field in ("subtotal", "total"):
        amount = getattr(extraction, field)
        if amount is None or _amount_is_printed(amount, text_digits):
            continue
        if field == "total" and qr and qr.amount is not None and abs(qr.amount - amount) < 0.005:
            continue
        repairs.append(f"{field} {amount!r} -> None (not printed)")
        setattr(extraction, field, None)
    return repairs


def reread_amounts(
    client: ApertusClient, extraction: InvoiceExtraction, extras: ExtractionExtras, text: str
) -> list[str]:
    """Read the amounts again when net + VAT != total; say what changed.

    A misread VAT figure looks like a falsified one. The amounts are read again with a prompt
    about amounts only, which does not say which value would make them add up. A value read
    again replaces the first only if its digits are printed: a printed error stays. On train
    this cleared 4 of 8 good invoices refused for their arithmetic and none of 31 falsified ones.
    """
    net, vat, total = extraction.subtotal, extras.vat_total, extraction.total
    if net is None or vat is None or total is None or abs(net + vat - total) <= AMOUNT_TOLERANCE:
        return []
    answer = verify_amounts(client, text)
    if answer is None:
        return []
    digits = _digits(text)
    changes = []
    if (
        answer.vat_total is not None
        and answer.vat_total != vat
        and _amount_is_printed(answer.vat_total, digits)
    ):
        changes.append(f"vat_total {vat!r} -> {answer.vat_total!r} (read again)")
        extras.vat_total, extras.vat_lines = answer.vat_total, answer.vat_lines
    if (
        answer.subtotal is not None
        and answer.subtotal != net
        and _amount_is_printed(answer.subtotal, digits)
    ):
        changes.append(f"subtotal {net!r} -> {answer.subtotal!r} (read again)")
        extraction.subtotal = answer.subtotal
    return changes


def read_invoice(
    pdf_path: Path, client: ApertusClient, examples: ExampleIndex | None, shots: int
) -> InvoiceRecord:
    text = read_document(pdf_path)
    qr = cached_qr(pdf_path)
    nearest = examples.nearest(text, shots, exclude_id=pdf_path.stem) if examples else None
    result = extract_fields(client, text, qr, nearest)
    repairs = repair_copy_errors(result.extraction, text, qr)
    repairs += reread_amounts(client, result.extraction, result.extras, text)
    return InvoiceRecord(
        id=pdf_path.stem,
        qr=qr,
        extraction=result.extraction,
        extras=result.extras,
        repairs=repairs,
    )


def read_train_labels() -> dict[str, Disposition]:
    truths = SubmissionReader.read_ground_truths(
        pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
    )
    return {truth.id: truth.disposition for truth in truths}


def flags_from_train_audit(audit_path: Path, expected_ids: set[str]) -> dict[str, InvoiceFlags]:
    """The flags a pipeline run computed from its own train extractions, one per train invoice."""
    flags: dict[str, InvoiceFlags] = {}
    with audit_path.open(encoding="utf-8") as audit:
        for line_number, line in enumerate(audit, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if record["id"] in flags:
                raise ValueError(f"{audit_path}:{line_number}: {record['id']} appears twice.")
            if record.get("flags") is None:
                raise ValueError(f"{audit_path}:{line_number}: {record['id']} has no flags.")
            flags[record["id"]] = InvoiceFlags.model_validate(record["flags"])
    missing, extra = expected_ids - flags.keys(), flags.keys() - expected_ids
    if missing or extra:
        raise ValueError(
            f"{audit_path} does not cover train exactly: {len(missing)} missing "
            f"(e.g. {sorted(missing)[:3]}), {len(extra)} not in train (e.g. {sorted(extra)[:3]})."
        )
    return flags


def decide_test(records: list[InvoiceRecord], train_audit: Path) -> list[Decision]:
    """Test decisions from a model fitted on the flags of a train run: the same reading errors."""
    labels = read_train_labels()
    flags = flags_from_train_audit(train_audit, set(labels))
    model = DecisionModel("tabpfn").fit(list(flags.values()), [labels[i] for i in flags])
    return model.decide([record.flags for record in records])


def decide_train(records: list[InvoiceRecord], folds: int = 5) -> list[Decision]:
    """Train decisions, each from a model fitted on the other folds of this run: honest scores.

    A run of too few invoices to split (a quick check) uses a model fitted on the flags of the
    correct extractions instead.
    """
    labels = read_train_labels()
    dispositions = [labels[record.id] for record in records]
    flags = [record.flags for record in records]
    not_pay = sum(d is Disposition.NOT_PAY for d in dispositions)
    if min(not_pay, len(records) - not_pay) < folds * 2:
        database = CompanyDatabase()
        truths = SubmissionReader.read_ground_truths(
            pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        )
        counts = batch_keys([truth.extraction for truth in truths])
        oracle = [compute_flags(truth.extraction, database, counts) for truth in truths]
        model = DecisionModel("tabpfn").fit(oracle, [truth.disposition for truth in truths])
        return model.decide(flags)

    decisions: list[Decision | None] = [None] * len(records)
    splitter = StratifiedKFold(folds, shuffle=True, random_state=RANDOM_SEED)
    for fit_index, decide_index in splitter.split(flags, dispositions):
        model = DecisionModel("tabpfn").fit(
            [flags[i] for i in fit_index], [dispositions[i] for i in fit_index]
        )
        for i, decision in zip(decide_index, model.decide([flags[i] for i in decide_index])):
            decisions[i] = decision
    return decisions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=["train", "test"], default="train")
    parser.add_argument("--limit", type=int, help="only the first N invoices (sorted by id)")
    parser.add_argument("--ids", nargs="+", help="only these invoice ids")
    parser.add_argument("--out", type=Path, help="CSV to write (default: <split>_submission.csv)")
    parser.add_argument("--workers", type=int, default=4, help="parallel calls to the gateway")
    parser.add_argument("--model", default=LLM_NAME)
    parser.add_argument("--ocr-only", action="store_true", help="only read (and cache) the PDFs")
    parser.add_argument(
        "--shots", type=int, default=2, help="similar train invoices shown as examples (0: none)"
    )
    parser.add_argument(
        "--train-audit",
        type=Path,
        help="audit log of a train run: the decision model for test is fitted on its flags "
        "(required with --split test)",
    )
    arguments = parser.parse_args()
    if arguments.split == "test" and not arguments.ocr_only and arguments.train_audit is None:
        parser.error("--split test needs --train-audit (the audit log of a full train run).")
    setup_logger()

    pdf_paths = sorted((DATA_DIR / arguments.split).glob("*.pdf"))
    if arguments.ids:
        pdf_paths = [path for path in pdf_paths if path.stem in set(arguments.ids)]
    if arguments.limit:
        pdf_paths = pdf_paths[: arguments.limit]
    out_path = arguments.out or Path(f"{arguments.split}_submission.csv")

    # 1. OCR on the GPU, one document at a time; it is cached for the next stages and runs.
    for index, path in enumerate(pdf_paths, start=1):
        read_document(path)
        if index % 10 == 0 or index == len(pdf_paths):
            logger.info("Read %d / %d documents.", index, len(pdf_paths))
    if arguments.ocr_only:
        return

    # 2. Extraction with Apertus, a few invoices at a time.
    client = ApertusClient(model=arguments.model)
    examples = ExampleIndex(read_document) if arguments.shots else None
    with ThreadPoolExecutor(arguments.workers) as pool:
        records = list(
            pool.map(lambda path: read_invoice(path, client, examples, arguments.shots), pdf_paths)
        )
    logger.info("Extracted %d invoices with %s.", len(records), arguments.model)

    # 3. Checks against the company records and within the batch; 4. decision.
    database = CompanyDatabase()
    counts = batch_keys([record.extraction for record in records])
    for record in records:
        record.flags = compute_flags(record.extraction, database, counts, record.extras)
    decisions = (
        decide_test(records, arguments.train_audit)
        if arguments.split == "test"
        else decide_train(records)
    )
    for record, decision in zip(records, decisions, strict=True):
        record.decision = decision

    rows = [
        {
            SubmissionColumn.ID.value: record.id,
            SubmissionColumn.EXTRACTION.value: record.extraction.model_dump_json(),
            SubmissionColumn.DISPOSITION.value: record.decision.disposition.value,
        }
        for record in records
    ]
    pd.DataFrame(rows).to_csv(out_path, index=False)
    audit_path = out_path.with_suffix(".audit.jsonl")
    with audit_path.open("w", encoding="utf-8") as audit:
        for record in records:
            audit.write(record.model_dump_json() + "\n")
    logger.info("Wrote %s and %s.", out_path, audit_path)


if __name__ == "__main__":
    main()
```

### 4.16 `tests/test_repairs.py` (154 lines)

**Tests of every repair**: duplicate IBAN candidates, an unprinted IBAN or number dropped, a number
printed only in the QR message kept, a 26-digit QR reference mended, a total confirmed by the QR
code kept, accents from the QR code, and the amounts re-read with a fake gateway client.

```python
"""Tests of the repairs made after extraction: each mends or drops one kind of copy error."""

import json

from invoice_triage.features import ExtractionExtras
from invoice_triage.pipeline import repair_copy_errors, reread_amounts
from invoice_triage.tools.qr import PaymentQr
from utils.models import InvoiceExtraction

IBAN = "CH9300762011623852957"
OTHER_IBAN = "CH5604835012345678009"
QR_REFERENCE = "210000000003139471430009017"


def extraction(**fields) -> InvoiceExtraction:
    extraction = InvoiceExtraction()
    for name, value in fields.items():
        owner = extraction
        *path, last = name.split("__")
        for part in path:
            owner = getattr(owner, part)
        setattr(owner, last, value)
    return extraction


def test_an_iban_missing_a_digit_is_mended_when_the_qr_code_repeats_the_printed_one():
    invoice = extraction(payment__iban=IBAN[:-1])
    qr = PaymentQr(kind="swiss_qr_bill", iban=IBAN)
    repair_copy_errors(invoice, f"Bank: IBAN {IBAN[:4]} {IBAN[4:]}", qr)
    assert invoice.payment.iban == IBAN


def test_an_iban_the_invoice_does_not_show_is_dropped():
    invoice = extraction(payment__iban=OTHER_IBAN)
    repairs = repair_copy_errors(invoice, "Rechnung 2025-0003, zahlbar in 30 Tagen", None)
    assert invoice.payment.iban is None
    assert repairs


def test_an_iban_the_invoice_does_not_show_is_replaced_by_the_one_it_shows():
    invoice = extraction(payment__iban=OTHER_IBAN)
    repair_copy_errors(invoice, f"IBAN {IBAN}", None)
    assert invoice.payment.iban == IBAN


def test_an_iban_split_into_groups_by_ocr_is_kept():
    invoice = extraction(payment__iban=IBAN)
    repair_copy_errors(invoice, "IBAN CH93 0076 2011 6238 5295 7", None)
    assert invoice.payment.iban == IBAN


def test_an_empty_iban_takes_the_one_iban_the_invoice_shows():
    invoice = extraction()
    repair_copy_errors(invoice, f"IBAN {IBAN}", None)
    assert invoice.payment.iban == IBAN


def test_an_invoice_number_the_invoice_does_not_print_is_dropped():
    invoice = extraction(number="2025-0002")
    repair_copy_errors(invoice, "INVOICE DATE 17.08.2025 CUSTOMER NUMBER 21632", None)
    assert invoice.number is None


def test_an_invoice_number_printed_only_in_the_qr_message_is_kept():
    invoice = extraction(number="00099")
    qr = PaymentQr(kind="epc", message="Invoice 00099")
    repair_copy_errors(invoice, "Invoice  Payment due: 5 July 2026", qr)
    assert invoice.number == "00099"


def test_an_invoice_number_printed_with_other_spacing_is_kept():
    invoice = extraction(number="RE-2025/001")
    repair_copy_errors(invoice, "Rechnung Nr. RE - 2025 / 001", None)
    assert invoice.number == "RE-2025/001"


def test_a_qr_reference_missing_a_digit_is_mended_not_dropped():
    invoice = extraction(payment__reference=QR_REFERENCE[:-1])
    qr = PaymentQr(kind="swiss_qr_bill", reference=QR_REFERENCE)
    repair_copy_errors(invoice, f"Referenz {QR_REFERENCE}", qr)
    assert invoice.payment.reference == QR_REFERENCE


def test_a_reference_that_is_free_text_is_dropped():
    invoice = extraction(payment__reference="KCXXDEQO")
    repair_copy_errors(invoice, "Referenz KCXXDEQO", None)
    assert invoice.payment.reference is None


def test_a_total_equal_to_the_qr_amount_is_kept_when_ocr_garbled_the_printed_one():
    invoice = extraction(total=702.65)
    qr = PaymentQr(kind="swiss_qr_bill", amount=702.65)
    repair_copy_errors(invoice, "AMOUNT DUE CHF7O2.6S", qr)
    assert invoice.total == 702.65


def test_a_total_the_invoice_does_not_print_is_dropped():
    invoice = extraction(total=1234.5)
    repair_copy_errors(invoice, "Total CHF 999.00", None)
    assert invoice.total is None


def test_accents_dropped_by_ocr_come_back_from_the_qr_code():
    invoice = extraction(issuer__name="Rossi Sarl", issuer__address__city="Geneve")
    qr = PaymentQr(kind="swiss_qr_bill", creditor_name="Rossi Sàrl", creditor_city="Genève")
    repair_copy_errors(invoice, "Rossi Sarl, Geneve", qr)
    assert (invoice.issuer.name, invoice.issuer.address.city) == ("Rossi Sàrl", "Genève")


def test_a_different_spelling_in_the_qr_code_is_not_taken():
    invoice = extraction(issuer__name="Rossi Sarl")
    qr = PaymentQr(kind="swiss_qr_bill", creditor_name="Rosi Sàrl")
    repair_copy_errors(invoice, "Rossi Sarl", qr)
    assert invoice.issuer.name == "Rossi Sarl"


class FakeClient:
    """Answers the amounts re-read with a fixed JSON object."""

    def __init__(self, answer: dict) -> None:
        self.answer, self.calls = answer, 0

    def text(self, messages, **kwargs) -> str:
        self.calls += 1
        return json.dumps(self.answer)


def amounts(subtotal, vat_total, total) -> dict:
    return {"subtotal": subtotal, "vat_lines": [], "vat_total": vat_total, "total": total}


def test_a_misread_vat_figure_is_replaced_by_the_printed_one_read_again():
    invoice = extraction(subtotal=7154.48, total=7733.99)
    extras = ExtractionExtras(vat_total=426.07)
    client = FakeClient(amounts(7154.48, 579.51, 7733.99))
    text = "Netto 7'154.48  MWST 8.1% 579.51  Total CHF 7'733.99"
    reread_amounts(client, invoice, extras, text)
    assert extras.vat_total == 579.51


def test_a_value_read_again_that_the_invoice_does_not_print_is_ignored():
    invoice = extraction(subtotal=2497.5, total=26998.0)
    extras = ExtractionExtras(vat_total=202.3)
    client = FakeClient(amounts(2497.5, 24500.5, 26998.0))
    reread_amounts(client, invoice, extras, "Netto 2497.50  MWST 202.30  Total 26998.00")
    assert extras.vat_total == 202.3


def test_amounts_that_add_up_are_not_read_again():
    invoice = extraction(subtotal=100.0, total=108.1)
    client = FakeClient(amounts(None, None, None))
    reread_amounts(client, invoice, ExtractionExtras(vat_total=8.1), "Netto 100.00 MWST 8.10")
    assert client.calls == 0
```

### 4.17 `tests/test_train_audit.py` (40 lines)

**Tests of the audit loader**: the flags of a train run are accepted only if they cover train
exactly (no invoice missing, extra or repeated).

```python
"""The decision model for test is fitted on a train run's flags: the audit must cover train exactly."""

import json

import pytest

from invoice_triage.features import InvoiceFlags
from invoice_triage.pipeline import flags_from_train_audit


def no_failures() -> dict:
    """Flags of an invoice that passes every check, as the audit log holds them."""
    values = {
        name: False if field.annotation is bool else None
        for name, field in InvoiceFlags.model_fields.items()
        if field.is_required()
    }
    values["paid_history_count"] = 0
    return InvoiceFlags.model_validate(values).model_dump()


def write_audit(path, ids):
    path.write_text(
        "".join(json.dumps({"id": i, "flags": no_failures()}) + "\n" for i in ids),
        encoding="utf-8",
    )
    return path


def test_an_audit_covering_train_gives_one_row_of_flags_per_invoice(tmp_path):
    audit = write_audit(tmp_path / "run.audit.jsonl", ["a", "b"])
    assert set(flags_from_train_audit(audit, {"a", "b"})) == {"a", "b"}


@pytest.mark.parametrize("ids", [["a"], ["a", "b", "c"], ["a", "a", "b"]])
def test_an_audit_missing_an_invoice_adding_one_or_repeating_one_is_refused(tmp_path, ids):
    audit = write_audit(tmp_path / "run.audit.jsonl", ids)
    with pytest.raises(ValueError):
        flags_from_train_audit(audit, {"a", "b"})
```

### 4.18 `tests/test_checks.py` (61 lines)

**Tests of the check-digit functions**, on published standard examples: the Swiss IBAN example,
a UID computed by hand, the QR reference from the Swiss QR-bill guidelines, and the ISO 11649 RF
example. Run with `make test` (together with the organisers' scorer tests).

```python
import pytest

from invoice_triage import checks


@pytest.mark.parametrize(
    ("iban", "valid"),
    [
        ("CH93 0076 2011 6238 5295 7", True),  # the standard Swiss example
        ("CH9300762011623852958", False),  # last digit changed
        ("CH93", False),
        (None, False),
    ],
)
def test_iban_check_digits(iban: str | None, valid: bool) -> None:
    assert checks.iban_is_valid(iban) is valid


@pytest.mark.parametrize(
    ("uid", "valid"),
    [
        ("CHE-123.456.788", True),  # 5+8+9+8+35+36+35+32 = 168; 11 - 168 % 11 = 8
        ("CHE-123.456.788 MWST", True),
        ("CHE-123.456.789", False),
        ("123.456.788", False),
        (None, False),
    ],
)
def test_uid_check_digit(uid: str | None, valid: bool) -> None:
    assert checks.uid_is_valid(uid) is valid


def test_qr_reference_check_digit() -> None:
    # The example of the Swiss QR-bill implementation guidelines.
    assert checks.qr_reference_is_valid("21 00000 00003 13947 14300 09017")
    assert not checks.qr_reference_is_valid("210000000003139471430009018")


def test_creditor_reference_check_digits() -> None:
    # The example of ISO 11649.
    assert checks.creditor_reference_is_valid("RF18 5390 0754 7034")
    assert not checks.creditor_reference_is_valid("RF19539007547034")


def test_qr_iban_is_told_by_its_institution_id() -> None:
    assert checks.is_qr_iban("CH44 3199 9123 0008 8901 2")
    assert not checks.is_qr_iban("CH93 0076 2011 6238 5295 7")


@pytest.mark.parametrize(
    ("reference", "kind"),
    [
        (None, "none"),
        ("RF18539007547034", "scor"),
        ("210000000003139471430009017", "qrr"),
        ("X1", "other"),
    ],
)
def test_reference_kind(reference: str | None, kind: str) -> None:
    assert checks.reference_kind(reference) == kind
```

### 4.19 `notebooks/kaggle_pipeline.ipynb`

**Runs the whole pipeline on a Kaggle GPU**, from the PDFs to `/kaggle/working/submission.csv`.
The code comes from a private Kaggle dataset made with `make kaggle-bundle` (nothing pushed to
GitHub); the gateway key comes from Kaggle Secrets. It keeps Kaggle's own CUDA torch (pinned by a
constraints file) and installs the other packages in the locked versions. Cells, in order:


> # To pay, or not to pay — the pipeline on Kaggle
> 
> Runs the whole pipeline of this repository from the invoice PDFs to `submission.csv`:
> 
> 1. **OCR** with Docling + RapidOCR on the GPU (page headers and footers kept)
> 2. **QR decoding** of Swiss QR-bills and SEPA (EPC) codes
> 3. **Extraction** with Apertus 70B through the Keera gateway (strict JSON schema, few-shot
>    examples retrieved from train, sanity feedback)
> 4. **Repairs** of miscopied values (IBAN, QR reference, UID) and guards against invented ones
> 5. **Checks** against the company database (`elsinore.sqlite`)
> 6. **Decision**: hard rules, then TabPFN v2 on the check flags
> 
> Nothing is trained here: TabPFN learns in context from the 400 train rows, Apertus is used as is.
> 
> ### Before you run
> 
> - **Settings → Accelerator: GPU T4 ×2** (a P100 is not supported by recent torch).
> - **Settings → Internet: on** (gateway calls; the OCR, layout and TabPFN weights download from
>   Hugging Face on first use).
> - **Add-ons → Secrets:** add `LLM_API_KEY` (your Keera gateway key) and attach it to this notebook.
> - **Input:** the competition data (`hackapertus-artificialy`) and the private dataset
>   `invoice-triage-code` (made with `make kaggle-bundle` in the repository).
> 
> Then **Run all**. Every stage is cached in `/kaggle/working/cache`: running again skips what is done.


> ## 1. Find the code and the data

```python
import os
import shutil
import subprocess
import sys
from pathlib import Path

INPUT = Path("/kaggle/input")
WORK = Path("/kaggle/working")


def find_code() -> Path:
    for marker in sorted(INPUT.rglob("src/invoice_triage/__init__.py")):
        return marker.parents[2]
    raise FileNotFoundError("Add the `invoice-triage-code` dataset (see the first cell).")


def find_data() -> Path:
    for marker in sorted(INPUT.rglob("train.csv")):
        if (marker.parent / "elsinore.sqlite").exists():
            return marker.parent
    raise FileNotFoundError("Add the competition data `hackapertus-artificialy`.")


# The input is read-only; the code writes logs and experiment records next to itself.
CODE = WORK / "code"
if not CODE.exists():
    shutil.copytree(find_code(), CODE)
DATA = find_data()

commit_file = CODE / "COMMIT.txt"
print("code:", CODE, "| commit:", commit_file.read_text().strip() if commit_file.exists() else "?")
print("data:", DATA, "|", len(list((DATA / "train").glob("*.pdf"))), "train PDFs,",
      len(list((DATA / "test").glob("*.pdf"))), "test PDFs")
```

> ## 2. Install
> 
> Kaggle's own CUDA build of torch is kept (frozen by a constraints file); the other packages are
> installed in the versions the repository's `uv.lock` uses.

```python
from importlib import metadata

pins = []
for package in ("torch", "torchvision"):
    try:
        pins.append(f"{package}=={metadata.version(package)}")
    except metadata.PackageNotFoundError:
        pass
Path("constraints.txt").write_text("\n".join(pins) + "\n")
print("keeping", pins)

requirements = [
    "docling==2.156.0", "tabpfn==10.3.0", "zxing-cpp==3.2.1", "pypdfium2==5.15.2",
    "rapidfuzz==3.14.7", "python-dotenv==1.2.4", "openai==3.63.0", "scikit-learn==1.9.1",
    "pandas==2.3.3", "pydantic==2.14.4", "pillow==13.0.0", "pytest==9.2.0",
]
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-c", "constraints.txt", *requirements],
               check=True)

import torch  # noqa: E402

print("torch", torch.__version__, "| CUDA:", torch.cuda.is_available(),
      "|", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "no GPU")
assert torch.cuda.is_available(), "Turn on a GPU accelerator (T4 x2) in the notebook settings."
```

> ## 3. Environment and gateway

```python
from kaggle_secrets import UserSecretsClient

os.environ.update({
    "DATA_DIR": str(DATA),
    "CACHE_DIR": str(WORK / "cache"),
    "LLM_NAME": "apertus-v1-5-70b",
    "LLM_BASE_URL": "https://gateway.keera.ch/api/v1",
    "LLM_API_KEY": UserSecretsClient().get_secret("LLM_API_KEY"),  # never printed
    "PYTHONPATH": f"{CODE}:{CODE / 'src'}",
    "PYTHONIOENCODING": "utf-8",
})
sys.path[:0] = [str(CODE), str(CODE / "src")]

from openai import OpenAI  # noqa: E402

reply = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"]).chat.completions.create(
    model=os.environ["LLM_NAME"], messages=[{"role": "user", "content": "Reply with OK."}],
    max_tokens=5, temperature=0,
)
print("gateway:", reply.choices[0].message.content)


def run(*arguments: str) -> None:
    """Run a module of the repository, streaming its log; stop the notebook if it fails."""
    subprocess.run([sys.executable, *arguments], cwd=CODE, check=True)
```

> ## 4. Tests

```python
run("-m", "pytest", "-q", "-p", "no:cacheprovider", "tests")
```

> ## 5. The decision alone, on the correct extractions of train
> 
> 5-fold cross-validation of the hard rules and of the classifiers on the check flags computed from
> `train.csv`'s ground truth: it measures the decision free of reading errors.

```python
run("-m", "invoice_triage.evaluate", "--folds", "5")
```

> ## 6. OCR of every invoice (GPU, cached)

```python
run("-m", "invoice_triage.pipeline", "--split", "train", "--ocr-only")
run("-m", "invoice_triage.pipeline", "--split", "test", "--ocr-only")
```

> ## 7. Train: extract, check, decide — and score
> 
> Each invoice's few-shot examples are other train invoices, never itself. Each decision comes from
> a model fitted on the other folds of this run, so the train score is an honest estimate. The
> run's audit log (`train_submission.audit.jsonl`) is what the test decisions are fitted on.

```python
run("-m", "invoice_triage.pipeline", "--split", "train", "--out", str(WORK / "train_submission.csv"))
run("-m", "invoice_triage.report", str(WORK / "train_submission.csv"), "--no-log")
```

> ## 8. Test: the submission

```python
# The decision model is fitted on the flags of the train run: the same reading errors as test.
run(
    "-m", "invoice_triage.pipeline", "--split", "test",
    "--train-audit", str(WORK / "train_submission.audit.jsonl"),
    "--out", str(WORK / "submission.csv"),
)

import pandas as pd  # noqa: E402
from utils.metric import SubmissionReader  # noqa: E402

submission = pd.read_csv(WORK / "submission.csv", dtype=str, keep_default_na=False)
predictions = SubmissionReader.read_predictions(submission)
test_ids = {path.stem for path in (DATA / "test").glob("*.pdf")}
assert list(submission.columns) == ["id", "extraction", "disposition"]
assert {p.id for p in predictions} == test_ids, "one row per test invoice"
assert all(p.extraction is not None and p.disposition is not None for p in predictions)
print(len(submission), "rows;", submission["disposition"].value_counts().to_dict())
```

> ## 9. What decided — from the audit log

```python
import json  # noqa: E402
from collections import Counter  # noqa: E402

records = [json.loads(line) for line in open(WORK / "submission.audit.jsonl", encoding="utf-8")]
rules = Counter(rule for r in records for rule in r["decision"]["hard_rule_hits"])
decided_by = Counter(r["decision"]["decided_by"] for r in records)
repairs = Counter(repair.split()[0] for r in records for repair in r["repairs"])
print("decided by:", dict(decided_by))
print("hard rules that refused (an invoice may hit several):", rules.most_common())
print("repairs of the extraction:", repairs.most_common())
```

> `/kaggle/working/submission.csv` is the file to submit to the competition. The audit log
> `submission.audit.jsonl` holds, for every invoice, the extraction, the repairs, every check with
> its evidence and the decision.


## 5. Configuration and build files

### `pyproject.toml`

The dependencies added (`uv add`) and the **CUDA build of torch** for Windows and Linux. torch and
torchvision come from PyTorch's CUDA 13.0 index, so OCR and TabPFN run on an NVIDIA GPU.

```toml
[project]
name = "to-pay-or-not-to-pay"
version = "0.1.0"
description = "Hack Apertus Basel, the challenge of Artificialy: read the invoices and decide which ones to pay."
readme = "README.md"
license = "Apache-2.0"
requires-python = ">=3.12"

# What `utils/` needs, in the versions Kaggle scores with. Add yours with `uv add <package>`.
dependencies = [
    "docling>=2.156.0",
    "openai>=3.63.0",
    "pandas>=2.3,<3",
    "pillow>=13.0.0",
    "pydantic>=2.10,<3",
    "pypdfium2>=5.15.2",
    "python-dotenv>=1.2.4",
    "rapidfuzz>=3.14.7",
    "scikit-learn>=1.9.1",
    "tabpfn>=10.3.0",
    "torch>=2.14",
    "torchvision>=0.29",
    "zxing-cpp>=3.2.1",
]

# torch with CUDA on Windows and Linux (OCR and TabPFN on an NVIDIA GPU); it still runs on CPU.
[[tool.uv.index]]
name = "pytorch-cu130"
url = "https://download.pytorch.org/whl/cu130"
explicit = true

[tool.uv.sources]
torch = [{ index = "pytorch-cu130", marker = "sys_platform == 'win32' or sys_platform == 'linux'" }]
torchvision = [{ index = "pytorch-cu130", marker = "sys_platform == 'win32' or sys_platform == 'linux'" }]
```

### `.env.example`

The template of the local `.env`: the gateway settings and, optionally, where packages and model
weights are cached (`D:\ml-cache` on this machine). The real `.env` holds the key and is ignored by Git.

```ini
LLM_NAME=apertus-v1-5-70b
LLM_BASE_URL=https://gateway.keera.ch/api/v1
LLM_API_KEY=
# Optional: where packages and model weights are cached
# UV_CACHE_DIR=
# HF_HOME=
# TABPFN_MODEL_CACHE_DIR=
# TORCH_HOME=
# EASYOCR_MODULE_PATH=
```

### `Makefile` (target added)

`make kaggle-bundle` zips the **committed** code with its commit id into `dist/invoice-triage-code.zip`, for the Kaggle notebook. It refuses to run with uncommitted changes, so a bundle is always a commit.

```makefile
kaggle-bundle: # zip the committed code into dist/ as a Kaggle dataset for notebooks/kaggle_pipeline.ipynb
	@git diff --quiet HEAD || { echo "Commit your changes first: the bundle is a commit."; exit 1; }
	mkdir -p dist
	git rev-parse HEAD > dist/COMMIT.txt
	git archive --format=zip --add-file=dist/COMMIT.txt -o dist/invoice-triage-code.zip HEAD
	@echo "Upload dist/invoice-triage-code.zip as a private Kaggle dataset named invoice-triage-code."
```

### `.gitignore` (lines added)

Run caches, run outputs and bundles stay out of Git, like the data and `.env` already did.

```gitignore
# Caches of a run: OCR, QR and model answers
/cache/
/runs/

# Bundles of the code for Kaggle
/dist/
```

## 6. How to run

```shell
make install                                              # environment (uv)
uv run python -m invoice_triage.evaluate                  # decision alone, 5-fold CV on train
uv run python -m invoice_triage.pipeline --split train --limit 20 --out runs/train20.csv
make score PREDICTIONS=runs/train20.csv ONLY_SUBMITTED=true
uv run python -m invoice_triage.pipeline --split train --out runs/train400.csv
uv run python -m invoice_triage.evaluate --audit runs/train400.audit.jsonl
uv run python -m invoice_triage.pipeline --split test --out submission.csv
make test                                                 # tests
make kaggle-bundle                                        # code for the Kaggle notebook
```

Every stage is cached in `cache/`: a rerun reuses OCR results and model answers, and gives the same
`submission.csv`.
