"""High-resolution OCR of page headers/footers, run only when the main OCR found no vendor UID.

The UID is often printed in tiny type in the footer; full-page OCR at normal resolution misses
it (2 of 44 dev invoices). Re-reading the top and bottom quarter of each page at 300 dpi with
RapidOCR (PP-OCR, ONNX, CPU) recovers it in ~6 s per invoice.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from ..documents import Document, load

STRIPS = ((0.75, 1.0), (0.0, 0.25))  # bottom first: footers hold the UID more often
DPI = 300


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import RapidOCR

    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return RapidOCR()


def header_footer_text(doc: Document) -> str:
    hi = load(doc.path, DPI)
    lines = []
    for page in hi.pages:
        w, h = page.image.size
        for top, bottom in STRIPS:
            result = _engine()(page.image.crop((0, int(h * top), w, int(h * bottom))))
            lines.append(" ".join(result.txts or []))
    return "\n".join(lines)
