"""Stage 1 - Ingestion & parsing.

Routing per page:
  * born-digital page (real text layer)  -> PyMuPDF text, no OCR (no 0/O, 1/l errors)
  * scan / phone photo                   -> PaddleOCR PP-OCRv6 det+rec (ONNX via RapidOCR)
                                            with automatic orientation search
  * every page                           -> Swiss QR-bill decoding (zxing-cpp, OpenCV fallback)

Output: cache/ocr/<doc_id>.json, consumed by stage 2.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from . import config

RENDER_SCALE = 2.5          # ~180 dpi: best speed/accuracy trade-off for PP-OCR mobile models
MIN_NATIVE_CHARS = 40

_OCR = None


def _ocr_engine():
    global _OCR
    if _OCR is None:
        import logging
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        threads = int(os.environ.get("OCR_THREADS", "2"))
        try:
            _OCR = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads,
                                    "Global.log_level": "error"})
        except Exception:
            _OCR = RapidOCR()
    return _OCR


# ---------------------------------------------------------------- QR decoding
def decode_qr(img: np.ndarray) -> list[str]:
    import zxingcpp
    out = [b.text for b in zxingcpp.read_barcodes(img) if b.text]
    if out:
        return out
    try:  # OpenCV fallback (different binariser; helps on glare)
        import cv2
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
        for g in (gray, cv2.equalizeHist(gray)):
            s, _, _ = cv2.QRCodeDetector().detectAndDecode(g)
            if s:
                return [s]
            b = zxingcpp.read_barcodes(cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                                             cv2.THRESH_BINARY, 51, 10))
            if b:
                return [x.text for x in b]
    except Exception:
        pass
    return []


# ---------------------------------------------------------------- OCR helpers
def _group_lines(boxes, txts, scores) -> list[dict]:
    """Reading-order reconstruction: cluster OCR boxes into visual lines."""
    items = []
    for b, t, s in zip(boxes, txts, scores):
        b = np.asarray(b)
        items.append(dict(x0=float(b[:, 0].min()), x1=float(b[:, 0].max()),
                          y0=float(b[:, 1].min()), y1=float(b[:, 1].max()), text=t, score=float(s)))
    items.sort(key=lambda d: ((d["y0"] + d["y1"]) / 2, d["x0"]))
    lines: list[list[dict]] = []
    for it in items:
        yc, h = (it["y0"] + it["y1"]) / 2, max(1.0, it["y1"] - it["y0"])
        if lines:
            last = lines[-1]
            ly = np.mean([(d["y0"] + d["y1"]) / 2 for d in last])
            if abs(yc - ly) < 0.55 * h:
                last.append(it)
                continue
        lines.append([it])
    out = []
    for ln in lines:
        ln.sort(key=lambda d: d["x0"])
        out.append(dict(text="  ".join(d["text"] for d in ln), y=float(np.mean([d["y0"] for d in ln])),
                        x0=ln[0]["x0"], score=float(np.mean([d["score"] for d in ln])), words=ln))
    return out


def _skew_angle(words: list[dict]) -> float:
    """Estimate page tilt (radians) from word centres via projection-profile sharpness.

    Phone photos are rotated by a few degrees; grouping lines on raw y then glues a label to the
    amount of the neighbouring row. Works on cached axis-aligned boxes, so no re-OCR is needed."""
    if len(words) < 8:
        return 0.0
    xc = np.array([(w["x0"] + w["x1"]) / 2 for w in words])
    yc = np.array([(w["y0"] + w["y1"]) / 2 for w in words])
    h = np.median([w["y1"] - w["y0"] for w in words]) or 10.0
    best, best_s = 0.0, -1.0
    for deg in np.arange(-6, 6.01, 0.2):
        t = np.deg2rad(deg)
        yr = yc * np.cos(t) - xc * np.sin(t)
        hist = np.bincount(((yr - yr.min()) / (h / 2)).astype(int))
        s = float((hist.astype(float) ** 2).sum())
        if s > best_s + 1e-9 or (abs(s - best_s) < 1e-9 and abs(deg) < abs(np.rad2deg(best))):
            best, best_s = t, s
    return best


def group_words(words: list[dict]) -> list[dict]:
    """Deskewed reading-order reconstruction from word boxes."""
    if not words:
        return []
    t = _skew_angle(words)
    items = []
    for w in words:
        xc, yc = (w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2
        items.append(dict(w, _y=yc * np.cos(t) - xc * np.sin(t), _x=xc * np.cos(t) + yc * np.sin(t),
                          _h=max(1.0, w["y1"] - w["y0"])))
    items.sort(key=lambda d: (d["_y"], d["_x"]))
    lines: list[list[dict]] = []
    for it in items:
        if lines:
            last = lines[-1]
            ly = np.mean([d["_y"] for d in last])
            if abs(it["_y"] - ly) < 0.5 * min(it["_h"], np.median([d["_h"] for d in last])):
                last.append(it)
                continue
        lines.append([it])
    out = []
    for ln in lines:
        ln.sort(key=lambda d: d["_x"])
        clean = [{k: v for k, v in d.items() if not k.startswith("_")} for d in ln]
        out.append(dict(text="  ".join(d["text"] for d in clean), y=float(np.mean([d["_y"] for d in ln])),
                        x0=clean[0]["x0"], score=float(np.mean([d["score"] for d in clean])), words=clean))
    return out


def relayout(rec: dict) -> dict:
    """Rebuild OCR page text with deskewed line grouping (idempotent)."""
    for p in rec["pages"]:
        if p["source"] != "ocr" or p.get("deskewed"):
            continue
        words = [w for l in p["lines"] for w in l.get("words", [])]
        p["lines"] = group_words(words)
        p["text"] = "\n".join(l["text"] for l in p["lines"])
        p["deskewed"] = True
    return rec


def _run_ocr(img: np.ndarray):
    # use_cls=False: pages are already orientation-corrected; the per-line 180-degree classifier flips short
    # numeric boxes ('00098' -> '86000', '00001' -> '10000')
    r = _ocr_engine()(img, use_cls=False)
    if r is None or r.boxes is None or len(r.txts) == 0:
        return [], 0.0
    lines = _group_lines(r.boxes, r.txts, r.scores)
    quality = float(np.sum(r.scores))  # total confident characters proxy
    return lines, quality


def ocr_page(img: np.ndarray) -> dict:
    lines, q = _run_ocr(img)
    rot = 0
    n = len(lines)
    mean = np.mean([l["score"] for l in lines]) if lines else 0
    if n < 5 or mean < 0.80:  # possibly rotated photo: search orientations
        for k in (2, 1, 3):
            l2, q2 = _run_ocr(np.ascontiguousarray(np.rot90(img, k)))
            if q2 > q * 1.15:
                lines, q, rot = l2, q2, 90 * k
    return dict(lines=lines, rotation=rot,
                mean_score=float(np.mean([l["score"] for l in lines])) if lines else 0.0)


# ---------------------------------------------------------------- per document
def ingest_pdf(pdf_path: str | Path, force_ocr: bool = False, on_page_start=None, on_page=None) -> dict:
    """on_page_start(pno, n_pages, digital) / on_page(pno, page_record) are optional progress hooks
    (used by the live UI); they do not change the result."""
    import pymupdf

    pdf_path = Path(pdf_path)
    doc_id = pdf_path.stem
    t0 = time.time()
    doc = pymupdf.open(pdf_path)
    pages, qrs = [], []
    for pno, page in enumerate(doc):
        native = page.get_text("text", sort=True) or ""
        digital = len(native.strip()) >= MIN_NATIVE_CHARS and not force_ocr
        if on_page_start:
            on_page_start(pno, len(doc), digital)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(RENDER_SCALE, RENDER_SCALE), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
        q = decode_qr(img)
        if not q:
            pix2 = page.get_pixmap(matrix=pymupdf.Matrix(4, 4), alpha=False)
            img2 = np.frombuffer(pix2.samples, dtype=np.uint8).reshape(pix2.height, pix2.width, pix2.n)[:, :, :3]
            q = decode_qr(np.ascontiguousarray(img2))
        qrs += q
        if digital:
            text_lines = [l for l in native.splitlines() if l.strip()]
            pages.append(dict(page=pno, source="native", text="\n".join(text_lines),
                              mean_score=1.0, rotation=0, lines=[dict(text=l) for l in text_lines]))
        else:
            o = ocr_page(img)
            pages.append(dict(page=pno, source="ocr", text="\n".join(l["text"] for l in o["lines"]),
                              mean_score=o["mean_score"], rotation=o["rotation"], lines=o["lines"]))
        if on_page:
            on_page(pno, pages[-1])
    rec = dict(id=doc_id, file=str(pdf_path), n_pages=len(pages),
               digital=all(p["source"] == "native" for p in pages),
               qr=list(dict.fromkeys(qrs)), pages=pages, seconds=round(time.time() - t0, 2))
    return rec


def add_zoom_ocr(rec: dict, scale: float = 5.0) -> dict:
    """Re-OCR the header (top 30 %) and footer (bottom 20 %) bands of every page at high zoom.
    UIDs, IBANs and addresses are often printed in tiny footer type that ~180 dpi OCR cannot resolve."""
    import pymupdf
    if all(p.get("text3") is not None for p in rec["pages"]):
        return rec
    doc = pymupdf.open(rec["file"])
    for p in rec["pages"]:
        if p.get("text3") is not None:
            continue
        page = doc[p["page"]]
        R = page.rect
        out = []
        for y0, y1 in ((0.0, 0.30), (0.80, 1.0)):
            clip = pymupdf.Rect(R.x0, R.y0 + R.height * y0, R.x1, R.y0 + R.height * y1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
            if p.get("rotation"):
                img = np.ascontiguousarray(np.rot90(img, p["rotation"] // 90))
            lines, _ = _run_ocr(img)
            out += [l["text"] for l in group_words([w for l in lines for w in l.get("words", [])])]
        p["text3"] = "\n".join(out)
    raw = json.loads(cache_path(rec["id"]).read_text(encoding="utf-8"))
    for rp, p in zip(raw["pages"], rec["pages"]):
        rp["text3"] = p.get("text3")
    cache_path(rec["id"]).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return rec


TESSERACT = os.environ.get("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def add_secondary_ocr(rec: dict) -> dict:
    """Second, independent OCR engine (Tesseract LSTM) for scanned pages; cached in the OCR record."""
    import subprocess
    import tempfile

    import pymupdf
    if all(p.get("text2") is not None or p["source"] != "ocr" for p in rec["pages"]):
        return rec
    doc = pymupdf.open(rec["file"])
    for p in rec["pages"]:
        if p["source"] != "ocr" or p.get("text2") is not None:
            continue
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "p.png")
            pix = doc[p["page"]].get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=False)
            if p.get("rotation"):
                from PIL import Image
                Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(
                    p["rotation"], expand=True).save(f)  # same direction as np.rot90
            else:
                pix.save(f)
            try:
                out = subprocess.run([TESSERACT, f, "-", "-l", "deu+fra+ita+eng", "--psm", "3"],
                                     capture_output=True, timeout=180).stdout.decode("utf-8", "replace")
            except Exception:  # tesseract unavailable -> degrade gracefully
                out = ""
        p["text2"] = "\n".join(l for l in out.splitlines() if l.strip())
    raw = json.loads(cache_path(rec["id"]).read_text(encoding="utf-8"))
    for rp, p in zip(raw["pages"], rec["pages"]):
        if p.get("text2") is not None:
            rp["text2"] = p["text2"]
    cache_path(rec["id"]).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return rec


def cache_path(doc_id: str) -> Path:
    return config.OCR_CACHE / f"{doc_id}.json"


def load(doc_id: str) -> dict:
    return relayout(json.loads(cache_path(doc_id).read_text(encoding="utf-8")))


def _work(path: str) -> tuple[str, float]:
    rec = ingest_pdf(path)
    cache_path(rec["id"]).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return rec["id"], rec["seconds"]


def ingest_all(paths: list[Path], workers: int = 6, overwrite: bool = False) -> None:
    todo = [str(p) for p in paths if overwrite or not cache_path(p.stem).exists()]
    print(f"[ingest] {len(todo)} documents to process ({len(paths) - len(todo)} cached), {workers} workers",
          flush=True)
    if not todo:
        return
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_work, p) for p in todo]
        for i, f in enumerate(as_completed(futs), 1):
            try:
                did, s = f.result()
            except Exception as e:  # keep going; report at the end
                print(f"[ingest] ERROR {e!r}", flush=True)
                continue
            if i % 20 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"[ingest] {i}/{len(todo)}  {el/60:.1f} min elapsed, eta {el/i*(len(todo)-i)/60:.1f} min",
                      flush=True)
