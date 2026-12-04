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
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from pydantic import BaseModel
from sklearn.model_selection import StratifiedKFold

from utils.constants import Disposition, SubmissionColumn
from utils.logging_setup import setup_logger
from utils.metric import SubmissionReader
from utils.models import InvoiceExtraction

from . import checks, merged
from .config import CACHE_DIR, DATA_DIR, LLM_NAME, RANDOM_SEED, TRAIN_LABELS_PATH
from .db import CompanyDatabase
from .decide import Decision, DecisionModel
from .features import (
    AMOUNT_TOLERANCE,
    ExtractionExtras,
    InvoiceFlags,
    batch_keys,
    compute_flags,
)
from .llm import ApertusClient
from .tools.document import read_document
from .tools.examples import ExampleIndex
from .tools.extract import extract_fields, verify_amounts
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


# An amount with thousands groups (1.777,74  22'832.81  1 234.50) or a plain one (12.5, 593,65).
# Spaces as a thousands mark are ambiguous next to another amount ("593,65 635,08"), so the
# text is read both ways and every reading counts as printed.
AMOUNT_GROUPED = (
    r"(?<![\d.,'’])\d{{1,3}}(?:[{sep}]\d{{3}})+(?:[.,]\d{{1,2}})?(?![\d])",
    r"(?<![\d.,'’])\d+(?:[.,]\d{1,2})?(?![\d])",
)
AMOUNT_PATTERNS = [
    re.compile(AMOUNT_GROUPED[0].format(sep="'’.,")),
    re.compile(AMOUNT_GROUPED[0].format(sep="'’., \u202f\u00a0")),
    re.compile(AMOUNT_GROUPED[1]),
]


def _amount_value(token: str) -> float:
    match = re.fullmatch(r"(.*\d)[.,](\d{1,2})", token)
    whole, cents = (match.group(1), match.group(2)) if match else (token, "0")
    return round(float(re.sub(r"\D", "", whole) + "." + cents), 2)


def printed_amounts(text: str) -> set[float]:
    """Every amount printed in the text, parsed as a whole: 22.832,81 and 22'832.81 are both
    22832.81. Comparing whole values stops a truncated read (22.832 from 22.832,81) from
    passing as printed, which a digits-only substring check let through (test doc-14c7)."""
    return {_amount_value(m.group()) for p in AMOUNT_PATTERNS for m in p.finditer(text)}


def _is_printed_vendor_uid(uid: str, text: str) -> bool:
    """Whether a UID looks like a Swiss UID, is not the recipient's, and is printed in the text."""
    digits = _digits(uid)
    return (
        checks.normalize_uid(uid).startswith("CHE")
        and len(digits) == 9
        and checks.normalize_uid(uid) != checks.RECIPIENT_UID
        and digits in _digits(text)
    )


def _iban_is_printed(iban: str, text: str, qr: PaymentQr | None) -> bool:
    """Whether the invoice shows this IBAN: in its QR code, or its digits in the text.

    Digits only, because OCR splits IBANs into groups and misreads their letters.
    """
    if qr and qr.iban and checks.compact(qr.iban) == checks.compact(iban):
        return True
    digits = _digits(checks.compact(iban)[2:])
    return len(digits) >= 10 and digits in _digits(text)


