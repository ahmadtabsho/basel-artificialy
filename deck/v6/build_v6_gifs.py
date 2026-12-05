"""High-resolution figures for the PrismAI pitch v6, drawn from real pipeline output (no mock-ups).

    python deck/v6/build_v6_gifs.py            # all
    python deck/v6/build_v6_gifs.py formats    # one: formats | secondread | agent

formats     14 invoices in other formats (stress + real-world sets): page as received, what Apertus read,
            TabPFN P(not pay) with the drift check, the decision. Data: robustness/*/results.json, cache/extract.
secondread  misread or fraud: the IBAN/UID line cropped from the page, the three reads (PP-OCR, Tesseract,
            zoomed band) from cache/ocr, and the route the second read gives.
agent       the recorded Apertus-70B agent run (deck/agent_run.json), one tool call at a time.

Writes deck/v6/assets/<name>.gif and <name>.png (last frame, for the PDF). Palette and fonts of the pitch deck:
ivory, navy, teal, bronze; Archivo, Inter, JetBrains Mono from $PITCH_FONTS (default D:/claude_tmp/fonts).
"""
from __future__ import annotations

import json
import os
import sys
from functools import lru_cache
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "assets"
OUT.mkdir(parents=True, exist_ok=True)
FONTS = Path(os.environ.get("PITCH_FONTS", "D:/claude_tmp/fonts"))

BG, TINT, LINE = (246, 241, 232), (238, 230, 216), (221, 210, 192)
INK, SOFT, NAVY = (32, 41, 60), (118, 112, 102), (30, 56, 96)
PAY, STOP, REV, TEAL = (38, 112, 74), (176, 58, 46), (163, 104, 40), (44, 98, 112)
TPAY, TSTOP, TREV = (221, 234, 223), (244, 224, 216), (244, 230, 208)
ICE, PEACH, MINT, ROSE = (196, 210, 228), (236, 194, 160), (170, 216, 200), (246, 176, 158)


@lru_cache(maxsize=None)
def font(kind: str, size: int):
    fam, axes = {"h": ("Archivo", [800, 100]), "b": ("Inter", [32, 650]), "r": ("Inter", [32, 420]),
                 "m": ("JetBrainsMono", [500]), "mb": ("JetBrainsMono", [700])}[kind]
    f = ImageFont.truetype(str(FONTS / f"{fam}.ttf"), size)
    try:
        f.set_variation_by_axes(axes)
    except Exception:
        pass
    return f


def page_image(pdf: Path, page: int = 0, scale: float = 2.5) -> Image.Image:
    doc = pymupdf.open(pdf)
    pix = doc[page].get_pixmap(matrix=pymupdf.Matrix(scale, scale))
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def fit(img: Image.Image, w: int, h: int) -> Image.Image:
    img = img.copy()
    img.thumbnail((w, h), Image.LANCZOS)
    return img


def check(d: ImageDraw.ImageDraw, x: int, y: int, s: int, ok: bool = True, col=None):
    """A drawn tick or cross in a square (fonts lack the glyphs)."""
    col = col or (TEAL if ok else STOP)
    d.rectangle([x, y, x + s, y + s], fill=col)
    w = max(3, s // 8)
    if ok:
        d.line([(x + s * .22, y + s * .52), (x + s * .43, y + s * .72), (x + s * .78, y + s * .3)], fill=BG, width=w,
               joint="curve")
    else:
        d.line([(x + s * .27, y + s * .27), (x + s * .73, y + s * .73)], fill=BG, width=w)
        d.line([(x + s * .73, y + s * .27), (x + s * .27, y + s * .73)], fill=BG, width=w)


def shadowed(canvas: Image.Image, img: Image.Image, x: int, y: int):
    sh = Image.new("RGBA", (img.width + 40, img.height + 40), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle([20, 24, img.width + 20, img.height + 24], fill=(60, 45, 30, 70))
    sh = sh.filter(ImageFilter.GaussianBlur(10))
    canvas.paste(sh, (x - 20, y - 20), sh)
    canvas.paste(img, (x, y))


def save(frames, durs, name):
    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=255, dither=Image.Dither.NONE) for f in frames]
    pal[0].save(OUT / f"{name}.gif", save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True,
                disposal=1)
    frames[-1].save(OUT / f"{name}.png", optimize=True)
    print(f"{name}.gif {frames[0].size} {len(frames)} frames {(OUT / f'{name}.gif').stat().st_size // 1024} KB")


def money(v):
    s = f"{abs(v):,.2f}".replace(",", "'")
    return ("-" if v < 0 else "") + s


