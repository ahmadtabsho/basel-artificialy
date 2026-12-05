from __future__ import annotations

import argparse
import json
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from tqdm import tqdm

from src.config import load_settings
from src.document_reader import (
    DocumentContent,
    EPCQRCode,
    SwissQRBill,
    parse_epc_qr,
    read_invoice_pdf,
)
from utils.logging_setup import setup_logger

logger = logging.getLogger(__name__)


def save_cached_doc(cache_path: Path, doc: DocumentContent) -> None:
    """Serialize DocumentContent to JSON."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "doc_id": doc.doc_id,
        "page_count": doc.page_count,
        "is_text_pdf": doc.is_text_pdf,
        "pages_text": doc.pages_text,
        "qr_payloads": doc.qr_payloads,
        "swiss_qr": asdict(doc.swiss_qr) if doc.swiss_qr is not None else None,
        "epc_qr": asdict(doc.epc_qr) if doc.epc_qr is not None else None,
    }
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_cached_doc(cache_path: Path) -> DocumentContent:
    """Load DocumentContent from JSON cache."""
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    qr_raw = data.get("swiss_qr")
    swiss_qr = SwissQRBill(**qr_raw) if qr_raw else None
    epc_raw = data.get("epc_qr")
    epc_qr = EPCQRCode(**epc_raw) if epc_raw else None
    qr_payloads = data.get("qr_payloads", [])
    if epc_qr is None:
        for payload in qr_payloads:
            epc_qr = parse_epc_qr(payload)
            if epc_qr is not None:
                break
    return DocumentContent(
        doc_id=data["doc_id"],
        page_count=data["page_count"],
        is_text_pdf=data["is_text_pdf"],
        pages_text=data["pages_text"],
        qr_payloads=qr_payloads,
        swiss_qr=swiss_qr,
        epc_qr=epc_qr,
    )


def get_or_read_doc(pdf_path: Path, cache_dir: Path, split: str, dpi: int = 180) -> DocumentContent:
    """Return cached DocumentContent if available, otherwise OCR/read PDF and cache it."""
    cache_path = cache_dir / split / f"{pdf_path.stem}.json"
    if cache_path.exists():
        return load_cached_doc(cache_path)
    doc = read_invoice_pdf(pdf_path, dpi=dpi)
    save_cached_doc(cache_path, doc)
    return doc


def _cache_worker(args: tuple[Path, Path, str, int]) -> str:
    pdf_path, cache_dir, split, dpi = args
    get_or_read_doc(pdf_path, cache_dir, split, dpi=dpi)
    return pdf_path.stem


def cache_pdfs_parallel(
    pdfs: list[Path], cache_dir: Path, split: str, dpi: int = 180, workers: int = 4
) -> None:
    """Pre-compute and cache OCR + QR for a list of PDFs using multiple processes."""
    missing = [p for p in pdfs if not (cache_dir / split / f"{p.stem}.json").exists()]
    if not missing:
        return
    if workers <= 1 or len(missing) == 1:
        for p in tqdm(missing, desc=f"OCR {split}"):
            get_or_read_doc(p, cache_dir, split, dpi=dpi)
        return

    tasks = [(p, cache_dir, split, dpi) for p in missing]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_cache_worker, t) for t in tasks]
        for fut in tqdm(as_completed(futures), total=len(futures), desc=f"OCR {split}"):
            fut.result()


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-compute and cache OCR + QR for PDFs.")
    parser.add_argument("--split", choices=["train", "test"], default="train")
    parser.add_argument("--limit", type=int, default=0, help="0 means all PDFs in split.")
    parser.add_argument("--dpi", type=int, default=180)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    setup_logger()
    settings = load_settings()
    pdf_dir = settings.data_dir / args.split
    pdfs = sorted(pdf_dir.glob("*.pdf"))
    if args.limit > 0:
        pdfs = pdfs[: args.limit]

    logger.info("Caching %d PDFs from %s (dpi=%d, workers=%d)...", len(pdfs), pdf_dir, args.dpi, args.workers)
    cache_pdfs_parallel(pdfs, settings.cache_dir, args.split, dpi=args.dpi, workers=args.workers)


if __name__ == "__main__":
    main()
