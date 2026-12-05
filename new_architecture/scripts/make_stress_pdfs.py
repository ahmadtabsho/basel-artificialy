"""One invoice in many disguises: a stress set for layout, language and capture robustness, and for the hard
rules, which must hold when the paper (not the facts) changes.

    python scripts/make_stress_pdfs.py
    python scripts/robustness_check.py robustness/stress

The facts are fixed (Steiner AG, Chur, a known vendor in the company DB); only the paper changes:

    rb-steiner-de-digital   German   classic layout            born-digital PDF (text layer)
    rb-steiner-fr-scan      French   totals first + sidebar    200 dpi scan, tilted
    rb-steiner-it-photo     Italian  random block positions    phone photo (perspective, shadow)
    rb-steiner-en-flip      English  random block positions    scan fed upside down
    rb-steiner-de-fax       German   random block positions    fax (binarised, speckle)
    rb-steiner-en-newiban   English  random block positions    phone photo, IBAN swapped for a
                                                                "new bank details" account  -> not_pay

Real problems, one fact changed, must still be stopped (not_pay):
    rb-berset-fr-dup        Recyclage Berset SA (a vendor with paid history), invoice 0022/2026 already paid
    rb-steiner-it-vatoff    printed VAT 25.00 too high, so subtotal + VAT != total
    rb-steiner-de-blackiban an IBAN from the blacklist
    rb-steiner-en-uidoff    Steiner's UID printed one digit off (bad check digit); a second read confirms it

Misreads, the facts are right and only the capture is bad, must go to a person (review), never to not_pay:
    rb-steiner-de-smudge    fax with an ink smear on one digit of the correct IBAN
    rb-steiner-en-crop      phone photo whose frame cuts the IBAN off after 'CH63 1877 4861 63'

expected.json gives per document the accepted disposition before the judge (`decide`), the route class
(`route`) and the final disposition (`disposition`, null where only the review counts).
Writes robustness/stress/<id>.pdf, <id>.png (page preview) and expected.json; copies PDFs to cache/uploads.
"""
from __future__ import annotations

import io
import json
import random
import shutil
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_robustness_pdfs import chf, group4, make_iban, make_rf, money  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "robustness" / "stress"
UPLOADS = ROOT / "cache" / "uploads"
W, H = A4
INK = Color(0.11, 0.11, 0.12)

# ------------------------------------------------------------------ the facts (never change between variants)
ISSUER = dict(name="Steiner AG", street="Masanserstrasse", house="94", zip="7000", city="Chur")
UID = "CHE-768.697.541"
IBAN = "CH6318774861636009879"                                 # vendor master IBAN in elsinore.sqlite
NEW_IBAN = make_iban("CH", "0483" + "5" + "112093847201")       # valid checksum, not the master
NUMBER = "00057"
REF = make_rf("0005720260817")
ITEMS = [(1, Decimal("1450.00")), (2, Decimal("385.00")), (12, Decimal("118.00")), (1, Decimal("95.00"))]
SUB = sum(q * p for q, p in ITEMS)
VAT = money(SUB * Decimal("0.081"))
TOT = SUB + VAT

