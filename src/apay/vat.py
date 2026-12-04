"""VAT summary: Apertus copies the VAT block as printed, plain code checks the arithmetic.

On train, about ten refused invoices have correct header fields (subtotal and total agree
with a VAT markup) but a planted error in the VAT block itself, e.g. base 1950.50 at 8.1 %
next to a printed VAT amount of 50.71 instead of 157.99. The VAT block is not scored, so it
is only used to decide; a misread here can cost a decision but never extraction points.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, ValidationError

from . import llm


class VatLine(BaseModel):
    rate: float | None = Field(default=None, description="VAT rate in percent, e.g. 8.1")
    base: float | None = Field(default=None, description="Net amount this rate applies to.")
    amount: float | None = Field(default=None, description="VAT amount printed for this rate.")


class VatSummary(BaseModel):
    lines: list[VatLine] = Field(default_factory=list)
    vat_total: float | None = Field(default=None, description="Total VAT amount, if printed.")


SYSTEM = """You copy the VAT (MWST / TVA / IVA / USt) information of a vendor invoice.
One entry in "lines" per VAT rate shown, with its rate in percent, the net base it applies to,
and the VAT amount, exactly as printed. Never compute or correct a value: if the invoice prints
a VAT amount that looks wrong, copy it anyway. A value not printed is null.
vat_total = the total VAT amount as printed (null if not printed separately).
If the invoice shows no VAT at all, return {"lines": [], "vat_total": null}.
Amounts as plain numbers: 1'234.50, 1.234,50 and Fr. 1 234.50 are all 1234.5.
Answer with one JSON object following the schema, nothing else."""


def extract_vat(text: str) -> VatSummary:
    raw = llm.chat_json(
        SYSTEM,
        f"JSON schema:\n{VatSummary.model_json_schema()}\n\nInvoice text:\n{text}",
        schema=VatSummary.model_json_schema(),
        max_tokens=800,
    )
    try:
        return VatSummary.model_validate(raw)
    except ValidationError:
        return VatSummary()


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.05, 0.002 * abs(b))


def vat_checks(v: VatSummary, subtotal: float | None, total: float | None) -> dict:
    """Measurements only; decide.py picks the rules after checking them on `pay` invoices."""
    # A printed VAT amount that is not rate x base (rounding to 5 cents tolerated)
    bad_rate = sum(
        1 for x in v.lines
        if x.rate and x.base and x.amount is not None and not _close(x.base * x.rate / 100, x.amount)
    )
    amounts = [x.amount for x in v.lines if x.amount is not None]
    vat = v.vat_total if v.vat_total is not None else (sum(amounts) if amounts else None)
    # subtotal + VAT should be the total
    sum_gap = None
    if subtotal is not None and total is not None and vat is not None:
        sum_gap = round(abs(subtotal + vat - total), 2)
    return {"n_rates": len(v.lines), "bad_rate": bad_rate, "vat": vat, "sum_gap": sum_gap}
