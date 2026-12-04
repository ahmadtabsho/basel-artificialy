"""Second opinion: re-read the fields a decision hangs on, from an independent OCR, before acting.

Most wrong decisions on train after v2 are misreads, not missed rules: a subtotal read off the
wrong row makes total/subtotal look like a planted error (pay refused), or hides one (not_pay
paid). The check is only run where it can matter:

  * the invoice is refused only by rules a single misread can trigger, or
  * the VAT block contradicts the header (VAT base != subtotal, subtotal + VAT != total).

The page is read again with full-page RapidOCR at 300 dpi (the main read is Docling at 200 dpi
with table layout), and Apertus is asked for just the disputed amounts. A re-read value is used
only if it is printed in either OCR text; deterministic code still makes the decision.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, ValidationError

from utils.models import InvoiceExtraction

from . import llm
from .documents import Document, load
from .ocr.footer import _engine

DPI = 300

# Reasons a single misread can produce. Anything else (blacklist, unknown vendor, duplicate,
# QR amount mismatch, ...) is never second-guessed.
FRAGILE = ("total/subtotal", "missing total", "IBAN checksum", "UID checksum")


class Amounts(BaseModel):
    subtotal: float | None = Field(default=None, description="Net total before VAT.")
    total: float | None = Field(default=None, description="Gross amount to pay.")
    vat_total: float | None = Field(default=None, description="Total VAT amount as printed.")


SYSTEM = """You read three amounts off a vendor invoice, exactly as printed.
subtotal = the net total before VAT (Zwischentotal, Netto, Total HT, Imponibile, Net total).
total = the gross amount to pay including VAT (Total, Gesamtbetrag, Total TTC, Totale, Amount due).
vat_total = the total VAT amount (MWST, TVA, IVA, USt, VAT), summed over rates only if printed so.
Never compute any of them from other numbers: if one is not printed, it is null.
Amounts as plain numbers: 1'234.50, 1.234,50 and Fr. 1 234.50 are all 1234.5.
Answer with one JSON object following the schema, nothing else."""


def page_text(doc: Document) -> str:
    hi = load(doc.path, DPI)
    return "\n\f\n".join("\n".join(_engine()(p.image).txts or []) for p in hi.pages)


def reread_amounts(text: str) -> Amounts:
    raw = llm.chat_json(SYSTEM, f"JSON schema:\n{Amounts.model_json_schema()}\n\nInvoice text:\n{text}",
                        schema=Amounts.model_json_schema(), max_tokens=200)
    try:
        return Amounts.model_validate(raw)
    except ValidationError:
        return Amounts()


def is_fragile(reasons: list[str]) -> bool:
    return bool(reasons) and all(any(r.startswith(f) for f in FRAGILE) for r in reasons)


# subtotal + VAT may differ from the total by rounding only
VAT_TOLERANCE = 0.05


def vat_gap(subtotal: float | None, total: float | None, vat: float | None) -> float | None:
    return None if None in (subtotal, total, vat) else abs(subtotal + vat - total)


def needed(reasons: list[str], ex: InvoiceExtraction, vat_total: float | None) -> bool:
    """Re-read when a refusal hangs on a single misread, or when the VAT block disagrees."""
    if reasons:
        return is_fragile(reasons)
    if vat_total is None:  # the VAT stage read nothing: get the VAT from the second read
        return ex.subtotal is not None and ex.total is not None
    gap = vat_gap(ex.subtotal, ex.total, vat_total)
    return gap is not None and gap > VAT_TOLERANCE


def second_opinion(ex: InvoiceExtraction, first_vats: list[float], again: Amounts,
                   printed: set[float], decide_fn,
                   multi_rate: bool = False) -> tuple[InvoiceExtraction, list[str]]:
    """Combine the two reads; `decide_fn(ex) -> reasons` is the deterministic rule set.

    first_vats: the VAT amounts the VAT stage gives (printed VAT total, sum of the VAT lines).

    * Re-read values are used only if they resolve the conflict and are printed somewhere
      (a missing total is never filled by a computed one).
    * If both reads found a total and they differ, nothing is relaxed.
    * The VAT rule (subtotal + VAT != total) fires only if every VAT reading shows the gap and
      no printed amount equals total - VAT. If one does, that amount is the real subtotal and
      ours was misread (e.g. only one of two VAT rates' bases): it is taken, not refused.
      Test v3 showed both cases: 2 invoices with a second VAT rate refused by mistake.
    """
    first = ex
    vats = [v for v in [*first_vats, again.vat_total] if v is not None]

    candidate = ex.model_copy(deep=True)
    disagree = ex.total is not None and again.total is not None and abs(again.total - ex.total) > 0.005
    if not disagree:
        if again.subtotal is not None and round(again.subtotal, 2) in printed:
            candidate.subtotal = again.subtotal
        if ex.total is None and again.total is not None and round(again.total, 2) in printed:
            candidate.total = again.total

    def verdict(e: InvoiceExtraction) -> tuple[InvoiceExtraction, list[str]]:
        reasons = decide_fn(e)
        if reasons or e.total is None or not vats:
            return e, reasons
        if all(vat_gap(e.subtotal, e.total, v) <= VAT_TOLERANCE for v in vats
               if e.subtotal is not None):
            return e, reasons
        # With several VAT rates our subtotal may be one rate's base: a printed total - VAT is
        # then the real subtotal. With one rate a printed base that differs from the printed
        # net total is the planted error itself (test doc-b14e), so it is not used.
        for v in (vats if multi_rate else []):
            net = round(e.total - v, 2)
            if net in printed and net > 0:
                fixed = e.model_copy(deep=True)
                fixed.subtotal = net
                if not decide_fn(fixed):
                    return fixed, []
        gaps = [vat_gap(e.subtotal, e.total, v) for v in vats]
        if e.subtotal is not None and all(g > VAT_TOLERANCE for g in gaps):
            return e, [f"subtotal + VAT != total (off by {min(gaps):.2f})"]
        return e, reasons

    # Prefer the re-read only when it ends the dispute; otherwise keep the first read.
    e2, r2 = verdict(candidate)
    if not r2:
        return e2, r2
    return verdict(first)
