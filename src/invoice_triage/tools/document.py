"""Turn an invoice PDF into text with Docling, cached on disk.

A PDF with a text layer is read from it; a scan or a phone photo (no text layer) is OCR'd on
every page. The Markdown keeps the tables of line items and totals in rows.
"""

import logging
from functools import cache
from pathlib import Path

import pypdfium2 as pdfium

from ..config import CACHE_DIR

logger = logging.getLogger(__name__)

MIN_TEXT_LAYER_CHARACTERS = 50
OCR_LANGUAGE = "latin"  # one recogniser for de, fr, it and en


def has_text_layer(pdf_path: Path) -> bool:
    document = pdfium.PdfDocument(pdf_path)
    try:
        characters = sum(len(page.get_textpage().get_text_range().strip()) for page in document)
    finally:
        document.close()
    return characters >= MIN_TEXT_LAYER_CHARACTERS


@cache
def _converter(force_ocr: bool):
    # Docling is heavy to import and to load: only when a document is not cached yet.
    from docling.datamodel.accelerator_options import (
        AcceleratorDevice,
        AcceleratorOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        RapidOcrOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions()
    # The GPU when there is one (layout, tables and OCR), the CPU otherwise.
    options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.AUTO)
    options.do_ocr = force_ocr
    options.do_table_structure = True
    options.images_scale = 2.0
    options.ocr_options = RapidOcrOptions(
        lang=[OCR_LANGUAGE], backend="torch", force_full_page_ocr=force_ocr
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def convert_document(pdf_path: Path, cache_dir: Path = CACHE_DIR / "docling"):
    """The Docling document of an invoice (layout + OCR), from the cache when converted before.

    The whole document is cached, not one export of it, so that changing how it is turned into
    text never means running the OCR again.
    """
    from docling_core.types.doc import DoclingDocument

    cache_path = cache_dir / f"{pdf_path.stem}.json"
    if cache_path.exists():
        return DoclingDocument.load_from_json(cache_path)

    force_ocr = not has_text_layer(pdf_path)
    document = _converter(force_ocr).convert(pdf_path).document
    cache_dir.mkdir(parents=True, exist_ok=True)
    document.save_as_json(cache_path)
    return document


def read_document(pdf_path: Path) -> str:
    """The text of an invoice as Markdown, page headers and footers included.

    Docling exports only the body by default, but vendors print their UID, bank details and
    company register in the footer, so the footer ("furniture") is kept. Text Docling places
    inside a picture (a letterhead next to a logo, often with the UID) is kept too.
    """
    from docling_core.types.doc.common.content_layer import ContentLayer

    return convert_document(pdf_path).export_to_markdown(
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE},
        traverse_pictures=True,
    )
