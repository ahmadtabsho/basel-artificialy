"""Stage 4b: read the VAT block and check that it adds up (rule D5).

Why: on the ground truth of train, rules D0-D4 miss 13 `not_pay` invoices. All of them print a
VAT block that contradicts itself, while total/subtotal still looks like a VAT markup:
  * 00076: VAT 8.1 % on 2963.00 printed as 240.00, but total = subtotal = 2963.00
  * 00067: 8.1 % of 1950.50 printed as 50.71; total 2108.49 = subtotal + the right VAT
The scored extraction has no VAT field, so Apertus reads the block in a separate, cached call.

Fail-open: if the block cannot be read, no rule fires (a false refusal costs as much as a miss).
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field, ValidationError

from . import llm

log = logging.getLogger(__name__)

# Swiss amounts are rounded to 0.05 (Rappen); line-wise rounding adds a few cents more.
TOLERANCE = 0.06


class VatLine(BaseModel):
    rate: float | None = Field(default=None, description="VAT rate in percent, e.g. 8.1")
    base: float | None = Field(default=None, description="Net amount the rate applies to")
    amount: float | None = Field(default=None, description="VAT amount printed for this rate")


class VatBlock(BaseModel):
    subtotal: float | None = Field(default=None, description="Net total before VAT, as printed")
    vat_lines: list[VatLine] = Field(default_factory=list)
    vat_total: float | None = Field(default=None, description="Total VAT amount, as printed")
    total: float | None = Field(default=None, description="Gross total to pay, as printed")


SYSTEM = """You read the totals section of a vendor invoice (German, French, Italian or English).
Copy the numbers exactly as printed, even if they are arithmetically wrong. Never compute,
correct or fill in a value that is not printed: use null instead.
- subtotal: net total before VAT (Zwischentotal, Total netto, Sous-total, Imponibile, Subtotal).
- vat_lines: one entry per VAT rate in the VAT breakdown (MWST / TVA / IVA / VAT): the rate in
  percent, the base it applies to, and the VAT amount printed for it.
- vat_total: the total VAT amount printed, if any.
- total: the gross amount to pay (Total, Total dû, Totale, Total due).
- Amounts as plain numbers: 1'234.50, 1.234,50 and Fr. 1 234.50 are all 1234.5.
Answer with one JSON object that follows the schema, nothing else."""


def read(text: str) -> VatBlock:
    raw = llm.chat_json(SYSTEM, f"JSON schema:\n{VatBlock.model_json_schema()}\n\nInvoice text:\n{text}",
                        schema=VatBlock.model_json_schema(), max_tokens=600)
    try:
        return VatBlock.model_validate(raw)
    except ValidationError:
        log.warning("VAT block unreadable: %s", raw)
        return VatBlock()


def ground(v: VatBlock, printed: set[float]) -> VatBlock:
    """Drop every amount that is printed nowhere in the text: Apertus computed it.

    Same principle as the total grounding in normalize.py. Without it, a VAT read that adds
    subtotal + VAT itself (doc-ba68a7aa1ea8: 17'376 + 1'407.46) makes a broken invoice look
    consistent. Rates are kept: "8.1 %" is not always tokenised as a number.
    """
    keep = lambda x: x if x is not None and round(x, 2) in printed else None
    return VatBlock(
        subtotal=keep(v.subtotal), vat_total=keep(v.vat_total), total=keep(v.total),
        vat_lines=[VatLine(rate=line.rate, base=keep(line.base), amount=keep(line.amount))
                   for line in v.vat_lines])


def check(v: VatBlock, total: float | None = None) -> list[str]:
    """Why the printed amounts cannot add up; empty when they can, or when too little was read.

    `total` comes from a more reliable source than the VAT read (QR amount, else the main
    extraction): asked for the VAT block, Apertus sometimes computes the total instead of copying
    it (2 of 13 targets on the sample). The OCR text of a table can also be read with its columns
    swapped, so the invoice passes if ANY reading adds up: a subtotal candidate (printed subtotal,
    one base) plus a VAT candidate (printed VAT total, sum of the amounts, one non-zero amount)
    equal to the total. It fires only when none does.

    Deliberately NOT candidates: the main extraction's subtotal (the model back-computed
    total - VAT on 00076, hiding the error) and the sum of the bases (on 0025/2024 the planted
    error IS a subtotal that differs from the sum of the bases).
    """
    total = total if total is not None else v.total
    amounts = [x.amount for x in v.vat_lines if x.amount is not None]
    bases = [x.base for x in v.vat_lines if x.base is not None]
    vats = {a for a in [v.vat_total, sum(amounts) if amounts else None, *amounts]
            if a is not None and a != 0}
    subs = {b for b in [v.subtotal, *bases] if b is not None}
    if total is None or not vats or not subs:
        return []  # no VAT printed, or not enough read: fail open
    if any(abs(s + t - total) <= TOLERANCE for s in subs for t in vats):
        return []
    best = min(((s, t) for s in subs for t in vats), key=lambda st: abs(st[0] + st[1] - total))
    return [f"VAT block does not add up: {best[0]:.2f} + VAT {best[1]:.2f} != total {total:.2f}"]
