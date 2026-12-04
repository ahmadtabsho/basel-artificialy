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
