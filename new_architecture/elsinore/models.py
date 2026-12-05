"""Pydantic models.

* InvoiceExtraction mirrors extraction.schema.json exactly (the submission format).
* LLMSpans is the schema Apertus fills with *verbatim* text spans; all normalisation
  (dates -> ISO, amounts -> float, IBAN spacing) happens deterministically in normalize.py,
  because LLMs silently "fix" typos and mis-convert dates/number formats.
"""
from __future__ import annotations

import datetime as dt
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class Country(str, Enum):
    CH = "CH"; LI = "LI"; DE = "DE"; AT = "AT"; FR = "FR"; MC = "MC"; BE = "BE"; LU = "LU"  # noqa: E702
    NL = "NL"; IT = "IT"; SM = "SM"; IE = "IE"; ES = "ES"; PT = "PT"; FI = "FI"; MT = "MT"; GR = "GR"  # noqa: E702


class Currency(str, Enum):
    CHF = "CHF"
    EUR = "EUR"


class ExtractedAddress(BaseModel):
    street: Optional[str] = None
    house_number: Optional[str] = None
    zip: Optional[str] = None
    city: Optional[str] = None
    country: Optional[Country] = None


class ExtractedParty(BaseModel):
    name: Optional[str] = None
    address: ExtractedAddress = Field(default_factory=ExtractedAddress)
    uid: Optional[str] = None


class ExtractedPayment(BaseModel):
    iban: Optional[str] = None
    reference: Optional[str] = None


class InvoiceExtraction(BaseModel):
    model_config = ConfigDict(use_enum_values=True)
    number: Optional[str] = None
    issued_on: Optional[dt.date] = None
    due_on: Optional[dt.date] = None
    currency: Optional[Currency] = None
    issuer: ExtractedParty = Field(default_factory=ExtractedParty)
    subtotal: Optional[float] = None
    total: Optional[float] = None
    payment: ExtractedPayment = Field(default_factory=ExtractedPayment)

    def to_json(self) -> str:
        return self.model_dump_json()


# ------------------------------------------------------------------ Apertus span schema
class LLMSpans(BaseModel):
    """Everything is copied character-for-character from the document text (or null)."""
    invoice_number: Optional[str] = Field(None, description="Invoice number exactly as printed, without the label")
    issue_date: Optional[str] = Field(None, description="Invoice/issue date exactly as printed")
    due_date: Optional[str] = Field(None, description="Payment due date exactly as printed; null if only a term like '30 days' is given")
    currency: Optional[str] = Field(None, description="Currency code or symbol as printed (CHF, Fr., EUR, €)")
    issuer_name: Optional[str] = Field(None, description="Vendor legal name exactly as printed, typos included")
    issuer_street: Optional[str] = Field(None, description="Vendor street name without house number")
    issuer_house_number: Optional[str] = None
    issuer_zip: Optional[str] = None
    issuer_city: Optional[str] = None
    issuer_country: Optional[str] = Field(None, description="Vendor country as printed (e.g. Schweiz, Suisse, Italia)")
    issuer_uid: Optional[str] = Field(None, description="Vendor company id, e.g. CHE-123.456.789, as printed")
    subtotal: Optional[str] = Field(None, description="Net total before VAT, as printed")
    vat_rate: Optional[str] = Field(None, description="VAT rate as printed, e.g. 8.1 %")
    vat_amount: Optional[str] = Field(None, description="Total VAT amount as printed (if several rates: the total VAT, or null if no total VAT line)")
    vat_amounts: list[str] = Field(default_factory=list, description="Every VAT amount line printed (one per VAT rate), amount only, as printed")
    total: Optional[str] = Field(None, description="Gross total to pay, as printed")
    adjustments: list[str] = Field(
        default_factory=list, description="Every other amount line of the totals block that is not the subtotal, a VAT "
                                          "amount or the total: discount/rebate, shipping or fee, rounding, deposit "
                                          "already paid. Label and amount with its sign, as printed (e.g. "
                                          "'Rabatt 5 % -148.15'). Empty for almost all invoices")
    amount_due: Optional[str] = Field(None, description="Amount still to pay if printed apart from the total (after a "
                                                        "deposit or advance payment), as printed; else null")
    iban: Optional[str] = Field(None, description="IBAN to pay to, as printed")
    payment_reference: Optional[str] = Field(None, description="Payment reference (QR reference / RF creditor reference), as printed")
    recipient_name: Optional[str] = Field(None, description="Name of the invoiced customer (bill-to)")
    recipient_address: Optional[str] = Field(None, description="Bill-to address as printed, one line")
    payment_terms: Optional[str] = Field(None, description="Payment terms sentence, e.g. 'zahlbar innert 30 Tagen'")
    unusual_instructions: Optional[str] = Field(
        None, description="Only if the invoice explicitly asks to pay to a NEW/CHANGED bank account, to a third party, or "
                          "urgently: that sentence verbatim. Otherwise null (normal for almost all invoices)")
    line_item_totals: list[str] = Field(
        default_factory=list, description="ONLY the amount in the line-total column of each invoice line (e.g. \"9'375.00\"), "
                                          "no descriptions, each line once, at most 30 entries")
