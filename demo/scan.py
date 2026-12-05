"""Live scan of an invoice for the demo: real timings and where each word sits on the page.

The same render (180 dpi), OCR engine (RapidOCR, Latin model, GPU) and QR decoder as
src/document_reader.py, but it keeps the word boxes, so the desk can mark fields on the page.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import numpy as np
import pymupdf
import zxingcpp

from src.document_reader import _get_ocr, _gpu_available, _render_page_rgb

DPI = 180


def warm_up() -> str:
    """Run the OCR once so the first invoice is not charged for loading the model onto the GPU."""
    ocr = _get_ocr()
    img = np.full((400, 900, 3), 255, dtype=np.uint8)
    img[180:220, 100:800] = 0
    ocr(img)
    return "GPU" if _gpu_available() else "CPU"


def scan(pdf: Path) -> dict:
    """Scan every page; return timings in ms and each page's word boxes as fractions of the page."""
    t_all = time.perf_counter()
    out = {"pages": [], "boxes": [], "device": "GPU" if _gpu_available() else "CPU"}
    with pymupdf.open(pdf) as doc:
        text_pdf = sum(len(p.get_text("text").strip()) for p in doc) > 30
        out["scanned"] = not text_pdf
        for idx, page in enumerate(doc):
            t = time.perf_counter()
            img = _render_page_rgb(page, dpi=DPI)
            render_ms = (time.perf_counter() - t) * 1000
            t = time.perf_counter()
            codes = [b for b in zxingcpp.read_barcodes(img) if b.text]
            qr_ms = (time.perf_counter() - t) * 1000
            h, w = img.shape[:2]
            t = time.perf_counter()
            boxes = []
            if text_pdf:
                sx, sy = page.rect.width, page.rect.height
                for x0, y0, x1, y1, txt, *_ in page.get_text("words"):
                    boxes.append((x0 / sx, y0 / sy, x1 / sx, y1 / sy, txt))
            else:
                result, _ = _get_ocr()(img)
                for box, txt, _conf in result or []:
                    xs, ys = [p[0] for p in box], [p[1] for p in box]
                    boxes.append((min(xs) / w, min(ys) / h, max(xs) / w, max(ys) / h, txt))
            ocr_ms = (time.perf_counter() - t) * 1000
            out["pages"].append({"render_ms": round(render_ms), "qr_ms": round(qr_ms),
                                 "ocr_ms": round(ocr_ms), "words": len(boxes), "qr": len(codes)})
            out["boxes"].append([{"x": round(a, 4), "y": round(b, 4), "w": round(c - a, 4),
                                 "h": round(d - b, 4), "t": t_} for a, b, c, d, t_ in boxes])
    out["total_ms"] = round((time.perf_counter() - t_all) * 1000)
    return out


# ---- where each extracted field is printed -------------------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-zà-ÿ]", "", s.lower())


def _variants(name: str, value: str) -> list[str]:
    v = value.strip()
    if name in ("Issued", "Due"):
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v)
        if not m:
            return []
        y, mo, d = m.groups()
        forms = {f"{d}.{mo}.{y}", f"{d}/{mo}/{y}", f"{y}-{mo}-{d}", f"{d}-{mo}-{y}",
                 f"{int(d)}.{int(mo)}.{y}", f"{d}.{mo}.{y[2:]}", f"{int(d)}/{int(mo)}/{y}"}
        return [_norm(f) for f in forms]
    if name in ("Subtotal", "Total"):
        try:
            return [_norm(f"{float(v):.2f}")]
        except ValueError:
            return []
    n = _norm(v)
    return [n] if len(n) >= 4 else []


def _rows(boxes: list[dict]) -> list[dict]:
    """Join the words of one printed line, so an IBAN printed in groups is found as one value."""
    rows: list[list[dict]] = []
    for b in sorted(boxes, key=lambda b: (b["y"] + b["h"] / 2, b["x"])):
        cy = b["y"] + b["h"] / 2
        if rows and abs((rows[-1][0]["y"] + rows[-1][0]["h"] / 2) - cy) < max(b["h"], 0.004) * 0.6:
            rows[-1].append(b)
        else:
            rows.append([b])
    out = []
    for r in rows:
        r.sort(key=lambda b: b["x"])
        for i in range(len(r)):           # every run of neighbouring words on the line
            for j in range(i + 1, min(len(r), i + 8) + 1):
                run = r[i:j]
                x0 = min(b["x"] for b in run); y0 = min(b["y"] for b in run)
                x1 = max(b["x"] + b["w"] for b in run); y1 = max(b["y"] + b["h"] for b in run)
                out.append({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                            "t": " ".join(b["t"] for b in run), "n": j - i})
    return out


def locate(fields: list[dict], pages: list[list[dict]]) -> dict[str, list[dict]]:
    """For each field, the smallest printed spans that contain its value (at most two), on any page."""
    spans = []
    for p, boxes in enumerate(pages):
        for s in _rows(boxes):
            s["k"], s["p"] = _norm(s["t"]), p
            spans.append(s)
    found: dict[str, list[dict]] = {}
    for f in fields:
        if not f["value"] or f["name"] in ("Address", "Currency"):
            continue
        keys = _variants(f["name"], f["value"])
        hits = [s for s in spans if any(k and k in s["k"] for k in keys)]
        hits.sort(key=lambda s: (s["n"], s["p"], s["w"]))
        picked: list[dict] = []
        for s in hits:
            if all(s["p"] != q["p"] or abs(s["y"] - q["y"]) > 0.01 or abs(s["x"] - q["x"]) > 0.05 for q in picked):
                picked.append({**{k: round(s[k], 4) for k in ("x", "y", "w", "h")}, "p": s["p"]})
            if len(picked) == 2:
                break
        if picked:
            found[f["name"]] = picked
    return found


# Which printed fields each failed rule points at.
RULE_FIELDS = {
    "iban_invalid": ["IBAN"], "uid_invalid": ["UID"],
    "vendor_unknown": ["Vendor"], "blacklisted": ["Vendor"],
    "iban_not_registered": ["IBAN"], "iban_country_differs": ["IBAN"],
    "uid_differs_from_iban_owner": ["IBAN", "UID"],
    "vat_sum_mismatch": ["Subtotal", "Total"], "vat_not_added": ["Subtotal", "Total"],
    "vat_ratio_implausible": ["Subtotal", "Total"], "qr_amount_mismatch": ["Total"],
    "qr_iban_without_qrr": ["IBAN", "Reference"], "qrr_without_qr_iban": ["IBAN", "Reference"],
    "duplicate_paid_number": ["Invoice number"], "duplicate_in_batch": ["Invoice number"],
    "same_amount_paid": ["Total"], "due_before_issued": ["Issued", "Due"],
    "non_positive_total": ["Total"],
}
