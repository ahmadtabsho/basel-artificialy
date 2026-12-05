"""Page images, word boxes and field locations for the live console.

Coordinates sent to the browser are fractions of the page image (0..1), so the overlay scales with
the sheet. OCR pages use the word boxes stored by stage 1 (pixel space of the 2.5x render, after the
page's orientation fix); born-digital pages use the PDF text layer.
"""
from __future__ import annotations

import re
import threading
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import zxingcpp
from rapidfuzz import fuzz

from elsinore import ingest
from elsinore.normalize import clean_uid

SCALE = ingest.RENDER_SCALE
_LOCK = threading.Lock()
_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()


# ------------------------------------------------------------------ rendering
def render(pdf: Path, pno: int, rotation: int = 0) -> dict:
    """JPEG of one page exactly as OCR saw it (same scale and rotation), plus QR-code outlines."""
    key = (str(pdf), pno, rotation)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    with pymupdf.open(pdf) as doc:
        page = doc[pno]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(SCALE, SCALE), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
    if rotation:
        img = np.ascontiguousarray(np.rot90(img, rotation // 90))
    h, w = img.shape[:2]
    qr = []
    try:
        for b in zxingcpp.read_barcodes(img):
            if not b.text:
                continue
            p = b.position
            pts = [p.top_left, p.top_right, p.bottom_right, p.bottom_left]
            xs, ys = [q.x for q in pts], [q.y for q in pts]
            qr.append([min(xs) / w, min(ys) / h, max(xs) / w, max(ys) / h])
    except Exception:
        pass
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 84])
    out = dict(jpeg=buf.tobytes(), w=w, h=h, qr=qr)
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > 48:
            _CACHE.popitem(last=False)
    return out


# ------------------------------------------------------------------ words
def native_lines(pdf: Path, pno: int) -> list[list[dict]]:
    """Text-layer words grouped by PDF line, in page fractions (respecting /Rotate)."""
    with pymupdf.open(pdf) as doc:
        page = doc[pno]
        W, H = page.rect.width, page.rect.height
        mat = page.rotation_matrix
        groups: dict[tuple, list[dict]] = {}
        for x0, y0, x1, y1, t, b, l, _ in page.get_text("words", sort=True):
            r = pymupdf.Rect(x0, y0, x1, y1) * mat
            groups.setdefault((b, l), []).append(
                dict(x0=r.x0 / W, y0=r.y0 / H, x1=r.x1 / W, y1=r.y1 / H, t=t, s=1.0))
    lines = list(groups.values())
    for ln in lines:
        ln.sort(key=lambda d: d["x0"])
    lines.sort(key=lambda ln: (round(min(d["y0"] for d in ln), 3), ln[0]["x0"]))
    return lines


def ocr_lines(page_rec: dict, w: int, h: int) -> list[list[dict]]:
    out = []
    for ln in page_rec.get("lines", []):
        ws = [dict(x0=d["x0"] / w, y0=d["y0"] / h, x1=d["x1"] / w, y1=d["y1"] / h, t=d["text"],
                   s=round(float(d.get("score", 1.0)), 3)) for d in ln.get("words", [])]
        if ws:
            out.append(ws)
    return out


def page_lines(pdf: Path, page_rec: dict, meta: dict) -> list[list[dict]]:
    if page_rec["source"] == "native":
        return native_lines(pdf, page_rec["page"])
    return ocr_lines(page_rec, meta["w"], meta["h"])


def compact_words(lines: list[list[dict]]) -> list[list]:
    """[x0, y0, x1, y1, text, score] rounded, for the wire."""
    return [[round(d["x0"], 4), round(d["y0"], 4), round(d["x1"], 4), round(d["y1"], 4), d["t"], d["s"]]
            for ln in lines for d in ln]


# ------------------------------------------------------------------ locating values
def _norm_map(s: str) -> tuple[str, list[int]]:
    out, idx = [], []
    for i, ch in enumerate(s.lower()):
        if ch.isalnum():
            out.append(ch)
            idx.append(i)
    return "".join(out), idx


def _line_index(lines: list[list[dict]]):
    """Per line: raw string, per-word char spans, normalised string + map to raw."""
    out = []
    for ln in lines:
        raw, spans = "", []
        for d in ln:
            if raw:
                raw += " "
            spans.append((len(raw), len(raw) + len(d["t"])))
            raw += d["t"]
        n, m = _norm_map(raw)
        out.append(dict(words=ln, raw=raw, spans=spans, norm=n, map=m))
    return out


def _box(L: dict, a: int, b: int) -> list[float] | None:
    """Box of raw chars [a, b) on line L, clipping partially covered words by character share."""
    xs0, ys0, xs1, ys1 = [], [], [], []
    for d, (s, e) in zip(L["words"], L["spans"]):
        lo, hi = max(a, s), min(b, e)
        if lo >= hi:
            continue
        n = max(1, e - s)
        wx = d["x1"] - d["x0"]
        xs0.append(d["x0"] + wx * (lo - s) / n)
        xs1.append(d["x0"] + wx * (hi - s) / n)
        ys0.append(d["y0"])
        ys1.append(d["y1"])
    if not xs0:
        return None
    return [min(xs0), min(ys0), max(xs1), max(ys1)]