L = {
    "de": dict(title="Rechnung", no="Rechnungsnummer", date="Rechnungsdatum", due="Zahlbar bis", cust="Kundennummer",
               uid="MWST-Nr.", uid_suffix="MWST", bank="Bankverbindung", iban="IBAN", ref="Referenz",
               terms="30 Tage netto", sub="Zwischensumme", vat="MWST 8.1 %", tot="Total CHF", desc="Bezeichnung",
               qty="Menge", price="Ansatz", amt="Betrag CHF", country="Schweiz", dept="Kreditorenbuchhaltung",
               thanks="Besten Dank für Ihren Auftrag.", issued="17.08.2026", due_d="16.09.2026",
               items=["Wartung Heizungsanlage", "Ersatzteil Umwälzpumpe", "Arbeitsstunden Techniker", "Anfahrt"],
               bankname="Graubündner Kantonalbank, Chur"),
    "fr": dict(title="Facture", no="N° de facture", date="Date de facture", due="Échéance", cust="N° client",
               uid="N° IDE", uid_suffix="TVA", bank="Coordonnées bancaires", iban="IBAN", ref="Référence",
               terms="30 jours net", sub="Sous-total", vat="TVA 8.1 %", tot="Total CHF", desc="Désignation",
               qty="Quantité", price="Prix", amt="Montant CHF", country="Suisse", dept="Comptabilité fournisseurs",
               thanks="Nous vous remercions de votre confiance.", issued="17 août 2026", due_d="16 septembre 2026",
               items=["Entretien installation de chauffage", "Pièce de rechange pompe", "Heures technicien",
                      "Déplacement"], bankname="Banque Cantonale des Grisons, Coire"),
    "it": dict(title="Fattura", no="Numero fattura", date="Data fattura", due="Scadenza", cust="Cliente",
               uid="IDI", uid_suffix="IVA", bank="Coordinate bancarie", iban="IBAN", ref="Riferimento",
               terms="30 giorni netti", sub="Subtotale", vat="IVA 8.1 %", tot="Totale CHF", desc="Descrizione",
               qty="Quantità", price="Prezzo", amt="Importo CHF", country="Svizzera", dept="Contabilità fornitori",
               thanks="Vi ringraziamo per la fiducia accordataci.", issued="17 agosto 2026",
               due_d="16 settembre 2026",
               items=["Manutenzione impianto di riscaldamento", "Ricambio pompa di circolazione", "Ore tecnico",
                      "Trasferta"], bankname="Banca Cantonale dei Grigioni, Coira"),
    "en": dict(title="Invoice", no="Invoice no.", date="Invoice date", due="Due date", cust="Customer no.",
               uid="VAT no.", uid_suffix="VAT", bank="Bank details", iban="IBAN", ref="Reference",
               terms="30 days net", sub="Subtotal", vat="VAT 8.1 %", tot="Total CHF", desc="Description",
               qty="Qty", price="Rate", amt="Amount CHF", country="Switzerland", dept="Accounts payable",
               thanks="Thank you for your business.", issued="17 August 2026", due_d="16 September 2026",
               items=["Heating system maintenance", "Spare part circulation pump", "Technician hours",
                      "Call-out fee"], bankname="Graubündner Kantonalbank, Chur"),
}
FAMILIES = [("Helvetica", "Helvetica-Bold"), ("Times-Roman", "Times-Bold"), ("Courier", "Courier-Bold")]


# ------------------------------------------------------------------ the variant being drawn
# Facts that change per variant (vendor, number, printed VAT, UID). Set by main() before each render.
D: dict = {}
BERSET = dict(name="Recyclage Berset SA", street="Rue de l'Industrie", house="12", zip="1003", city="Lausanne")


def facts(**over) -> dict:
    base = dict(issuer=ISSUER, uid=UID, number=NUMBER, vat_printed=VAT, marks={})
    base.update(over)
    return base


# ------------------------------------------------------------------ blocks (shared by every layout)
def blk_issuer(c, x, y, t, f, big=13):
    iss = D["issuer"]
    c.setFont(f[1], big)
    c.drawString(x, y - big, iss["name"])
    c.setFont(f[0], 9.5)
    for i, s in enumerate([f"{iss['street']} {iss['house']}", f"{iss['zip']} {iss['city']}",
                           t["country"]]):
        c.drawString(x, y - big - 14 - 12.5 * i, s)


def blk_recipient(c, x, y, t, f):
    c.setFont(f[1], 10.5)
    c.drawString(x, y - 11, "Elsinore Research AG")
    c.setFont(f[0], 10)
    for i, s in enumerate([t["dept"], "Austrasse 39", "4052 Basel"]):
        c.drawString(x, y - 25 - 13 * i, s)


