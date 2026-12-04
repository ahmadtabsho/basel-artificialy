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
