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

from utils.constants import SubmissionColumn
from utils.logging_setup import setup_logger
from utils.metric import SubmissionReader
from utils.models import InvoiceExtraction

from . import checks
from .config import CACHE_DIR, DATA_DIR, LLM_NAME, TRAIN_LABELS_PATH
from .db import CompanyDatabase
from .decide import Decision, DecisionModel
from .features import ExtractionExtras, InvoiceFlags, batch_keys, compute_flags
from .llm import ApertusClient
from .tools.document import read_document
from .tools.examples import ExampleIndex
from .tools.extract import extract_fields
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


def repair_copy_errors(extraction: InvoiceExtraction, text: str, qr: PaymentQr | None) -> list[str]:
    """Mend an IBAN or a QR reference the model miscopied; say what was mended."""
    repairs = []
    ibans = checks.valid_ibans_in(text)
    if qr and qr.iban and checks.iban_is_valid(qr.iban):
        ibans.append(checks.compact(qr.iban))
    repaired = checks.repair_copied_value(extraction.payment.iban, ibans, checks.iban_is_valid)
    # An IBAN this invoice does not print (e.g. copied from an example of the same vendor) is
    # replaced by the one valid IBAN it does print.
    printed = checks.compact(text) + (checks.compact(qr.iban) if qr and qr.iban else "")
    if repaired and checks.compact(repaired) not in printed and len(ibans) == 1:
        repaired = ibans[0]
    if repaired != extraction.payment.iban:
        repairs.append(f"iban {extraction.payment.iban!r} -> {repaired!r}")
        extraction.payment.iban = repaired

    # An invoice number has a digit; a word such as 'Invoice' or 'Rechnung' is no number.
    if extraction.number is not None and not any(c.isdigit() for c in extraction.number):
        repairs.append(f"number {extraction.number!r} -> None")
        extraction.number = None

    # OCR drops accents (Sàrl -> Sarl); the QR code carries the name exactly. Take it only when
    # the two differ by accents, spaces or punctuation: a real spelling difference is kept.
    name, qr_name = extraction.issuer.name, qr.creditor_name if qr else None
    if name and qr_name and name != qr_name and _letters(name) == _letters(qr_name):
        repairs.append(f"name {name!r} -> {qr_name!r}")
        extraction.issuer.name = qr_name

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

    # A reference is a QR reference or an RF creditor reference, or none.
    if checks.reference_kind(extraction.payment.reference) == "other":
        repairs.append(f"reference {extraction.payment.reference!r} -> None")
        extraction.payment.reference = None

    # An amount whose digits the text does not print was computed, not read.
    text_digits = _digits(text)
    for name in ("subtotal", "total"):
        amount = getattr(extraction, name)
        if amount is not None and not _amount_is_printed(amount, text_digits):
            repairs.append(f"{name} {amount!r} -> None (not printed)")
            setattr(extraction, name, None)

    if checks.reference_kind(extraction.payment.reference) == "qrr" or (
        extraction.payment.reference and extraction.payment.reference.replace(" ", "").isdigit()
    ):
        references = checks.valid_qr_references_in(text)
        if qr and qr.reference and checks.qr_reference_is_valid(qr.reference):
            references.append(checks.compact(qr.reference))
        repaired = checks.repair_copied_value(
            extraction.payment.reference, references, checks.qr_reference_is_valid
        )
        if repaired != extraction.payment.reference:
            repairs.append(f"reference {extraction.payment.reference!r} -> {repaired!r}")
            extraction.payment.reference = repaired
    return repairs


def read_invoice(
    pdf_path: Path, client: ApertusClient, examples: ExampleIndex | None, shots: int
) -> InvoiceRecord:
    text = read_document(pdf_path)
    qr = cached_qr(pdf_path)
    nearest = examples.nearest(text, shots, exclude_id=pdf_path.stem) if examples else None
    result = extract_fields(client, text, qr, nearest)
    repairs = repair_copy_errors(result.extraction, text, qr)
    return InvoiceRecord(
        id=pdf_path.stem,
        qr=qr,
        extraction=result.extraction,
        extras=result.extras,
        repairs=repairs,
    )


def train_decision_model(database: CompanyDatabase) -> DecisionModel:
    """The decision model, fitted on the ground-truth extractions of all of train."""
    truths = SubmissionReader.read_ground_truths(
        pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
    )
    counts = batch_keys([truth.extraction for truth in truths])
    flags = [compute_flags(truth.extraction, database, counts) for truth in truths]
    return DecisionModel("tabpfn").fit(flags, [truth.disposition for truth in truths])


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
    arguments = parser.parse_args()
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
    model = train_decision_model(database)
    for record, decision in zip(records, model.decide([r.flags for r in records]), strict=True):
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