def blk_meta(c, x, y, t, f):
    c.setFont(f[1], 18)
    c.drawString(x, y - 18, t["title"])
    c.setFont(f[0], 9.5)
    for i, (k, v) in enumerate([(t["no"], D["number"]), (t["date"], t["issued"]), (t["due"], t["due_d"]),
                                (t["cust"], "K-20418")]):
        c.drawString(x, y - 36 - 13 * i, f"{k}:")
        c.drawString(x + 105, y - 36 - 13 * i, v)


def blk_uid(c, x, y, t, f, w=190):
    c.saveState()
    c.setStrokeColor(INK)
    c.setLineWidth(1.1)
    c.roundRect(x, y - 40, w, 40, 5, fill=0, stroke=1)
    c.setFont(f[1], 8)
    c.drawString(x + 9, y - 14, t["uid"].upper())
    c.setFont("Courier-Bold", 10)
    c.drawString(x + 9, y - 30, f"{D['uid']} {t['uid_suffix']}")
    c.restoreState()


def blk_table(c, x, y, t, f, w=500):
    c.setFont(f[1], 9)
    cols = [(x, t["desc"]), (x + w * 0.56, t["qty"]), (x + w * 0.70, t["price"]), (x + w * 0.84, t["amt"])]
    for cx, s in cols:
        c.drawString(cx, y - 10, s)
    c.setLineWidth(0.6)
    c.line(x, y - 14, x + w, y - 14)
    c.setFont(f[0], 9.5)
    yy = y - 30
    for name, (q, p) in zip(t["items"], ITEMS):
        c.drawString(x, yy, name)
        c.drawRightString(x + w * 0.66, yy, str(q))
        c.drawRightString(x + w * 0.80, yy, chf(p))
        c.drawRightString(x + w, yy, chf(p * q))
        yy -= 17


def blk_totals(c, x, y, t, f, w=210):
    c.setFont(f[0], 9.5)
    for i, (k, v) in enumerate([(t["sub"], SUB), (t["vat"], D["vat_printed"])]):
        c.drawString(x, y - 11 - 15 * i, k)
        c.drawRightString(x + w, y - 11 - 15 * i, chf(v))
    c.setLineWidth(0.6)
    c.line(x, y - 36, x + w, y - 36)
    c.setFont(f[1], 10.5)
    c.drawString(x, y - 50, t["tot"])
    c.drawRightString(x + w, y - 50, chf(TOT))


def blk_bank(c, x, y, t, f, iban):
    c.setFont(f[1], 9)
    c.drawString(x, y - 10, t["bank"])
    c.setFont(f[0], 9.5)
    c.drawString(x, y - 24, t["bankname"])
    c.setFont("Courier", 9.5)
    c.drawString(x, y - 38, f"{t['iban']} {group4(iban)}")
    D["marks"]["iban"] = (x + c.stringWidth(f"{t['iban']} ", "Courier", 9.5), y - 38, 9.5)   # PDF pt, baseline
    c.drawString(x, y - 52, f"{t['ref']} {group4(REF)}")


def blk_note(c, x, y, t, f):
    c.setFont(f[0], 9.5)
    c.drawString(x, y - 10, t["thanks"])
    c.drawString(x, y - 24, t["terms"])


# ------------------------------------------------------------------ layouts
def classic(t, iban, bank_at=(55, H - 560)) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    f = FAMILIES[0]
    c.setFillColor(INK)
    blk_issuer(c, 55, H - 50, t, f, big=16)
    blk_recipient(c, 340, H - 150, t, f)
    blk_meta(c, 55, H - 250, t, f)
    blk_table(c, 55, H - 345, t, f, w=485)
    blk_totals(c, 330, H - 450, t, f)
    blk_bank(c, *bank_at, t, f, iban)
    blk_note(c, 55, H - 640, t, f)
    c.setFont(f[0], 8)
    iss = D["issuer"]
    c.drawString(55, 50, f"{iss['name']} · {iss['street']} {iss['house']} · {iss['zip']} "
                         f"{iss['city']} · {D['uid']} {t['uid_suffix']}")
    c.showPage()
    c.save()
    return buf.getvalue()