def repair_copy_errors(extraction: InvoiceExtraction, text: str, qr: PaymentQr | None) -> list[str]:
    """Mend values the model miscopied, and drop values the invoice does not show; say what."""
    repairs = []

    # IBAN. Candidates: the valid IBANs the text prints, and the QR code's (once).
    ibans = checks.valid_ibans_in(text)
    if qr and qr.iban and checks.iban_is_valid(qr.iban):
        ibans = list(dict.fromkeys([*ibans, checks.compact(qr.iban)]))
    iban = extraction.payment.iban
    repaired = checks.repair_copied_value(iban, ibans, checks.iban_is_valid)
    # An IBAN the invoice does not show (copied from an example of the same vendor, or made
    # up) hides a missing or changed bank account: replace it by the one IBAN the invoice
    # shows, or drop it. An empty one takes the one IBAN the invoice shows.
    if (repaired and not _iban_is_printed(repaired, text, qr)) or (not repaired and ibans):
        repaired = ibans[0] if len(ibans) == 1 else None
    if repaired != iban:
        repairs.append(f"iban {iban!r} -> {repaired!r}")
        extraction.payment.iban = repaired

    # An invoice number has a digit and is printed (in the text or the QR code's message); a
    # word such as 'Invoice', or a number copied from an example, is no number.
    number = extraction.number
    shown = _letters(text + " " + (qr.message or "" if qr else ""))
    if number is not None and (
        not any(c.isdigit() for c in number) or _letters(number) not in shown
    ):
        repairs.append(f"number {number!r} -> None")
        extraction.number = None

    # OCR drops accents (Sàrl -> Sarl); the QR code carries them exactly. Take its value only
    # when the two differ by accents, spaces or punctuation: a real difference is kept.
    if qr:
        address = extraction.issuer.address
        for owner, field, qr_value in (
            (extraction.issuer, "name", qr.creditor_name),
            (address, "street", qr.creditor_street),
            (address, "city", qr.creditor_city),
        ):
            value = getattr(owner, field)
            if value and qr_value and value != qr_value and _letters(value) == _letters(qr_value):
                repairs.append(f"{field} {value!r} -> {qr_value!r}")
                setattr(owner, field, qr_value)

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

    # A miscopied QR reference (a dropped or misread digit) is mended first; then anything that
    # is neither a QR reference nor an RF creditor reference is dropped.
    reference = extraction.payment.reference
    if reference and checks.compact(reference).isdigit():
        references = checks.valid_qr_references_in(text)
        if qr and qr.reference and checks.qr_reference_is_valid(qr.reference):
            references = list(dict.fromkeys([*references, checks.compact(qr.reference)]))
        repaired = checks.repair_copied_value(reference, references, checks.qr_reference_is_valid)
        if repaired != reference:
            repairs.append(f"reference {reference!r} -> {repaired!r}")
            extraction.payment.reference = repaired
    if checks.reference_kind(extraction.payment.reference) == "other":
        repairs.append(f"reference {extraction.payment.reference!r} -> None")
        extraction.payment.reference = None

    # An amount whose digits the text does not print was computed, not read; a total equal to
    # the QR code's amount is read (OCR may have garbled the printed one).
    text_digits = _digits(text)
    for field in ("subtotal", "total"):
        amount = getattr(extraction, field)
        if amount is None or _amount_is_printed(amount, text_digits):
            continue
        if field == "total" and qr and qr.amount is not None and abs(qr.amount - amount) < 0.005:
            continue
        repairs.append(f"{field} {amount!r} -> None (not printed)")
        setattr(extraction, field, None)
    return repairs


def reread_amounts(
    client: ApertusClient, extraction: InvoiceExtraction, extras: ExtractionExtras, text: str
) -> list[str]:
    """Read the amounts again when net + VAT != total; say what changed.

    A misread VAT figure looks like a falsified one. The amounts are read again with a prompt
    about amounts only, which does not say which value would make them add up. A value read
    again replaces the first only if its digits are printed: a printed error stays. On train
    this cleared 4 of 8 good invoices refused for their arithmetic and none of 31 falsified ones.
    """
    net, vat, total = extraction.subtotal, extras.vat_total, extraction.total
    if merged.enabled("M3") and vat is None and net is not None and total is not None:
        pass  # no VAT read at all: read it again so the arithmetic can be checked (merged.py)
    elif net is None or vat is None or total is None or abs(net + vat - total) <= AMOUNT_TOLERANCE:
        return []
    answer = verify_amounts(client, text)
    if answer is None:
        return []
    printed = printed_amounts(text)
    changes = []
    if (
        answer.vat_total is not None
        and answer.vat_total != vat
        and round(answer.vat_total, 2) in printed
    ):
        changes.append(f"vat_total {vat!r} -> {answer.vat_total!r} (read again)")
        extras.vat_total, extras.vat_lines = answer.vat_total, answer.vat_lines
    if (
        answer.subtotal is not None
        and answer.subtotal != net
        and round(answer.subtotal, 2) in printed
    ):
        changes.append(f"subtotal {net!r} -> {answer.subtotal!r} (read again)")
        extraction.subtotal = answer.subtotal
    return changes