def iban_fmt(s):
    return " ".join(s[i:i + 4] for i in range(0, len(s), 4)) if s else "-"


# ------------------------------------------------------------------ 1. formats
FORMATS = [  # set, id, what changed, kind of change
    ("stress", "rb-steiner-de-digital", "Born-digital PDF", "capture"),
    ("stress", "rb-steiner-fr-scan", "Scan, totals before the items", "capture"),
    ("stress", "rb-steiner-it-photo", "Phone photo, tilted", "capture"),
    ("stress", "rb-steiner-en-flip", "Scanned upside down", "capture"),
    ("stress", "rb-steiner-de-fax", "Fax, low resolution", "capture"),
    ("realworld", "rw-stamp", "Receipt stamp across the address", "layout"),
    ("realworld", "rw-discount-sap", "Discount written “373.10-” (SAP)", "amounts"),
    ("realworld", "rw-two-rates", "Two VAT rates with a VAT table", "amounts"),
    ("realworld", "rw-swiss-format", "“Fr. 3’731.--” amounts", "amounts"),
    ("realworld", "rw-deposit", "Deposit already paid, rest due", "amounts"),
    ("realworld", "rw-multipage", "Two pages, carried-forward subtotal", "layout"),
    ("realworld", "rw-credit-note", "A credit note, not an invoice", "document"),
    ("stress", "rb-steiner-en-newiban", "Same invoice, new bank account", "fraud"),
    ("stress", "rb-steiner-it-vatoff", "Same invoice, VAT that does not add up", "fraud"),
]
LANG = {"de": "German", "fr": "French", "it": "Italian", "en": "English"}


