from __future__ import annotations

import argparse
import json
import logging
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from tqdm import tqdm

from src import checks
from src.cache_ocr import cache_pdfs_parallel, get_or_read_doc
from src.config import load_settings
from src.document_reader import DocumentContent, read_header_footer_strips
from src.examples import ExampleIndex
from src.extractor import ApertusExtractor, InvoiceAnalysis, build_db_accent_lookup
from src.id_reread import reread_ids
from src.llm_cache import CachedApertusClient
from src.polish import Register, polish, train_dates, train_references
from src.validator import InvoiceValidator
from src.vendor_dates import VendorBillingDayFixer
from utils.logging_setup import setup_logger
from src.second_read import second_read
from utils.metric import Scorer, SubmissionReader

logger = logging.getLogger(__name__)


def _get_or_read_footer_ocr(pdf_path: Path, cache_dir: Path, split: str) -> str:
    footer_cache = cache_dir.parent / "ocr_latin_footer" / split / f"{pdf_path.stem}.json"
    if footer_cache.exists():
        return json.loads(footer_cache.read_text(encoding="utf-8")).get("text", "")
    text = read_header_footer_strips(pdf_path, dpi=300)
    footer_cache.parent.mkdir(parents=True, exist_ok=True)
    footer_cache.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    return text


def _extract_one(
    pdf_path: Path,
    cache_dir: Path,
    split: str,
    dpi: int,
    extractor: ApertusExtractor,
) -> tuple[str, DocumentContent, InvoiceAnalysis]:
    doc = get_or_read_doc(pdf_path, cache_dir, split, dpi=dpi)
    footer_txt = ""
    if not doc.is_text_pdf and not checks.printed_vendor_uids_in(doc.full_text):
        footer_txt = _get_or_read_footer_ocr(pdf_path, cache_dir, split)
    analysis = extractor.extract(doc, extra_footer_text=footer_txt)
    return doc.doc_id, doc, analysis


def main() -> None:
    parser = argparse.ArgumentParser(description="Run invoice extraction & decision pipeline.")
    parser.add_argument("--split", default="train", help="data/<split> folder: train, test, or a new one (final)")
    parser.add_argument("--limit", type=int, default=20, help="Number of invoices (0 = all).")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dpi", type=int, default=180)
    parser.add_argument("--ocr-workers", type=int, default=3)
    parser.add_argument("--llm-workers", type=int, default=8)
    parser.add_argument("--shots", type=int, default=2, help="Number of 2-shot TF-IDF examples.")
    parser.add_argument(
        "--reread-ids",
        action="store_true",
        help="Read a checksum-failing IBAN/UID again from a 350-dpi OCR (src/id_reread.py).",
    )
    parser.add_argument(
        "--polish",
        action="store_true",
        help="Grounded clean-up of the fields after the decision (src/polish.py).",
    )
    args = parser.parse_args()

    setup_logger()
    settings = load_settings()
    pdf_dir = settings.data_dir / args.split
    pdfs = sorted(pdf_dir.glob("*.pdf"))

    if args.limit > 0 and args.limit < len(pdfs):
        rng = random.Random(args.seed)
        pdfs = sorted(rng.sample(pdfs, args.limit))

    cache_pdfs_parallel(
        pdfs, settings.cache_dir, args.split, dpi=args.dpi, workers=args.ocr_workers
    )

    llm_client = CachedApertusClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_name,
        cache_dir=settings.repo_root / "cache" / "llm",
    )
    accent_lookup = build_db_accent_lookup(settings.db_path)
    date_fixer = VendorBillingDayFixer(settings.db_path)
    example_index = (
        ExampleIndex(settings.data_dir, settings.cache_dir) if args.shots > 0 else None
    )
    extractor = ApertusExtractor(
        client=llm_client,
        accent_lookup=accent_lookup,
        date_fixer=date_fixer,
        example_index=example_index,
        shots=args.shots,
    )
    validator = InvoiceValidator(settings.db_path)

    extracted_by_id: dict[str, tuple[DocumentContent, InvoiceAnalysis]] = {}
    with ThreadPoolExecutor(max_workers=args.llm_workers) as pool:
        futures = {
            pool.submit(_extract_one, pdf_path, settings.cache_dir, args.split, args.dpi, extractor): pdf_path.stem
            for pdf_path in pdfs
        }
        for fut in tqdm(as_completed(futures), total=len(futures), desc=f"Extract {args.split}"):
            doc_id = futures[fut]
            try:
                _, doc, analysis = fut.result()
                extracted_by_id[doc_id] = (doc, analysis)
            except Exception as exc:
                logger.error("Failed on %s: %s", doc_id, exc)

    if args.reread_ids:
        for doc_id, (_, analysis) in extracted_by_id.items():
            for change in reread_ids(analysis.extraction, pdf_dir / f"{doc_id}.pdf", settings.cache_dir):
                logger.info("%s: %s", doc_id, change)

    # Batch duplicate counts across the run
    batch_counts: Counter[tuple[str, str]] = Counter()
    for _, analysis in extracted_by_id.values():
        e = analysis.extraction
        if e.number and e.issuer.uid:
            batch_counts[(checks.normalize_uid(e.issuer.uid), checks.compact(e.number))] += 1

    if args.polish:
        register = Register(settings.db_path)
        example_refs = train_references(settings.data_dir / "train.csv")
        history = train_dates(settings.data_dir / "train.csv")

    rows: list[dict[str, str]] = []
    for pdf_path in pdfs:
        doc_id = pdf_path.stem
        if doc_id not in extracted_by_id:
            rows.append({"id": doc_id, "extraction": "", "disposition": ""})
            continue
        doc, analysis = extracted_by_id[doc_id]
        disposition, reasons = validator.decide(analysis, doc=doc, batch_counts=batch_counts)
        if reasons:
            logger.info("%s -> %s (%s)", doc_id, disposition.value, "; ".join(reasons))
        if args.polish:  # after the decision, so it never changes one
            second = "" if doc.is_text_pdf else "\n".join(second_read(pdf_path, settings.cache_dir.parent, args.split))
            footer = settings.cache_dir.parent / "ocr_latin_footer" / args.split / f"{doc_id}.json"
            if footer.exists():
                second += "\n" + footer.read_text()
            for change in polish(analysis.extraction, "\n".join(doc.pages_text), doc.qr_payloads,
                                 register, example_refs, doc_id, history, second):
                logger.info("%s: %s (polish)", doc_id, change)
        rows.append(
            {
                "id": doc_id,
                "extraction": analysis.extraction.model_dump_json(),
                "disposition": disposition.value,
            }
        )

    out_path = args.output or (settings.repo_root / f"{args.split}_submission.csv")
    pd.DataFrame(rows).to_csv(out_path, index=False)
    logger.info("Saved %d predictions to %s", len(rows), out_path)

    if args.split == "train":
        gt_df = pd.read_csv(settings.data_dir / "train.csv", dtype=str, keep_default_na=False)
        pred_df = pd.read_csv(out_path, dtype=str, keep_default_na=False)
        truths = SubmissionReader.read_ground_truths(gt_df)
        preds = SubmissionReader.read_predictions(pred_df)
        score = Scorer.run(truths, preds, only_submitted=(args.limit > 0))
        logger.info(
            "SCORE (%d invoices) -> extraction=%.4f | classification=%.4f | leaderboard=%.4f",
            score.invoice_count,
            score.extraction_score,
            score.classification_score,
            score.leaderboard_score,
        )


if __name__ == "__main__":
    main()