def merged_repairs(extraction: InvoiceExtraction, text: str) -> list[str]:
    """Repairs ported from the apay pipeline, each behind its MERGE switch (see merged.py)."""
    repairs = []
    if merged.enabled("M1"):
        number = merged.clean_number(extraction.number, text)
        if number != extraction.number:
            repairs.append(f"number {extraction.number!r} -> {number!r} (shape/label)")
            extraction.number = number
    if merged.enabled("M2") and (repair := merged.fix_issue_date(extraction, text, _database())):
        repairs.append(repair)
    return repairs


_DATABASE: CompanyDatabase | None = None


def _database() -> CompanyDatabase:
    global _DATABASE
    if _DATABASE is None:
        _DATABASE = CompanyDatabase()
    return _DATABASE


def vote_amounts(
    client: ApertusClient,
    pdf_path: Path,
    extraction: InvoiceExtraction,
    extras: ExtractionExtras,
    text: str,
) -> list[str]:
    """M5/M6 (merged.py): read subtotal and VAT again from a sharper crop; change a value only
    when two independent reads agree on another printed one.

    Only on invoices with one VAT rate: with several rates a read may take one rate's base or
    VAT for the invoice's (test doc-69c0, doc-ec38: two rates, refused by mistake in apay v3)."""
    rates = {line.rate_percent for line in extras.vat_lines if line.rate_percent is not None}
    if len(rates) > 1:
        return []
    crop = (
        merged.vlm_crop_text(pdf_path, CACHE_DIR)
        if merged.enabled("M6")
        else merged.totals_crop_text(pdf_path, CACHE_DIR)
    )
    crop_answer = verify_amounts(client, crop) if crop.strip() else None
    if crop_answer is None:
        return []
    net, vat = extraction.subtotal, extras.vat_total
    if (crop_answer.subtotal is None or crop_answer.subtotal == net) and (
        crop_answer.vat_total is None or crop_answer.vat_total == vat
    ):
        return []  # the crop agrees with the first read: nothing to settle
    full_answer = verify_amounts(client, text)  # the third, tie-breaking read (cached)
    amounts = printed_amounts(text) | printed_amounts(crop)
    printed = lambda value: round(value, 2) in amounts
    changes = []
    new_net = merged.vote(
        net, crop_answer.subtotal, full_answer.subtotal if full_answer else None, printed=printed
    )
    if new_net != net:
        changes.append(f"subtotal {net!r} -> {new_net!r} (2 of 3 reads)")
        extraction.subtotal = new_net
    new_vat = merged.vote(
        vat, crop_answer.vat_total, full_answer.vat_total if full_answer else None, printed=printed
    )
    if new_vat != vat:
        changes.append(f"vat_total {vat!r} -> {new_vat!r} (2 of 3 reads)")
        extras.vat_total = new_vat
        extras.vat_lines = (
            full_answer if full_answer and full_answer.vat_total == new_vat else crop_answer
        ).vat_lines
    return changes


def read_invoice(
    pdf_path: Path, client: ApertusClient, examples: ExampleIndex | None, shots: int
) -> InvoiceRecord:
    text = read_document(pdf_path)
    qr = cached_qr(pdf_path)
    nearest = examples.nearest(text, shots, exclude_id=pdf_path.stem) if examples else None
    result = extract_fields(client, text, qr, nearest)
    repairs = repair_copy_errors(result.extraction, text, qr)
    repairs += merged_repairs(result.extraction, text)
    if merged.enabled("M8"):
        repairs += merged.reread_ids(result.extraction, pdf_path, CACHE_DIR)
    repairs += reread_amounts(client, result.extraction, result.extras, text)
    if merged.enabled("M5") or merged.enabled("M6"):
        repairs += vote_amounts(client, pdf_path, result.extraction, result.extras, text)
    return InvoiceRecord(
        id=pdf_path.stem,
        qr=qr,
        extraction=result.extraction,
        extras=result.extras,
        repairs=repairs,
    )