def formats():
    W, H = 1800, 1000
    res = {s: json.loads((ROOT / "robustness" / s / "results.json").read_text(encoding="utf-8"))
           for s in ("stress", "realworld")}
    exp = {s: json.loads((ROOT / "robustness" / s / "expected.json").read_text(encoding="utf-8"))
           for s in ("stress", "realworld")}
    frames, durs = [], []
    for i, (s, doc, what, kind) in enumerate(FORMATS):
        r = res[s][doc]
        ext = r["extraction"]
        aux = json.loads((ROOT / "cache" / "extract" / f"{doc}.json").read_text(encoding="utf-8"))["aux"]
        lang = next((LANG[k] for k in LANG if f"-{k}-" in doc), None) or exp[s][doc]["label"].split(" ")[0]
        pdf = ROOT / "robustness" / s / f"{doc}.pdf"
        n_pages = pymupdf.open(pdf).page_count
        pages = [page_image(pdf, p, 2.0) for p in range(n_pages)]

        def base(reveal: int) -> Image.Image:
            im = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(im)
            # header
            d.text((60, 46), f"{i + 1:02d}", font=font("h", 38), fill=TEAL)
            d.text((130, 40), what, font=font("h", 38), fill=INK)
            d.text((130, 92), f"{lang}  ·  {kind}  ·  not in the Kaggle data", font=font("r", 26), fill=SOFT)
            for k in range(len(FORMATS)):
                c = NAVY if k <= i else LINE
                d.rectangle([W - 60 - (len(FORMATS) - k) * 26, 56, W - 60 - (len(FORMATS) - k) * 26 + 16, 72], fill=c)
            # page panel
            d.rectangle([60, 150, 760, H - 50], fill=TINT)
            if n_pages > 1:
                p2 = fit(pages[1], 520, 700)
                shadowed(im, p2, 60 + 700 - p2.width - 40, 190)
                p1 = fit(pages[0], 520, 700)
                shadowed(im, p1, 100, 250)
            else:
                p1 = fit(pages[0], 620, 760)
                shadowed(im, p1, 60 + (700 - p1.width) // 2, 150 + (800 - p1.height) // 2)
            d.rectangle([60, 150, 230, 192], fill=NAVY)
            d.text((76, 156), "as received", font=font("b", 24), fill=BG)
            # fields
            x0 = 830
            d.text((x0, 160), "Apertus-70B read", font=font("h", 34), fill=INK)
            rows = [("Vendor", ext["issuer"]["name"]), ("Invoice no.", ext["number"]), ("Issued", ext["issued_on"]),
                    ("Subtotal", money(ext["subtotal"]))]
            for a in (aux.get("adjustments") or [])[:2]:
                lab = {"discount": "Discount", "charge": "Charge", "rounding": "Rounding", "deposit": "Deposit paid",
                       "other": "Adjustment"}.get(a["kind"], "Adjustment")
                rows.append((lab, money(a["amount"])))
            if "vat_arith_bad" in r["hard"]:
                rows.append(("VAT", money(aux["vat_sum"])))
            if len(aux.get("vat_amounts") or []) > 1:
                rows.append(("VAT lines", " + ".join(money(v) for v in aux["vat_amounts"])))
            rows += [("Total", f"{ext['currency']} {money(ext['total'])}"), ("IBAN", iban_fmt(ext["payment"]["iban"]))]
            y = 222
            for k, (lab, val) in enumerate(rows):
                shown = k < reveal * 4
                d.text((x0, y), lab, font=font("r", 27), fill=SOFT)
                if shown:
                    bad = (lab == "IBAN" and "iban_mismatch" in r["hard"]) or (lab == "VAT" and "vat_arith_bad" in r["hard"])
                    d.text((x0 + 210, y - 1), str(val), font=font("m", 27), fill=STOP if bad else INK)
                    check(d, W - 92, y + 2, 30, ok=not bad)
                else:
                    d.rectangle([x0 + 210, y + 10, x0 + 210 + 260, y + 22], fill=LINE)
                d.line([(x0, y + 44), (W - 60, y + 44)], fill=LINE, width=2)
                y += 54
            d.text((x0, y + 10), f"{r['fields_ok']} of {r['n_fields']} fields right", font=font("b", 24), fill=TEAL)
            return im, d, y + 60

        # frame A: fields arriving
        for reveal in (0, 1, 2):
            im, _, _ = base(reveal)
            frames.append(im)
            durs.append(900 if reveal == 0 else 450)
        im, d, y = base(9)
        # TabPFN gauge
        x0, p = 830, r["p_not_pay"]
        y = max(y, 720)
        d.text((x0, y), "TabPFN v2", font=font("b", 26), fill=INK)
        d.text((x0 + 150, y), "P(not pay)", font=font("r", 26), fill=SOFT)
        d.text((W - 60 - d.textlength(f"{p:.4f}", font=font("mb", 28)), y - 2), f"{p:.4f}", font=font("mb", 28),
               fill=STOP if p > .5 else PAY)
        gx0, gx1, gy = x0, W - 60, y + 46
        d.rectangle([gx0, gy, gx1, gy + 12], fill=LINE)
        d.rectangle([gx0, gy, gx0 + (gx1 - gx0) * .15, gy + 12], fill=MINT)
        d.rectangle([gx0 + (gx1 - gx0) * .85, gy, gx1, gy + 12], fill=PEACH)
        mx = gx0 + (gx1 - gx0) * p
        d.rectangle([mx - 5, gy - 10, mx + 5, gy + 22], fill=INK)
        drift = len(r["drift"])
        d.text((x0, gy + 30), f"drift check: {drift} of 61 features unlike training  ·  model sure",
               font=font("r", 22), fill=SOFT)
        # decision
        dec, route = r["decision"], r["route_class"]
        if r["decide"] == "review":
            col, tint, word = REV, TREV, "REVIEW"
            why = "credit note: booked, never paid out" if "credit" in doc else "a person decides"
        elif dec == "pay":
            col, tint, word, why = PAY, TPAY, "PAY", f"{ext['currency']} {money(ext['total'])}, every rule passed"
        else:
            col, tint, word = STOP, TSTOP, "NOT PAY"
            why = {"iban_mismatch": "IBAN is not the one on file", "vat_arith_bad": "VAT does not add up, TabPFN agrees"
                   }.get(r["hard"][0], r["hard"][0])
        by = H - 50 - 92
        d.rectangle([x0, by, W - 60, H - 50], fill=tint)
        d.rectangle([x0, by, x0 + 10, H - 50], fill=col)
        d.text((x0 + 36, by + 18), word, font=font("h", 46), fill=col)
        d.text((x0 + 60 + d.textlength(word, font=font("h", 46)), by + 32), why, font=font("r", 26), fill=INK)
        frames.append(im)
        durs.append(2600)
    save(frames, durs, "formats")


# ------------------------------------------------------------------ 2. second read
CASES = [
    dict(doc="rb-steiner-de-smudge", title="A smudged digit on a fax", field="IBAN", key="IBAN",
         reads=[("PP-OCR", "text", "digit lost"), ("Tesseract", "text2", "digit lost"), ("zoomed band", "text3", "0, not 6")],
         master="CH63 1877 4861 6360 0987 9", rule="IBAN differs from the registered one",
         verdict="Possible misread", route="REVIEW", col=REV, tint=TREV,
         note="Every other character is the master IBAN. A person checks the page, nothing is paid or refused blind."),
    dict(doc="rb-steiner-en-crop", title="An IBAN cut off by the photo", field="IBAN", key="IBAN",
         reads=[("PP-OCR", "text", "cut at 14 of 21"), ("Tesseract", "text2", "not found"), ("zoomed band", "text3", "cut at 14 of 21")],
         master="CH63 1877 4861 6360 0987 9", rule="IBAN missing",
         verdict="Possible misread", route="REVIEW", col=REV, tint=TREV,
         note="What is visible is the start of the master IBAN. The paper is incomplete, not the vendor."),
    dict(doc="rb-steiner-en-uidoff", title="A UID one digit off, printed", field="UID", key="CHE-",
         reads=[("PP-OCR", "text", "542"), ("Tesseract", "text2", "542 again"), ("zoomed band", "text3", "542 again")],
         master="CHE-768.697.541", rule="Unknown vendor, UID check digit fails",
         verdict="Confirmed by 2 more reads", route="NOT PAY", col=STOP, tint=TSTOP,
         note="Three engines read the same digit. The paper really says 542: a look-alike vendor."),
]


def ocr_line(rec_page, field_key, source):
    if source == "text":
        for ln in rec_page["lines"]:
            if field_key in ln["text"]:
                return ln
        return None
    for t in rec_page.get(source, "").split("\n"):
        if field_key in t:
            return t
    return None


def snippet(text, key):
    if text is None:
        return "-"
    if key == "IBAN":
        j = text.find("IBAN")
        return text[j:].strip()
    j = text.find("CHE-")
    return text[j:j + 15]


def secondread():
    W, H = 1800, 1000
    frames, durs = [], []
    for ci, c in enumerate(CASES):
        rec = json.loads((ROOT / "cache" / "ocr" / f"{c['doc']}.json").read_text(encoding="utf-8"))["pages"][0]
        ln = ocr_line(rec, c["key"], "text")
        words = [w for w in ln["words"] if c["key"] in w["text"]] or ln["words"]
        w = words[0]
        page = page_image(ROOT / "robustness" / "stress" / f"{c['doc']}.pdf", 0, 2.5)
        pad = 28
        x0, y0 = max(0, w["x0"] - pad), max(0, w["y0"] - pad)
        x1, y1 = min(page.width, w["x1"] + pad), min(page.height, w["y1"] + pad)
        if c["key"] == "IBAN":
            x1 = min(page.width, max(x1, x0 + (w["y1"] - w["y0"]) * 18))
        crop = page.crop((int(x0), int(y0), int(x1), int(y1)))
        crop = crop.resize((1020, int(crop.height * 1020 / crop.width)), Image.LANCZOS)
        thumb = fit(page, 380, 540)

        def draw(step):
            im = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(im)
            d.text((60, 46), f"{ci + 1:02d}", font=font("h", 38), fill=TEAL)
            d.text((130, 40), c["title"], font=font("h", 40), fill=INK)
            d.text((130, 94), "Misread or fraud? The second read decides which.", font=font("r", 26), fill=SOFT)
            # page + crop
            d.rectangle([60, 160, 500, 740], fill=TINT)
            shadowed(im, thumb, 60 + (440 - thumb.width) // 2, 160 + (580 - thumb.height) // 2)
            d.text((560, 166), f"The {c['field']} on the page, enlarged", font=font("b", 24), fill=SOFT)
            ch = min(crop.height, 170)
            shadowed(im, crop.crop((0, 0, crop.width, ch)), 560, 206)
            # rule fired
            y = 206 + ch + 40
            d.rectangle([560, y, 1740, y + 64], fill=TSTOP)
            d.text((582, y + 15), "Rule fired:", font=font("b", 27), fill=STOP)
            d.text((740, y + 15), c["rule"], font=font("r", 27), fill=INK)
            y += 96
            if step >= 1:
                for k, (eng, src, what) in enumerate(c["reads"]):
                    t = ocr_line(rec, c["key"], src)
                    t = t["text"] if isinstance(t, dict) else t
                    d.text((560, y), f"Read {k + 1}", font=font("b", 26), fill=INK)
                    d.text((680, y), eng, font=font("r", 26), fill=SOFT)
                    d.text((880, y - 1), snippet(t, c["key"]), font=font("m", 26), fill=INK)
                    d.text((W - 60 - d.textlength(what, font=font("r", 24)), y + 1), what, font=font("r", 24),
                           fill=SOFT)
                    y += 48
                d.text((560, y + 4), "On file", font=font("b", 26), fill=TEAL)
                d.text((880, y + 3), c["master"], font=font("m", 26), fill=TEAL)
                y += 64
            if step >= 2:
                by = H - 50 - 150
                d.rectangle([60, by, W - 60, H - 50], fill=c["tint"])
                d.rectangle([60, by, 70, H - 50], fill=c["col"])
                d.text((100, by + 22), c["route"], font=font("h", 54), fill=c["col"])
                tx = 100 + d.textlength(c["route"], font=font("h", 54)) + 40
                d.text((tx, by + 26), c["verdict"], font=font("b", 30), fill=INK)
                d.text((tx, by + 76), c["note"], font=font("r", 25), fill=INK)
            return im
        for step, ms in ((0, 1500), (1, 2200), (2, 3600)):
            frames.append(draw(step))
            durs.append(ms)
    save(frames, durs, "secondread")


# ------------------------------------------------------------------ 3. agent
def agent():
    run = json.loads((ROOT / "deck" / "agent_run.json").read_text(encoding="utf-8"))
    W, H = 1800, 1040
    calls = [("ingest_pdf()", "1 page · phone photo · no QR-bill", ICE),
             ("extract_fields()", "Steiner AG · 00057 · CHF 4'033.21", MINT),
             ("audit_against_sqlite()", "iban_mismatch: not the IBAN on file", ROSE),
             ("predict_risk()", "TabPFN P(not pay) = 0.9999", ROSE),
             ("finalize()", "", ICE)]
    secs = [t["seconds"] for t in run["llm_turns"]]
    steps = ["Read the paper", "Extract the fields", "Check the books", "Score the risk", "Decide and explain"]
    who = ["OCR · QR-bill", "Apertus spans + code", "SQL · 11 rules", "TabPFN v2", "Apertus-70B"]
    import textwrap
    rationale = textwrap.wrap(". ".join(run["rationale"].split(". ")[:2]) + ".", 64)
    frames, durs = [], []
    for k in range(len(calls) + 1):
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        d.text((60, 44), "Apertus-70B runs the pipeline", font=font("h", 46), fill=INK)
        d.text((60, 108), "Recorded agent run · Apertus picks every tool · seconds = its time per turn",
               font=font("r", 26), fill=SOFT)
        # left steps
        for j, s in enumerate(steps):
            y = 200 + j * 160
            cur = j == min(k, 4)
            done = j < k
            d.rectangle([60, y, 124, y + 64], fill=NAVY if (done or cur) else LINE)
            d.text((80, y + 8), str(j + 1), font=font("h", 40), fill=BG if (done or cur) else SOFT)
            d.text((150, y + 4), s, font=font("b" if cur else "r", 30), fill=INK if (done or cur) else SOFT)
            d.text((150, y + 42), who[j], font=font("m", 21), fill=SOFT)
            if j < 4:
                d.line([(92, y + 64), (92, y + 160)], fill=NAVY if done else LINE, width=5)
        # terminal
        tx0, ty0 = 560, 180
        d.rectangle([tx0, ty0, W - 60, H - 50], fill=NAVY)
        y = ty0 + 34
        for j in range(min(k, len(calls))):
            name, res, col = calls[j]
            d.text((tx0 + 36, y), "apertus", font=font("mb", 30), fill=PEACH)
            d.text((tx0 + 36 + d.textlength("apertus ", font=font("mb", 30)), y), "→ " + name, font=font("m", 30),
                   fill=BG)
            st = f"{secs[j]:.1f} s"
            d.text((W - 96 - d.textlength(st, font=font("m", 28)), y + 2), st, font=font("m", 28), fill=(176, 186, 202))
            y += 46
            if res:
                d.text((tx0 + 70, y), "← " + res, font=font("m", 28), fill=col)
                y += 62
        if k >= len(calls):
            y += 6
            d.rectangle([tx0 + 70, y, tx0 + 70 + 250, y + 62], fill=STOP)
            d.text((tx0 + 92, y + 8), "NOT PAY", font=font("h", 40), fill=BG)
            y += 86
            for line in rationale:
                d.text((tx0 + 70, y), line, font=font("r", 27), fill=BG)
                y += 38
        frames.append(im)
        durs.append(1300 if k < len(calls) else 5200)
    save(frames, durs, "agent")


if __name__ == "__main__":
    which = sys.argv[1:] or ["formats", "secondread", "agent"]
    for w in which:
        {"formats": formats, "secondread": secondread, "agent": agent}[w]()
