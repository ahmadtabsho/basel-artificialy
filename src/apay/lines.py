"""Line items: Apertus lists them, plain code checks them.

Train shows refused invoices whose header fields are all fine but whose *lines* hide the problem,
e.g. one line of an article with an absurd quantity (Gruyère 112.5 kg next to 1.2 kg, safety
shoes x1000 next to x50 and x150). Line items are not scored, so they are only used to decide.
"""

from __future__ import annotations

import statistics
from collections import defaultdict

from pydantic import BaseModel, Field, ValidationError

from . import llm


class LineItem(BaseModel):
    sku: str | None = Field(default=None, description="Article / product code, e.g. MOR-978.")
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = Field(default=None, description="Line total as printed.")


class LineItems(BaseModel):
    lines: list[LineItem] = Field(default_factory=list)


SYSTEM = """You list the line items of a vendor invoice. One entry per billed line, in order.
Copy numbers exactly as printed (1'234.50, 1.234,50 -> 1234.5; "235.-" -> 235). Do not list
delivery-note or date rows as lines, and do not list VAT summary or total rows.
Answer with one JSON object {"lines": [...]} following the schema, nothing else."""


def extract_lines(text: str) -> LineItems:
    raw = llm.chat_json(
        SYSTEM,
        f"JSON schema:\n{LineItems.model_json_schema()}\n\nInvoice text:\n{text}",
        schema=LineItems.model_json_schema(),
        max_tokens=4000,
    )
    try:
        return LineItems.model_validate(raw)
    except ValidationError:
        return LineItems()


def line_checks(items: LineItems, subtotal: float | None) -> dict:
    """Measurements only; decide.py chooses thresholds after checking them on `pay` invoices."""
    lines = [x for x in items.lines if x.quantity is not None]
    by_sku: dict[str, list[float]] = defaultdict(list)
    for x in lines:
        if x.sku:
            by_sku[x.sku.strip().upper()].append(x.quantity)

    # Largest quantity of an article relative to the median of its other lines
    qty_outlier = 0.0
    for qs in by_sku.values():
        if len(qs) >= 2:
            top = max(qs)
            rest = sorted(qs)
            rest.remove(top)
            base = statistics.median(rest)
            if base > 0:
                qty_outlier = max(qty_outlier, top / base)

    # Lines whose amount is not quantity x unit price
    bad_products = sum(
        1 for x in lines
        if x.unit_price is not None and x.amount is not None
        and abs(x.quantity * x.unit_price - x.amount) > max(0.05, 0.005 * abs(x.amount))
    )
    amounts = [x.amount for x in items.lines if x.amount is not None]
    sum_gap = (abs(sum(amounts) - subtotal) / subtotal) if (amounts and subtotal) else None
    return {"n_lines": len(items.lines), "qty_outlier": round(qty_outlier, 2),
            "bad_products": bad_products, "sum_gap": None if sum_gap is None else round(sum_gap, 4)}
