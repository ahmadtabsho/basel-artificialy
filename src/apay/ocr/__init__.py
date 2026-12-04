"""Stage 3: turn a document into text. Backends are swappable so we can compare them.

Every backend maps a Document to one string (pages joined by a form feed), so the
extraction stage does not care where the text came from.
"""

from __future__ import annotations

from collections.abc import Callable

from ..documents import Document

Backend = Callable[[Document], str]
PAGE_BREAK = "\n\f\n"


def textlayer(doc: Document) -> str:
    """Free and exact, but only digital PDFs have one (~10% of the data)."""
    return PAGE_BREAK.join(p.text for p in doc.pages)


def tesseract(doc: Document) -> str:
    """Classic OCR baseline. Needs the tesseract binary + deu/fra/ita/eng language packs."""
    import pytesseract

    out = []
    for p in doc.pages:
        out.append(p.text if p.has_text_layer
                   else pytesseract.image_to_string(p.image, lang="deu+fra+ita+eng"))
    return PAGE_BREAK.join(out)


def rapidocr(doc: Document) -> str:
    """RapidOCR (PP-OCR, ONNX) on the page image, text layer when there is one.

    ~5 s per page on a laptop CPU, versus minutes for Docling there: the backend for local runs.
    No layout model, so tables come out as one cell per line.
    """
    from .footer import _engine

    out = []
    for p in doc.pages:
        out.append(p.text if p.has_text_layer else "\n".join(_engine()(p.image).txts or []))
    return PAGE_BREAK.join(out)


def docling(doc: Document) -> str:
    """Docling: layout analysis + OCR, exported as Markdown (tables preserved)."""
    from .docling_backend import convert

    return convert(doc)


BACKENDS: dict[str, Backend] = {
    "textlayer": textlayer,
    "tesseract": tesseract,
    "rapidocr": rapidocr,
    "docling": docling,
}


def get(name: str) -> Backend:
    try:
        return BACKENDS[name]
    except KeyError:
        raise ValueError(f"Unknown OCR backend {name!r}; choose from {sorted(BACKENDS)}") from None
