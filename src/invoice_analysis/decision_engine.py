"""Eleven-rule benchmark: frozen ten-rule baseline plus printed-VAT evidence.

``disposition`` remains a binary benchmark classification, not payment authority.
Missing/conflicting/invalid VAT evidence sets ``requires_review`` and prevents
``auto_pay_eligible`` even when the binary classification is pay.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from baseline_decision_engine import (
    DecisionEngine as BaselineDecisionEngine,
    is_valid_iban,
    normalize_iban,
    normalize_text,
    normalize_uid,
)


CENT = Decimal("0.01")


@dataclass(frozen=True)
class VatEvidence:
    """Financial evidence only; no document ID, label, hard flag or prediction.

    Provide either alternative readings of the *overall printed VAT total*, or
    a saved absolute reconciliation residual from the upstream extraction.
    Candidates are alternatives, NOT VAT line items to add together.
    A saved residual cannot establish which printed values produced it.
    """

    printed_vat_candidates: tuple | None = None
    saved_residual: object | None = None

    def __post_init__(self):
        if self.printed_vat_candidates is not None and self.saved_residual is not None:
            raise ValueError("Supply printed VAT candidates OR a saved residual, not both")
        if self.printed_vat_candidates is not None:
            object.__setattr__(self, "printed_vat_candidates", tuple(self.printed_vat_candidates))


def _decimal(value):
    if value is None or isinstance(value, bool):
        raise ValueError("A finite monetary value is required")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("A finite monetary value is required") from exc
    if not result.is_finite():
        raise ValueError("A finite monetary value is required")
    return result


def reconcile_vat(extraction, evidence=None, tolerance=CENT):
    """Inspect VAT independently of labels; unknown evidence is never a pass.

    Round the absolute residual to cents (ROUND_HALF_UP), then compare with a
    configurable nonnegative tolerance, default 0.01. Do not infer VAT from a
    rate, replace a printed value, or choose a candidate because it balances.
    """
    tolerance = _decimal(tolerance)
    if tolerance < 0:
        raise ValueError("VAT tolerance must be nonnegative")
    if evidence is not None and not isinstance(evidence, VatEvidence):
        raise TypeError("VAT input must be VatEvidence, not an unrestricted record")
    result = {
        "status": "missing", "source": None, "residual": None,
        "tolerance": str(tolerance), "requires_review": True,
    }
    if evidence is None:
        return result
    try:
        if evidence.saved_residual is not None:
            result["source"] = "saved_residual"
            residual = _decimal(evidence.saved_residual)
            if residual < 0:
                raise ValueError("Saved absolute residual cannot be negative")
        elif evidence.printed_vat_candidates:
            result["source"] = "printed_candidates"
            candidates = [_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
                          for value in evidence.printed_vat_candidates]
            # Contradictory readings remain contradictory even if one balances.
            if len(set(candidates)) != 1:
                result["status"] = "conflicting"
                return result
            if extraction.get("subtotal") is None or extraction.get("total") is None:
                return result
            residual = abs(_decimal(extraction["total"])
                           - _decimal(extraction["subtotal"]) - candidates[0])
        else:
            return result
        residual = residual.quantize(CENT, rounding=ROUND_HALF_UP)
    except (ValueError, InvalidOperation):
        result["status"] = "invalid"
        return result
    result.update(
        status="inconsistent" if residual > tolerance else "consistent",
        residual=str(residual), requires_review=False,
    )
    return result


class DecisionEngine(BaselineDecisionEngine):
    """Add rule 11 without changing the baseline's ten rules or database logic."""

    def classify_invoice(self, extraction, *, vat_evidence=None):
        result = super().classify_invoice(extraction)
        vat = reconcile_vat(extraction, vat_evidence)
        reasons = list(result["reasons"])
        if vat["status"] == "inconsistent":
            reasons.append("vat_reconciliation")
        disposition = "not_pay" if reasons else "pay"
        return {
            "disposition": disposition,
            "reasons": reasons,
            "vat_reconciliation": vat,
            "requires_review": vat["requires_review"],
            "auto_pay_eligible": disposition == "pay" and not vat["requires_review"],
        }
