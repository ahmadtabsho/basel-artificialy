"""Docling backend, kept apart because importing docling loads torch (slow, heavy)."""

from __future__ import annotations

from functools import lru_cache

from ..documents import Document


@lru_cache(maxsize=1)
def _converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=True, do_table_structure=True)
    options.ocr_options.lang = ["de", "fr", "it", "en"]
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def convert(doc: Document) -> str:
    from docling_core.types.doc import ContentLayer

    # Keep page headers/footers ("furniture"): the vendor's UID and bank details live there.
    result = _converter().convert(str(doc.path)).document
    return result.export_to_markdown(
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE})