def _date_forms(iso: str | None) -> list[str]:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    if not m:
        return []
    y, mo, d = m.groups()
    return [f"{d}.{mo}.{y}", f"{int(d)}.{int(mo)}.{y}", f"{d}/{mo}/{y}", f"{d}-{mo}-{y}", f"{y}-{mo}-{d}",
            f"{d}.{mo}.{y[2:]}"]


def _amount_forms(v) -> list[str]:
    try:
        return [f"{float(v):.2f}"]
    except (TypeError, ValueError):
        return []


def _iban_forms(v: str | None) -> list[str]:
    if not v:
        return []
    s = v.replace(" ", "")
    return [s, " ".join(s[i:i + 4] for i in range(0, len(s), 4))]


def targets(ext: dict, spans: dict, aux: dict) -> list[dict]:
    """What to look for on the page for each boxed field: candidate strings + whether digits need
    clean boundaries (so 9935.12 is not found inside an IBAN)."""
    iss, adr, pay = ext.get("issuer") or {}, (ext.get("issuer") or {}).get("address") or {}, ext.get("payment") or {}
    sp = spans or {}
    st = " ".join(x for x in (adr.get("street"), adr.get("house_number")) if x)
    zc = " ".join(x for x in (adr.get("zip"), adr.get("city")) if x)
    T = [
        ("number", [ext.get("number"), sp.get("invoice_number")], True),
        ("issued_on", [sp.get("issue_date")] + _date_forms(ext.get("issued_on")), True),
        ("due_on", [sp.get("due_date")] + _date_forms(ext.get("due_on")), True),
        ("issuer.name", [iss.get("name"), sp.get("issuer_name")], False),
        # the span only if it is the same UID: Apertus sometimes returns a website, IBAN or label there
        ("issuer.uid", [iss.get("uid")] + ([sp.get("issuer_uid")] if iss.get("uid") and isinstance(sp.get("issuer_uid"), str)
                                           and clean_uid(sp.get("issuer_uid")) == iss.get("uid") else []), True),
        ("issuer.address.street", [st, adr.get("street")], False),
        ("issuer.address.city", [zc, adr.get("city")], False),
        ("subtotal", [sp.get("subtotal")] + _amount_forms(ext.get("subtotal")), True),
        ("vat", [sp.get("vat_amount")] + _amount_forms(aux.get("vat_sum")), True),
        ("total", [sp.get("total")] + _amount_forms(ext.get("total")), True),
        ("payment.iban", [sp.get("iban")] + _iban_forms(pay.get("iban")), True),
        ("payment.reference", [sp.get("payment_reference")] + _iban_forms(pay.get("reference")), True),
        ("recipient", [aux.get("recipient_name") or sp.get("recipient_name")], False),
    ]
    out = []
    for key, cands, strict in T:
        seen, cs = set(), []
        for c in cands:
            if not c or not isinstance(c, str):
                continue
            n, _ = _norm_map(c)
            if len(n) >= 2 and n not in seen:
                seen.add(n)
                cs.append(n)
        if cs:
            out.append(dict(key=key, cands=cs, strict=strict))
    return out


def locate(pages: list[list[list[dict]]], tg: list[dict], max_hits: int = 2) -> list[dict]:
    """Find each target on the pages. Exact normalised match first (word-boundary checked for numbers),
    fuzzy partial match for longer text (OCR noise). Returns [{key, page, box, exact}]."""
    idx = [_line_index(lines) for lines in pages]
    found = []
    for t in tg:
        hits = []
        for p, L_all in enumerate(idx):
            for L in L_all:
                for c in t["cands"]:
                    start = 0
                    while True:
                        i = L["norm"].find(c, start)
                        if i < 0:
                            break
                        start = i + 1
                        a, b = L["map"][i], L["map"][i + len(c) - 1] + 1
                        if t["strict"]:
                            pre = L["raw"][a - 1] if a > 0 else " "
                            post = L["raw"][b] if b < len(L["raw"]) else " "
                            if pre.isalnum() or post.isalnum():
                                continue
                        bx = _box(L, a, b)
                        if bx:
                            hits.append((0, p, bx[1], dict(key=t["key"], page=p, box=bx, exact=True)))
        if not hits:
            for p, L_all in enumerate(idx):
                for L in L_all:
                    for c in t["cands"]:
                        if len(c) < 7 or len(L["norm"]) < len(c) * 0.7:
                            continue
                        al = fuzz.partial_ratio_alignment(c, L["norm"], score_cutoff=86)
                        if not al or al.dest_end <= al.dest_start:
                            continue
                        a, b = L["map"][al.dest_start], L["map"][al.dest_end - 1] + 1
                        bx = _box(L, a, b)
                        if bx:
                            hits.append((100 - al.score, p, bx[1], dict(key=t["key"], page=p, box=bx, exact=False)))
        hits.sort(key=lambda h: (h[0], h[1], h[2]))
        picked = []
        for *_, h in hits:
            if all(h["page"] != q["page"] or abs(h["box"][1] - q["box"][1]) > 0.008
                   or abs(h["box"][0] - q["box"][0]) > 0.04 for q in picked):
                h["box"] = [round(v, 4) for v in h["box"]]
                picked.append(h)
            if len(picked) == max_hits:
                break
        found += picked
    return found
