"""IBAN and UID read again from a sharper full-page OCR, accepted only with valid check digits.

A misread IBAN or UID fails its check digits and the invoice is refused, although nothing is
wrong with it. A planted error is a printed IBAN/UID that fails its check digits: a sharper
read of it fails them too. So a value read again is taken only if it passes its check digits,
is the only such candidate within two characters of the first read (or the only one on the
page when nothing was read), and an IBAN is never an RF creditor reference, which passes the
same mod-97 check. Ported from the merged team pipeline (M8), where it took 4 refused good
invoices out of 8 on train and let none of the 10 invalid IBANs / 11 invalid UIDs through.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter, ImageOps

from src import checks
from src.document_reader import _get_ocr

HIRES_DPI = 350
MAX_EDIT = 2


def hires_text(pdf_path: Path, cache_dir: Path) -> str:
    """Every page at 350 dpi, grey, auto-contrast, sharpened, OCR'd (GPU when available)."""
    path = cache_dir / "hires_full" / f"{pdf_path.stem}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["text"]
    parts = []
    with pymupdf.open(pdf_path) as document:
        for page in document:
            pix = page.get_pixmap(dpi=HIRES_DPI, alpha=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            image = ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=1)
            image = image.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3))
            result, _ = _get_ocr()(np.array(image.convert("RGB")))
            parts.append("\n".join(line[1] for line in result or []))
    text = "\n\f\n".join(parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    return text


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _pick(read: str | None, candidates: list[str], key) -> str | None:
    if read:
        candidates = [c for c in candidates if _edit_distance(key(read), key(c)) <= MAX_EDIT]
    return candidates[0] if len(candidates) == 1 else None


def reread_ids(extraction, pdf_path: Path, cache_dir: Path) -> list[str]:
    """Fix a misread IBAN/UID in place; return what changed."""
    payment, issuer = extraction.payment, extraction.issuer
    need_iban = not checks.iban_is_valid(payment.iban)
    need_uid = not checks.uid_is_valid(issuer.uid)
    if not (need_iban or need_uid):
        return []
    text, changes = hires_text(pdf_path, cache_dir), []
    if need_iban:
        ibans = [c for c in checks.valid_ibans_in(text) if not c.startswith("RF")]
        if new := _pick(payment.iban, ibans, checks.compact):
            changes.append(f"iban {payment.iban!r} -> {new!r} (sharper read)")
            payment.iban = new
    if need_uid:
        uids = [u for u in checks.printed_vendor_uids_in(text) if checks.uid_is_valid(u)]
        if new := _pick(issuer.uid, uids, checks.normalize_uid):
            changes.append(f"uid {issuer.uid!r} -> {new!r} (sharper read)")
            issuer.uid = new
    return changes
