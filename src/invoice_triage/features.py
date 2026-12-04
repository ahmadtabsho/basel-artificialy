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

from . import checks, merged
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
    # M4 (merged.py): classifier inputs from the paid history; absent from older audit logs.
    issue_day_off_billing_day: bool | None = None
    issue_date_of_paid_invoice: bool | None = None
    evidence: list[str] = Field(default_factory=list)

    def failed(self) -> list[str]:
        """The names of the boolean checks that failed."""
        exclude = {"evidence", "issue_day_off_billing_day", "issue_date_of_paid_invoice"}
        return [name for name, value in self.model_dump(exclude=exclude).items() if value is True]

    def as_features(self) -> dict[str, float]:
        """The flags as numbers for a tabular model; an undecided check is NaN."""
        exclude = {"evidence"}
        if not merged.enabled("M4"):
            exclude |= {"issue_day_off_billing_day", "issue_date_of_paid_invoice"}
        values = self.model_dump(exclude=exclude)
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
    off_day, paid_date = merged.history_flags(extraction, database)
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
        issue_day_off_billing_day=off_day,
        issue_date_of_paid_invoice=paid_date,
        evidence=evidence,
    )


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
