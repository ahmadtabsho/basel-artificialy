"""Second OCR read of every page: grey, auto-contrast, sharpened, 180 dpi.

The first read misses whole lines printed in light colours on photographed pages (test ca62:
"Ausstellungsdatum 1. Dezember 2025" in light green; 54c6: "Data 20 luglio 2025 · Scadenza
19 agosto 2025" in light grey). This preparation recovers them. Cached per invoice.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter, ImageOps

from src.document_reader import _format_ocr_lines, _get_ocr

DPI = 180


def second_read(pdf: Path, cache_dir: Path, split: str) -> list[str]:
    """Page texts of the second read (empty list for a digital PDF)."""
    out = cache_dir / "ocr_latin_b" / split / f"{pdf.stem}.json"
    if out.exists():
        return json.loads(out.read_text())["pages_text"]
    pages: list[str] = []
    with pymupdf.open(pdf) as doc:
        if sum(len(p.get_text("text").strip()) for p in doc) <= 30:
            for page in doc:
                pix = page.get_pixmap(dpi=DPI, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                img = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=2).filter(
                    ImageFilter.UnsharpMask(2, 180, 2)).convert("RGB")
                result, _ = _get_ocr()(np.asarray(img))
                pages.append(_format_ocr_lines(result))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"pages_text": pages}, ensure_ascii=False))
    return pages


if __name__ == "__main__":
    import sys
    from tqdm import tqdm
    split = sys.argv[1]
    root = Path(__file__).resolve().parents[1]
    for pdf in tqdm(sorted((root / "data" / split).glob("*.pdf")), desc=f"second read {split}"):
        second_read(pdf, root / "cache", split)