def read_train_labels() -> dict[str, Disposition]:
    truths = SubmissionReader.read_ground_truths(
        pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
    )
    return {truth.id: truth.disposition for truth in truths}


def flags_from_train_audit(audit_path: Path, expected_ids: set[str]) -> dict[str, InvoiceFlags]:
    """The flags a pipeline run computed from its own train extractions, one per train invoice."""
    flags: dict[str, InvoiceFlags] = {}
    with audit_path.open(encoding="utf-8") as audit:
        for line_number, line in enumerate(audit, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if record["id"] in flags:
                raise ValueError(f"{audit_path}:{line_number}: {record['id']} appears twice.")
            if record.get("flags") is None:
                raise ValueError(f"{audit_path}:{line_number}: {record['id']} has no flags.")
            flags[record["id"]] = InvoiceFlags.model_validate(record["flags"])
    missing, extra = expected_ids - flags.keys(), flags.keys() - expected_ids
    if missing or extra:
        raise ValueError(
            f"{audit_path} does not cover train exactly: {len(missing)} missing "
            f"(e.g. {sorted(missing)[:3]}), {len(extra)} not in train (e.g. {sorted(extra)[:3]})."
        )
    return flags


def decide_test(records: list[InvoiceRecord], train_audit: Path) -> list[Decision]:
    """Test decisions from a model fitted on the flags of a train run: the same reading errors."""
    labels = read_train_labels()
    flags = flags_from_train_audit(train_audit, set(labels))
    model = DecisionModel("tabpfn").fit(list(flags.values()), [labels[i] for i in flags])
    return model.decide([record.flags for record in records])


def decide_train(records: list[InvoiceRecord], folds: int = 5) -> list[Decision]:
    """Train decisions, each from a model fitted on the other folds of this run: honest scores.

    A run of too few invoices to split (a quick check) uses a model fitted on the flags of the
    correct extractions instead.
    """
    labels = read_train_labels()
    dispositions = [labels[record.id] for record in records]
    flags = [record.flags for record in records]
    not_pay = sum(d is Disposition.NOT_PAY for d in dispositions)
    if min(not_pay, len(records) - not_pay) < folds * 2:
        database = CompanyDatabase()
        truths = SubmissionReader.read_ground_truths(
            pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        )
        counts = batch_keys([truth.extraction for truth in truths])
        oracle = [compute_flags(truth.extraction, database, counts) for truth in truths]
        model = DecisionModel("tabpfn").fit(oracle, [truth.disposition for truth in truths])
        return model.decide(flags)

    decisions: list[Decision | None] = [None] * len(records)
    splitter = StratifiedKFold(folds, shuffle=True, random_state=RANDOM_SEED)
    for fit_index, decide_index in splitter.split(flags, dispositions):
        model = DecisionModel("tabpfn").fit(
            [flags[i] for i in fit_index], [dispositions[i] for i in fit_index]
        )
        for i, decision in zip(decide_index, model.decide([flags[i] for i in decide_index])):
            decisions[i] = decision
    return decisions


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
    parser.add_argument(
        "--train-audit",
        type=Path,
        help="audit log of a train run: the decision model for test is fitted on its flags "
        "(required with --split test)",
    )
    arguments = parser.parse_args()
    if arguments.split == "test" and not arguments.ocr_only and arguments.train_audit is None:
        parser.error("--split test needs --train-audit (the audit log of a full train run).")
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
    decisions = (
        decide_test(records, arguments.train_audit)
        if arguments.split == "test"
        else decide_train(records)
    )
    for record, decision in zip(records, decisions, strict=True):
        record.decision = decision
    if merged.enabled("M7"):  # spelling of the submitted fields only, after the decisions
        for record in records:
            record.repairs += merged.fix_vendor_spelling(record.extraction, database)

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
