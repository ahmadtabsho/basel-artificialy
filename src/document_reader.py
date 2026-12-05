from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")

import numpy as np
import pymupdf
import zxingcpp
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

_OCR_ENGINE: RapidOCR | None = None
_ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "latin_ocr"
_EPC_AMOUNT_RE = re.compile(r"^([A-Z]{3})\s*([0-9]+(?:\.[0-9]+)?)$")


def _gpu_available() -> bool:
    """Whether ONNX Runtime can run on CUDA (onnxruntime-gpu); loads the CUDA libraries if so."""
    import onnxruntime

    if "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
        return False
    if hasattr(onnxruntime, "preload_dlls"):
        onnxruntime.preload_dlls()
    return True


def _get_ocr() -> RapidOCR:
    """Return a lazily-initialized singleton RapidOCR engine using the European Latin model."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        gpu = _gpu_available()
        rec_model = _ASSETS_DIR / "rec.onnx"
        rec_keys = _ASSETS_DIR / "dict.txt"
        if rec_model.exists() and rec_keys.exists():
            _OCR_ENGINE = RapidOCR(
                rec_model_path=str(rec_model),
                rec_keys_path=str(rec_keys),
                det_use_cuda=gpu,
                cls_use_cuda=gpu,
                rec_use_cuda=gpu,
            )
        else:
            _OCR_ENGINE = RapidOCR(det_use_cuda=gpu, cls_use_cuda=gpu, rec_use_cuda=gpu)
    return _OCR_ENGINE


@dataclass(frozen=True)
class SwissQRBill:
    """Parsed Swiss QR-bill payload (SPC standard)."""

    iban: str | None = None
    creditor_name: str | None = None
    creditor_street: str | None = None
    creditor_house_number: str | None = None
    creditor_zip: str | None = None
    creditor_city: str | None = None
    creditor_country: str | None = None
    amount: str | None = None
    currency: str | None = None
    reference_type: str | None = None
    reference: str | None = None
    additional_info: str | None = None


@dataclass(frozen=True)
class EPCQRCode:
    """Parsed European SEPA EPC QR code payload (BCD standard)."""

    bic: str | None = None
    creditor_name: str | None = None
    iban: str | None = None
    currency: str | None = None
    amount: str | None = None
    reference: str | None = None
    remittance_text: str | None = None


@dataclass
class DocumentContent:
    """Extracted text, OCR lines, and decoded QR payloads for a PDF invoice."""

    doc_id: str
    page_count: int
    is_text_pdf: bool
    pages_text: list[str] = field(default_factory=list)
    qr_payloads: list[str] = field(default_factory=list)
    swiss_qr: SwissQRBill | None = None
    epc_qr: EPCQRCode | None = None

    @property
    def full_text(self) -> str:
        """Return page-delimited text suitable for LLM prompting."""
        parts = [f"--- PAGE {i + 1} ---\n{txt}" for i, txt in enumerate(self.pages_text)]
        return "\n\n".join(parts)


def parse_swiss_qr_bill(payload: str) -> SwissQRBill | None:
    """Parse an SPC Swiss QR-bill payload if valid."""
    lines = payload.replace("\r\n", "\n").split("\n")
    if len(lines) < 31 or lines[0].strip() != "SPC":
        return None

    def _get(idx: int) -> str | None:
        val = lines[idx].strip() if idx < len(lines) else ""
        return val or None

    address_type = _get(4)
    street, house, zip_code, city = _get(6), _get(7), _get(8), _get(9)
    if address_type == "K":
        house = None
        combined = (_get(7) or "").split(maxsplit=1)
        zip_code = combined[0] if len(combined) >= 1 else None
        city = combined[1] if len(combined) >= 2 else None

    return SwissQRBill(
        iban=_get(3),
        creditor_name=_get(5),
        creditor_street=street,
        creditor_house_number=house,
        creditor_zip=zip_code,
        creditor_city=city,
        creditor_country=_get(10),
        amount=_get(18),
        currency=_get(19),
        reference_type=_get(27),
        reference=_get(28),
        additional_info=_get(29),
    )


def parse_epc_qr(payload: str) -> EPCQRCode | None:
    """Parse a European SEPA EPC QR payload (BCD standard) if valid."""
    lines = payload.replace("\r\n", "\n").split("\n")
    if len(lines) < 7 or lines[0].strip() != "BCD":
        return None

    def _get(idx: int) -> str | None:
        val = lines[idx].strip() if idx < len(lines) else ""
        return val or None

    currency: str | None = None
    amount: str | None = None
    raw_amt = _get(7)
    if raw_amt:
        m = _EPC_AMOUNT_RE.match(raw_amt)
        if m:
            currency, amount = m.group(1), m.group(2)

    return EPCQRCode(
        bic=_get(4),
        creditor_name=_get(5),
        iban=_get(6),
        currency=currency,
        amount=amount,
        reference=_get(9),
        remittance_text=_get(10),
    )


def _format_ocr_lines(ocr_result: list[Any] | None) -> str:
    """Group RapidOCR detections into reading-order lines."""
    if not ocr_result:
        return ""

    items: list[tuple[float, float, float, str]] = []
    for box, text, _conf in ocr_result:
        if not text or not str(text).strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        y_center = sum(ys) / 4.0
        height = max(ys) - min(ys)
        x_left = min(xs)
        items.append((y_center, x_left, max(height, 8.0), str(text).strip()))

    if not items:
        return ""

    items.sort(key=lambda t: (t[0], t[1]))
    lines: list[list[tuple[float, float, float, str]]] = []
    for item in items:
        if not lines:
            lines.append([item])
            continue
        prev_y = sum(x[0] for x in lines[-1]) / len(lines[-1])
        tol = max(item[2], lines[-1][0][2]) * 0.55
        if abs(item[0] - prev_y) <= tol:
            lines[-1].append(item)
        else:
            lines.append([item])

    rendered_lines = []
    for line in lines:
        line.sort(key=lambda t: t[1])
        rendered_lines.append("  ".join(t[3] for t in line))
    return "\n".join(rendered_lines)


def _render_page_rgb(page: pymupdf.Page, dpi: int = 180) -> np.ndarray:
    """Render a PyMuPDF page to an RGB numpy array."""
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return np.asarray(img)


def read_invoice_pdf(pdf_path: Path, dpi: int = 180) -> DocumentContent:
    """Read text (native or European Latin OCR) and decode Swiss/EPC QR codes from an invoice PDF."""
    doc_id = pdf_path.stem
    doc = pymupdf.open(pdf_path)
    try:
        native_pages = [page.get_text("text").strip() for page in doc]
        is_text_pdf = sum(len(t) for t in native_pages) > 30

        pages_text: list[str] = []
        qr_payloads: list[str] = []
        swiss_qr: SwissQRBill | None = None
        epc_qr: EPCQRCode | None = None

        ocr = None if is_text_pdf else _get_ocr()

        for idx, page in enumerate(doc):
            img_rgb = _render_page_rgb(page, dpi=dpi)
            for barcode in zxingcpp.read_barcodes(img_rgb):
                if barcode.text:
                    qr_payloads.append(barcode.text)
                    if swiss_qr is None:
                        swiss_qr = parse_swiss_qr_bill(barcode.text)
                    if epc_qr is None:
                        epc_qr = parse_epc_qr(barcode.text)

            if is_text_pdf:
                pages_text.append(native_pages[idx])
            else:
                assert ocr is not None
                result, _ = ocr(img_rgb)
                pages_text.append(_format_ocr_lines(result))

        return DocumentContent(
            doc_id=doc_id,
            page_count=len(doc),
            is_text_pdf=is_text_pdf,
            pages_text=pages_text,
            qr_payloads=qr_payloads,
            swiss_qr=swiss_qr,
            epc_qr=epc_qr,
        )
    finally:
        doc.close()


def read_header_footer_strips(pdf_path: Path, dpi: int = 300) -> str:
    """High-res 300-DPI OCR of top/bottom 25% strips, used ONLY when main OCR found no vendor UID."""
    doc = pymupdf.open(pdf_path)
    ocr = _get_ocr()
    lines: list[str] = []
    try:
        for page in doc:
            img_rgb = _render_page_rgb(page, dpi=dpi)
            h, w, _ = img_rgb.shape
            for top_r, bot_r in ((0.75, 1.0), (0.0, 0.25)):
                crop = img_rgb[int(h * top_r) : int(h * bot_r), 0:w]
                res, _ = ocr(crop)
                txt = _format_ocr_lines(res)
                if txt:
                    lines.append(txt)
        return "\n".join(lines)
    finally:
        doc.close()
