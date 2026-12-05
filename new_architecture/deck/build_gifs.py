"""Animated figures for the pitch deck, drawn from real pipeline output (no mock-ups).

    python deck/build_gifs.py robust     # robustness/stress: page as received -> fields found -> decision
    python deck/build_gifs.py agent      # Apertus agent run (deck/agent_run.json from deck/agent_run.py)

Writes deck/assets/*.gif and a static .png of the last frame (for the PDF export of the deck).
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "deck" / "assets"
OUT.mkdir(parents=True, exist_ok=True)

F = "C:/Windows/Fonts/"
def font(name, size): return ImageFont.truetype(F + name, size)
REG, BOLD, MONO = "calibri.ttf", "calibrib.ttf", "consola.ttf"

INK, SOFT, LINE, BG = (17, 24, 39), (107, 114, 128), (229, 231, 235), (255, 255, 255)
BRAND, PAY, STOP = (79, 70, 229), (21, 128, 61), (185, 28, 28)
TINT_PAY, TINT_STOP, TINT = (236, 253, 243), (254, 242, 242), (247, 248, 250)

FIELDS = [("number", "Invoice number"), ("issued_on", "Issue date"), ("due_on", "Due date"), ("currency", "Currency"),
          ("issuer.name", "Issuer"), ("issuer.address.street", "Street"), ("issuer.address.house_number", "House no."),
          ("issuer.address.zip", "ZIP"), ("issuer.address.city", "City"), ("issuer.address.country", "Country"),
          ("issuer.uid", "UID"), ("subtotal", "Subtotal"), ("total", "Total"), ("payment.iban", "IBAN"),
          ("payment.reference", "Reference")]
BOX_ORDER = [["issuer.name", "issuer.address.street", "issuer.address.city"], ["number", "issued_on", "due_on"],
             ["issuer.uid", "subtotal", "total"], ["payment.iban", "payment.reference"]]
ROWS_FOR_STEP = [{"issuer.name", "issuer.address.street", "issuer.address.house_number", "issuer.address.zip",
                  "issuer.address.city", "issuer.address.country"}, {"number", "issued_on", "due_on", "currency"},
                 {"issuer.uid", "subtotal", "total"}, {"payment.iban", "payment.reference"}]


def flat(d, p=""):
    o = {}
    for k, v in d.items():
        if isinstance(v, dict):
            o.update(flat(v, p + k + "."))
        else:
            o[p + k] = v
    return o


def fmt(v):
    if v is None:
        return "null"
    if isinstance(v, float):
        return f"{v:,.2f}".replace(",", "'")
    return str(v)


def fit(img: Image.Image, w: int, h: int) -> Image.Image:
    s = min(w / img.width, h / img.height)
    return img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)


def raw_page(pdf: Path) -> Image.Image:
    page = pymupdf.open(pdf)[0]
    pix = page.get_pixmap(dpi=110, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def text_w(d, s, f): return d.textlength(s, font=f)


# ------------------------------------------------------------------ robustness figure
def robust() -> None:
    from elsinore import extract, ingest
    from ui import pages as PG

    sdir = ROOT / "robustness" / "stress"
    exp = json.loads((sdir / "expected.json").read_text(encoding="utf-8"))
    res = json.loads((sdir / "results.json").read_text(encoding="utf-8"))
    W, H = 1600, 760
    frames, durs = [], []
    n = len(exp)
    for k, (doc_id, e) in enumerate(exp.items()):
        r = res[doc_id]
        pdf = sdir / f"{doc_id}.pdf"
        rec = ingest.load(doc_id)
        p0 = rec["pages"][0]
        meta = PG.render(pdf, 0, p0.get("rotation", 0))
        page_img = Image.open(io.BytesIO(meta["jpeg"])).convert("RGB")
        ex = extract.load(doc_id)
        lines = [PG.page_lines(pdf, p0, meta)]
        boxes = {b["key"]: b["box"] for b in PG.locate(lines, PG.targets(ex["extraction"], ex.get("spans") or {},
                                                                           ex["aux"])) if b["page"] == 0}
        got, want = flat(r["extraction"]), flat(e["extraction"])
        ok = {f: (got.get(f) == want.get(f)) or (isinstance(want.get(f), float) and isinstance(got.get(f), (int, float))
                                                 and abs(got[f] - want[f]) < .005) for f, _ in FIELDS}
        master_iban = exp[next(iter(exp))]["extraction"]["payment"]["iban"]

        def frame(step: int, received: bool) -> Image.Image:
            im = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(im)
            # header line: which disguise
            d.text((40, 22), f"{k + 1} of {n}", font=font(BOLD, 26), fill=BRAND)
            d.text((40 + 90, 22), e["label"], font=font(REG, 26), fill=INK)
            for j in range(n):                                   # progress dots
                x = W - 40 - (n - j) * 26
                d.ellipse((x, 30, x + 14, 44), fill=BRAND if j <= k else LINE)
            # left: the page
            area = (40, 74, 640, H - 24)
            d.rounded_rectangle(area, 12, fill=TINT)
            src = raw_page(pdf) if received else page_img
            pg = fit(src, area[2] - area[0] - 28, area[3] - area[1] - 28)
            px = area[0] + (area[2] - area[0] - pg.width) // 2
            py = area[1] + (area[3] - area[1] - pg.height) // 2
            im.paste(pg, (px, py))
            if not received:
                ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                od = ImageDraw.Draw(ov)
                for s in range(step):
                    for key in BOX_ORDER[s]:
                        if key in boxes:
                            x0, y0, x1, y1 = boxes[key]
                            bad = key == "payment.iban" and want.get("payment.iban") != master_iban
                            col = STOP if bad else BRAND
                            rect = (px + x0 * pg.width - 4, py + y0 * pg.height - 3, px + x1 * pg.width + 4,
                                    py + y1 * pg.height + 3)
                            od.rectangle(rect, fill=col + (46,), outline=col + (255,), width=3)
                im.paste(ov, (0, 0), ov)
            tag = "as received" if received else ("upright, as OCR read it" if p0.get("rotation") else "as read")
            tw = text_w(d, tag, font(BOLD, 20))
            d.rounded_rectangle((area[0] + 14, area[1] + 14, area[0] + 34 + tw, area[1] + 46), 8, fill=INK)
            d.text((area[0] + 24, area[1] + 17), tag, font=font(BOLD, 20), fill=BG)
            # right: extracted fields
            x0 = 690
            d.text((x0, 80), "Fields extracted by Apertus, checked by code", font=font(BOLD, 26), fill=INK)
            shown = set().union(*ROWS_FOR_STEP[:step]) if step else set()
            y = 126
            for f, lab in FIELDS:
                d.line((x0, y + 30, W - 40, y + 30), fill=LINE, width=1)
                d.text((x0, y + 3), lab, font=font(REG, 22), fill=SOFT)
                if f in shown:
                    val = fmt(got.get(f))
                    bad_iban = f == "payment.iban" and got.get(f) != master_iban
                    d.text((x0 + 190, y + 2), val, font=font(MONO, 21), fill=STOP if bad_iban else INK)
                    good = ok[f]
                    cx = W - 62
                    d.ellipse((cx, y + 4, cx + 22, y + 26), fill=PAY if good else STOP)
                    d.text((cx + 5, y + 2), "✓" if good else "✗", font=font("seguisym.ttf", 17), fill=BG)
                y += 32
            # decision
            if step >= 4:
                pay = r["decision"] == "pay"
                y = H - 92
                d.rounded_rectangle((x0, y, W - 40, y + 66), 12, fill=TINT_PAY if pay else TINT_STOP)
                word = "PAY" if pay else "DO NOT PAY"
                d.text((x0 + 22, y + 14), word, font=font(BOLD, 34), fill=PAY if pay else STOP)
                why = (f"{r['fields_ok']}/15 fields right · every check passes · TabPFN risk {r['p_not_pay']:.3f}"
                       if pay else f"{r['fields_ok']}/15 fields right · IBAN is not the one on file for this vendor")
                d.text((x0 + 30 + text_w(d, word, font(BOLD, 34)), y + 22), why, font=font(REG, 22), fill=INK)
            return im

        rot = bool(p0.get("rotation"))
        seq = [(frame(0, True), 1300 if rot else 800)]
        seq += [(frame(s, False), 380) for s in range(1, 4)]
        seq += [(frame(4, False), 2600)]
        for im, ms in seq:
            frames.append(im)
            durs.append(ms)
    _save(frames, durs, "robustness")


def _save(frames, durs, name) -> None:
    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=128, dither=Image.NONE) for f in frames]
    pal[0].save(OUT / f"{name}.gif", save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True,
                disposal=1)
    frames[-1].save(OUT / f"{name}.png")
    print(OUT / f"{name}.gif", f"{(OUT / f'{name}.gif').stat().st_size / 1e6:.1f} MB", len(frames), "frames")


# ------------------------------------------------------------------ agent figure
def agent() -> None:
    import textwrap
    run = json.loads((ROOT / "deck" / "agent_run.json").read_text(encoding="utf-8"))
    T = {t["name"]: t for t in run["tools"]}
    secs = [t["seconds"] for t in run["llm_turns"]]
    ex = T["extract_fields"]["result"]["extraction"]
    iban = ex["payment"]["iban"]
    ib = " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))
    steps = [
        ("ingest_pdf", "Read the paper", "1 page · phone photo · no QR-bill"),
        ("extract_fields", "Extract fields", f"{ex['issuer']['name']} · {ex['number']} · CHF {fmt(ex['total'])}"),
        ("audit_against_sqlite", "Check the books", "iban_mismatch: not the IBAN on file"),
        ("predict_risk", "Score the risk", f"TabPFN P(not pay) = {T['predict_risk']['result']['p_not_pay']:.4f}"),
        ("finalize", "Decide and explain", f"NOT PAY"),
    ]
    W, H = 1000, 640
    DARK, DTXT, DSOFT = (17, 24, 39), (229, 231, 235), (148, 163, 184)
    frames, durs = [], []
    rationale = textwrap.wrap(run["rationale"].split(". This")[0] + ".", 52)

    def frame(k: int) -> Image.Image:
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        d.text((30, 18), "Apertus-70B in charge", font=font(BOLD, 30), fill=INK)
        d.text((30, 56), "Recorded run · Apertus picks each tool · seconds = its time per turn", font=font(REG, 21), fill=SOFT)
        # left: the steps as a vertical rail of nodes
        for i, (_, lab, _) in enumerate(steps):
            y = 112 + i * 102
            on, cur = i < k, i == k - 1
            if i < len(steps) - 1:
                d.line((54, y + 22, 54, y + 102), fill=BRAND if i < k - 1 else LINE, width=4)
            d.ellipse((32, y, 76, y + 44), fill=BRAND if on else BG, outline=BRAND if on else LINE, width=3)
            d.text((48, y + 7), str(i + 1), font=font(BOLD, 24), fill=BG if on else SOFT)
            d.text((90, y + 8), lab, font=font(BOLD if cur else REG, 23), fill=INK if on else SOFT)
        # right: terminal
        x0, y0 = 300, 104
        d.rounded_rectangle((x0, y0, W - 20, H - 16), 14, fill=DARK)
        y = y0 + 20
        mono, monob = font(MONO, 21), font("consolab.ttf", 21)
        for i in range(min(k, len(steps))):
            name, _, res = steps[i]
            d.text((x0 + 22, y), "apertus", font=monob, fill=(165, 180, 252))
            d.text((x0 + 22 + 98, y), f"→ {name}()", font=mono, fill=DTXT)
            d.text((W - 100, y), f"{secs[i]:.1f} s", font=mono, fill=DSOFT)
            y += 29
            col = (252, 165, 165) if i >= 2 else (134, 239, 172)
            if name == "finalize":
                d.rounded_rectangle((x0 + 44, y + 2, x0 + 200, y + 40), 8, fill=(185, 28, 28))
                d.text((x0 + 58, y + 6), "NOT PAY", font=font(BOLD, 25), fill=BG)
                y += 52
                for ln in rationale[:5]:
                    d.text((x0 + 44, y), ln, font=font(REG, 21), fill=DTXT)
                    y += 27
            else:
                d.text((x0 + 44, y), "← " + res, font=mono, fill=col if i in (2, 3) else (134, 239, 172))
                y += 41
        if k < len(steps):
            d.rectangle((x0 + 22, y + 4, x0 + 34, y + 26), fill=DTXT)   # cursor
        return im

    for k in range(1, len(steps) + 1):
        frames.append(frame(k))
        durs.append(1300 if k < len(steps) else 5600)
    _save(frames, durs, "agent")


if __name__ == "__main__":
    {"robust": robust, "agent": agent}[sys.argv[1]]()
