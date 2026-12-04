"""Docling backend, kept apart because importing docling loads torch (slow, heavy)."""

from __future__ import annotations

import logging
from functools import lru_cache

from ..documents import Document

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _converter():
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    # RapidOCR (PP-OCR) is the slow part. On a GPU we run it through PyTorch/CUDA: the text is
    # identical to the CPU/onnxruntime path (checked on train) and ~10x faster per invoice.
    gpu = _has_cuda()
    options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=True,
        ocr_options=RapidOcrOptions(backend="torch" if gpu else "onnxruntime", lang=["de"]),
        accelerator_options=AcceleratorOptions(device="cuda" if gpu else "cpu"),
    )
    log.info("docling OCR on %s", "GPU (torch)" if gpu else "CPU (onnxruntime)")
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def _has_cuda() -> bool:
    try:
        import torch

        return torch.cuda.is_available()
    except ImportError:
        return False


def convert(doc: Document) -> str:
    from docling_core.types.doc import ContentLayer

    # Keep page headers/footers ("furniture"): the vendor's UID and bank details live there.
    result = _converter().convert(str(doc.path)).document
    return result.export_to_markdown(
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE})