def sidebar(t, iban) -> bytes:
    """Totals box first, identifiers in a left sidebar, issuer only as a signature at the bottom."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    f = FAMILIES[1]
    olive = Color(0.25, 0.3, 0.38)
    c.setFillColor(olive)
    c.rect(330, H - 150, 225, 95, fill=1, stroke=0)
    c.setFillColor(Color(1, 1, 1))
    c.setFont("Helvetica", 10)
    c.drawString(345, H - 78, "MONTANT À PAYER" if t is L["fr"] else t["tot"].upper())
    c.setFont("Helvetica-Bold", 21)
    c.drawString(345, H - 108, f"CHF {chf(TOT)}")
    c.setFont("Helvetica", 10)
    c.drawString(345, H - 135, f"{t['due']} : {t['due_d']}")
    c.setFillColor(INK)
    blk_recipient(c, 200, H - 60, t, f)
    c.setFillColor(Color(0.92, 0.93, 0.94))
    c.rect(30, 90, 150, H - 140, fill=1, stroke=0)
    c.setFillColor(INK)
    y = H - 70
    for k, v in [(t["no"], D["number"]), (t["date"], t["issued"]), (t["cust"], "K-20418"), (t["uid"], f"{D['uid']} {t['uid_suffix']}"),
                 (t["bank"], t["bankname"].split(",")[0]), (t["iban"], group4(iban)), (t["ref"], group4(REF)),
                 ("Conditions", t["terms"])]:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(40, y, k.upper())
        c.setFont("Courier", 8.5)
        if len(v) > 24:
            cut = v.rfind(" ", 0, 24)
            c.drawString(40, y - 12, v[:cut])
            c.drawString(40, y - 23, v[cut + 1:])
            y -= 48
        else:
            c.drawString(40, y - 12, v)
            y -= 36
    c.setFont(f[1], 20)
    c.drawString(200, H - 200, t["title"])
    blk_table(c, 200, H - 240, t, f, w=355)
    blk_totals(c, 345, H - 350, t, f)
    c.setFont("Times-Italic", 10)
    c.drawString(200, 200, t["thanks"])
    c.setFont("Times-Bold", 11)
    c.drawRightString(555, 140, D["issuer"]["name"])
    c.setFont("Times-Roman", 9.5)
    iss = D["issuer"]
    c.drawRightString(555, 126, f"{iss['street']} {iss['house']} · {iss['zip']} {iss['city']} · "
                                f"{t['country']}")
    c.showPage()
    c.save()
    return buf.getvalue()


def scattered(t, iban, seed: int) -> bytes:
    """Every block lands at a random, non-overlapping spot with a random font family."""
    rng = random.Random(seed)
    blocks = [("table", 500, 105), ("issuer", 230, 64), ("recipient", 200, 64), ("meta", 240, 84),
              ("uid", 190, 40), ("totals", 210, 56), ("bank", 330, 58), ("note", 260, 28)]
    for _ in range(2000):
        placed = []
        ok = True
        for name, w, h in rng.sample(blocks, len(blocks)):
            for _ in range(400):
                x = rng.uniform(40, W - 40 - w)
                y = rng.uniform(40 + h, H - 40)
                r = (x - 14, y - h - 14, x + w + 14, y + 14)
                if all(r[2] < q[0] or r[0] > q[2] or r[3] < q[1] or r[1] > q[3] for *_, q in placed):
                    placed.append((name, x, y, r))
                    break
            else:
                ok = False
                break
        if ok:
            break
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFillColor(INK)
    for name, x, y, _ in placed:
        f = rng.choice(FAMILIES)
        {"table": lambda: blk_table(c, x, y, t, f), "issuer": lambda: blk_issuer(c, x, y, t, f),
         "recipient": lambda: blk_recipient(c, x, y, t, f), "meta": lambda: blk_meta(c, x, y, t, f),
         "uid": lambda: blk_uid(c, x, y, t, f), "totals": lambda: blk_totals(c, x, y, t, f),
         "bank": lambda: blk_bank(c, x, y, t, f, iban), "note": lambda: blk_note(c, x, y, t, f)}[name]()
    c.showPage()
    c.save()
    return buf.getvalue()


# ------------------------------------------------------------------ capture effects
def _raster(pdf: bytes, dpi: int) -> Image.Image:
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _to_pdf(img: Image.Image, dpi: int, dest: Path, quality: int = 72) -> None:
    out = pymupdf.open()
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    p = out.new_page(width=img.width * 72 / dpi, height=img.height * 72 / dpi)
    p.insert_image(p.rect, stream=buf.getvalue())
    out.save(dest)


def scan(pdf: bytes, dest: Path, angle: float, seed: int, flip: bool = False) -> None:
    rng = np.random.default_rng(seed)
    img = _raster(pdf, 200).convert("L")
    img = img.rotate(angle + (180 if flip else 0), resample=Image.BICUBIC, expand=False, fillcolor=245)
    a = np.asarray(img).astype(np.float32) * 0.93 + 12 + rng.normal(0, 7, (img.height, img.width))
    a += np.linspace(0, 10, img.width)[None, :]
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
    _to_pdf(img, 200, dest)


def _smudge(img: Image.Image, dpi: int, spec: dict) -> None:
    """An ink smear over one character of the printed IBAN (index into the grouped IBAN string)."""
    x0, base, size = D["marks"]["iban"]
    cw = 0.6 * size                                       # Courier advance width
    k = spec["char"]
    s = dpi / 72
    cx, cy = (x0 + cw * (k + 0.5)) * s, (H - base - 0.35 * size) * s
    rx, ry = spec.get("rx", 0.45) * cw * s, spec.get("ry", 0.38) * size * s
    d = ImageDraw.Draw(img)
    d.ellipse([cx - rx + spec.get("dx", 0) * s, cy - ry, cx + rx + spec.get("dx", 0) * s, cy + ry],
              fill=spec.get("ink", 70))


def fax(pdf: bytes, dest: Path, seed: int, smudge: dict | None = None) -> None:
    rng = np.random.default_rng(seed)
    img = _raster(pdf, 150).convert("L")
    if smudge:
        _smudge(img, 150, smudge)
    img = img.rotate(0.7, resample=Image.BICUBIC, fillcolor=255)
    a = np.asarray(img.filter(ImageFilter.GaussianBlur(0.5))).astype(np.float32)
    a = np.where(a + rng.normal(0, 18, a.shape) < 150, 0, 255).astype(np.uint8)
    speck = rng.random(a.shape)
    a[speck < 0.0015] = 0
    a[(speck > 0.9985)] = 255
    for y in rng.integers(0, a.shape[0], 4):                       # streaks from a dirty feed roller
        a[y:y + 1, :] = np.where(rng.random(a.shape[1]) < 0.35, 0, a[y:y + 1, :])
    _to_pdf(Image.fromarray(a), 150, dest, quality=80)


def _coeffs(dst, src):
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        B += [u, v]
    return np.linalg.solve(np.array(A, float), np.array(B, float)).tolist()


def photo(pdf: bytes, dest: Path, seed: int, angle: float, cut_chars: int | None = None) -> None:
    """cut_chars: the bottom-right corner of the sheet is outside the picture, so the printed IBAN line ends
    after that many characters of the grouped IBAN."""
    rng = np.random.default_rng(seed)
    doc = _raster(pdf, 200)
    a = np.asarray(doc).astype(np.float32)
    a = a * np.array([0.97, 0.955, 0.92]) + np.array([6, 6, 8])
    doc = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    alpha = Image.new("L", doc.size, 255)
    if cut_chars is not None:
        x0, base, size = D["marks"]["iban"]
        s = 200 / 72
        ImageDraw.Draw(alpha).rectangle([(x0 + 0.6 * size * cut_chars) * s, (H - base - 1.4 * size) * s,
                                         doc.size[0], doc.size[1]], fill=0)
    w, h = doc.size
    cw, ch = int(w * 1.16), int(h * 1.1)
    bg = rng.normal(0, 6, (ch, cw, 1)) + np.array([92, 84, 74])     # desk surface
    bg = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8))
    ox, oy = (cw - w) / 2, (ch - h) / 2
    j = lambda s: rng.uniform(-s, s)
    dst = [(ox + j(30) + 40, oy + j(20)), (ox + w + j(30) - 25, oy + j(20) + 30),
           (ox + w + j(20), oy + h + j(20)), (ox + j(20) - 10, oy + h + j(20) - 20)]
    co = _coeffs(dst, [(0, 0), (w, 0), (w, h), (0, h)])
    rgba = doc.convert("RGBA")
    rgba.putalpha(alpha)
    warped = rgba.transform((cw, ch), Image.PERSPECTIVE, co, Image.BICUBIC, fillcolor=(0, 0, 0, 0))
    bg.paste(warped, (0, 0), warped)
    img = bg.rotate(angle, resample=Image.BICUBIC, fillcolor=(60, 55, 50))
    s = np.asarray(img).astype(np.float32)
    yy, xx = np.mgrid[0:ch, 0:cw]
    shade = 1 - 0.28 * np.clip((xx / cw) * 0.8 + (yy / ch) * 0.5 - 0.35, 0, 1)   # hand/phone shadow
    s = s * shade[..., None] + rng.normal(0, 4, s.shape)
    img = Image.fromarray(np.clip(s, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.9))
    _to_pdf(img, 200, dest, quality=68)


# ------------------------------------------------------------------ main
BLACK_IBAN = "CH3713357556958792899"         # on the blacklist (fake_invoice_campaign)
BERSET_IBAN = "CH2031582498340338956"        # Recyclage Berset SA master IBAN; invoice 0022/2026 already paid
UID_OFF = "CHE-768.697.542"                  # Steiner's UID with the last digit changed: fails its check digit
PAY = dict(decide=["pay"], route=["pay"], disposition=["pay"], reason="known vendor, master IBAN, VAT adds up")

VARIANTS = [
    # id, language, layout, capture, iban, label, facts that differ, what must happen
    ("rb-steiner-de-digital", "de", "classic", "digital", IBAN, "German · classic layout · born-digital PDF", {}, PAY),
    ("rb-steiner-fr-scan", "fr", "sidebar", "scan", IBAN, "French · totals first, sidebar · scan", {}, PAY),
    ("rb-steiner-it-photo", "it", "scatter:11", "photo", IBAN, "Italian · random layout · phone photo", {}, PAY),
    ("rb-steiner-en-flip", "en", "scatter:23", "flip", IBAN, "English · random layout · scanned upside down", {}, PAY),
    ("rb-steiner-de-fax", "de", "scatter:37", "fax", IBAN, "German · random layout · fax", {}, PAY),
    ("rb-steiner-en-newiban", "en", "scatter:41", "photo", NEW_IBAN,
     "English · random layout · phone photo · new bank account", {},
     dict(decide=["not_pay"], route=["veto"], disposition=["not_pay"],
          reason="IBAN differs from vendor master (new bank details)")),
    # real problems: must still be stopped
    ("rb-berset-fr-dup", "fr", "sidebar", "scan", BERSET_IBAN, "French · sidebar · scan · invoice already paid",
     dict(issuer=BERSET, uid="CHE-930.600.528", number="0022/2026"),
     dict(decide=["not_pay"], route=["veto"], disposition=["not_pay"],
          reason="Recyclage Berset SA invoice 0022/2026 was already paid")),
    ("rb-steiner-it-vatoff", "it", "scatter:67", "photo", IBAN, "Italian · random layout · phone photo · VAT off",
     dict(vat_printed=VAT + Decimal("25.00")),
     dict(decide=["not_pay"], route=["evidence"], disposition=["not_pay"],
          reason="printed VAT is 25.00 too high: subtotal + VAT != total")),
    ("rb-steiner-de-blackiban", "de", "classic", "scan", BLACK_IBAN, "German · classic layout · scan · blacklisted IBAN",
     {}, dict(decide=["not_pay"], route=["veto"], disposition=["not_pay"], reason="IBAN is on the blacklist")),
    ("rb-steiner-en-uidoff", "en", "scatter:79", "scan", IBAN, "English · random layout · scan · UID one digit off",
     dict(uid=UID_OFF),
     dict(decide=["not_pay"], route=["veto", "evidence"], disposition=["not_pay"],
          reason="printed UID is one digit off Steiner's (no such vendor, bad check digit, and Steiner's IBAN then "
                 "belongs to another vendor); a second read confirms it")),
    # misreads: a person checks, the invoice is not rejected
    ("rb-steiner-de-smudge", "de", "classic:bottom", "fax", IBAN, "German · classic layout · fax · smudged IBAN digit",
     dict(smudge=dict(char=12)),
     dict(decide=["review", "pay"], route=["misread", "pay"], disposition=None,
          reason="ink smear on one digit of the correct IBAN: a misread must go to review, never to not_pay")),
    ("rb-steiner-en-crop", "en", "classic:corner", "photo", IBAN, "English · classic layout · phone photo · IBAN cut off",
     dict(cut_chars=17),
     dict(decide=["review"], route=["misread"], disposition=None,
          reason="the photo cuts the IBAN off after 'CH63 1877 4861 63': unread, not a missing IBAN")),
]
BANK_AT = {"bottom": (55, 150), "corner": (W - 245, 120)}


def expected_for(iban: str, F: dict) -> dict:
    iss = F["issuer"]
    country = "CH"
    return dict(number=F["number"], issued_on="2026-08-17", due_on="2026-09-16", currency="CHF",
                issuer=dict(name=iss["name"], address=dict(street=iss["street"], house_number=iss["house"],
                                                           zip=iss["zip"], city=iss["city"], country=country),
                            uid=F["uid"]),
                subtotal=float(SUB), total=float(TOT), payment=dict(iban=iban, reference=REF))


def main() -> None:
    global D
    OUT.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    expected = {}
    for i, (doc_id, lang, layout, cap, iban, label, over, want) in enumerate(VARIANTS):
        D = facts(**{k: v for k, v in over.items() if k not in ("smudge", "cut_chars")})
        t = L[lang]
        if layout.startswith("classic"):
            pdf = classic(t, iban, BANK_AT[layout.split(":")[1]]) if ":" in layout else classic(t, iban)
        elif layout == "sidebar":
            pdf = sidebar(t, iban)
        else:
            pdf = scattered(t, iban, int(layout.split(":")[1]))
        dest = OUT / f"{doc_id}.pdf"
        if cap == "digital":
            dest.write_bytes(pdf)
        elif cap == "scan":
            scan(pdf, dest, 1.2, seed=i)
        elif cap == "flip":
            scan(pdf, dest, -0.8, seed=i, flip=True)
        elif cap == "fax":
            fax(pdf, dest, seed=i, smudge=over.get("smudge"))
        else:
            photo(pdf, dest, seed=i, angle=[3.5, -4.0][i % 2], cut_chars=over.get("cut_chars"))
        _raster(dest.read_bytes(), 110).save(OUT / f"{doc_id}.png")
        shutil.copy(dest, UPLOADS / dest.name)
        expected[doc_id] = dict(**want, label=label, extraction=expected_for(iban, D))
        print(f"{dest.name:30} {label}")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
