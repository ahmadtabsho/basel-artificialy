"""Generate two synthetic, scan-like invoices with non-standard layouts to probe pipeline robustness.

    python scripts/make_robustness_pdfs.py

Writes robustness/<id>.pdf plus robustness/expected.json (ground truth extraction + disposition), and copies
the PDFs into cache/uploads so the live UI can open them too.

* up-f0e7a1a00141  Fontana Sagl (Italian)   -> pay
      known vendor, master IBAN, valid UID, 8.1 % VAT adds up, new invoice number, normal amount.
      Layout: totals box at the top, UID/IBAN/number/date in a left sidebar, issuer only in a bottom signature
      line, a service-period date as a distractor, no QR-bill.
* up-b7e2c0000185  Brunner Repairs AG (German) -> not_pay
      everything correct EXCEPT a "new bank details" IBAN (valid checksum) that differs from vendor master.
      Layout: total + due date first, UID in a stamp box mid-page, IBAN in a notice box, issue date at the
      bottom next to the signature, issuer only in the footer, no QR-bill.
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
from PIL import Image, ImageFilter
from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "robustness"
UPLOADS = ROOT / "cache" / "uploads"
W, H = A4


# ------------------------------------------------------------------ identifiers
def _mod97(s: str) -> int:
    return int("".join(str(int(c, 36)) for c in s)) % 97


def make_iban(country: str, bban: str) -> str:
    return f"{country}{98 - _mod97(bban + country + '00'):02d}{bban}"


def make_rf(body: str) -> str:
    return f"RF{98 - _mod97(body + 'RF00'):02d}{body}"


def group4(s: str) -> str:
    return " ".join(s[i:i + 4] for i in range(0, len(s), 4))


def chf(x: Decimal) -> str:
    s = f"{x:,.2f}"
    return s.replace(",", "'")


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ scan effect
def to_scanned_pdf(vector_pdf: bytes, dest: Path, angle: float, seed: int) -> None:
    rng = np.random.default_rng(seed)
    src = pymupdf.open(stream=vector_pdf, filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=200, alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
        img = img.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=245)
        a = np.asarray(img).astype(np.float32)
        a = a * 0.93 + 12 + rng.normal(0, 7, a.shape)            # paper tone + sensor noise
        a += np.linspace(0, 10, a.shape[1])[None, :]               # uneven lighting
        img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=72)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=buf.getvalue())
    out.save(dest)


# ------------------------------------------------------------------ invoice 1: Fontana Sagl -> pay
def fontana() -> tuple[bytes, dict]:
    iban = "CH5113803295841607489"                      # vendor master IBAN
    ref = make_rf("0141720261007")
    lines = [("Trasporto pallet", "FON-152", 120), ("Trasporto pallet", "FON-152", 80),
             ("Trasporto pallet", "FON-152", 200), ("Trasporto pallet", "FON-152", 50)]
    price = Decimal("69.50")
    sub = sum(price * q for *_, q in lines)
    vat = money(sub * Decimal("0.081"))
    tot = sub + vat

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    ink = Color(0.12, 0.12, 0.12)
    olive = Color(0.45, 0.45, 0.15)

    # top: amount due box (right) and recipient (left) - the issuer is NOT in the header
    c.setFillColor(olive)
    c.rect(330, H - 150, 225, 95, fill=1, stroke=0)
    c.setFillColor(Color(1, 1, 1))
    c.setFont("Helvetica", 10)
    c.drawString(345, H - 78, "TOTALE DA PAGARE")
    c.setFont("Helvetica-Bold", 22)
    c.drawString(345, H - 108, f"CHF {chf(tot)}")
    c.setFont("Helvetica", 10)
    c.drawString(345, H - 135, "Scadenza: 24.08.2026")

    c.setFillColor(ink)
    c.setFont("Times-Bold", 12)
    c.drawString(200, H - 70, "Elsinore Research AG")
    c.setFont("Times-Italic", 11)
    c.drawString(200, H - 85, "Ufficio contabilità")
    c.setFont("Times-Roman", 11)
    for i, t in enumerate(["Austrasse 39", "4052 Basel", "Svizzera"]):
        c.drawString(200, H - 100 - 14 * i, t)

    # left sidebar: identifiers
    c.setFillColor(Color(0.93, 0.93, 0.88))
    c.rect(30, 90, 150, H - 140, fill=1, stroke=0)
    c.setFillColor(ink)
    y = H - 70
    side = [("Fattura n.", "00141"), ("Data fattura", "10.07.2026"), ("Cliente", "D227171"),
            ("IDI / IVA", "CHE-794.515.516 IVA"), ("Coordinate bancarie", "Banca Raiffeisen"),
            ("IBAN", group4(iban)), ("Riferimento", group4(ref)), ("Condizioni", "45 giorni netto")]
    for k, v in side:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(40, y, k.upper())
        c.setFont("Courier", 8.5)
        if len(v) > 24:  # wrap long ids over two lines, as narrow sidebars do
            cut = v.rfind(" ", 0, 24)
            c.drawString(40, y - 12, v[:cut])
            c.drawString(40, y - 23, v[cut + 1:])
            y -= 48
        else:
            c.drawString(40, y - 12, v)
            y -= 36

    # main column
    c.setFont("Times-Bold", 20)
    c.setFillColor(olive)
    c.drawString(200, H - 200, "Fattura")
    c.setFillColor(ink)
    c.setFont("Times-Roman", 10.5)
    c.drawString(200, H - 222, "Periodo di riferimento 1 giugno 2026 – 30 giugno 2026 · Pratica gestita da T. Solari")
    c.drawString(200, H - 245, "Gentili Signori, vi fatturiamo le seguenti prestazioni:")

    y = H - 280
    c.setFont("Helvetica-Bold", 9)
    for x, t in [(200, "Descrizione"), (370, "Quantità"), (430, "Prezzo CHF"), (500, "Importo CHF")]:
        c.drawString(x, y, t)
    c.line(200, y - 4, 560, y - 4)
    y -= 22
    dates = ["3 giugno 2026", "11 giugno 2026", "19 giugno 2026", "27 giugno 2026"]
    for (d, art, q), dd in zip(lines, dates):
        c.setFont("Times-Roman", 10)
        c.drawString(200, y, d)
        c.setFont("Times-Roman", 8)
        c.drawString(200, y - 10, f"{art} · {dd}")
        c.setFont("Courier", 9.5)
        c.drawRightString(410, y, f"{q} pz")
        c.drawRightString(480, y, chf(price))
        c.drawRightString(560, y, chf(price * q))
        y -= 30
    c.line(370, y + 10, 560, y + 10)
    c.setFont("Courier", 9.5)
    for k, v in [("Totale netto", sub), ("IVA 8.1%", vat)]:
        c.drawString(370, y - 4, k)
        c.drawRightString(560, y - 4, chf(v))
        y -= 16
    c.setFont("Courier-Bold", 10)
    c.drawString(370, y - 4, "Totale CHF")
    c.drawRightString(560, y - 4, chf(tot))

    c.setFont("Times-Italic", 10)
    c.drawString(200, 200, "Vi ringraziamo per la fiducia accordataci.")
    # issuer: only here, as a signature line bottom-right
    c.setFont("Times-Bold", 11)
    c.drawRightString(560, 140, "Fontana Sagl")
    c.setFont("Times-Roman", 9.5)
    c.drawRightString(560, 126, "Via al Fiume 8 · 6780 Airolo · Svizzera")
    c.drawRightString(560, 113, "Tel. 052 495 49 84 · ufficio@fontana.ch")
    c.showPage()
    c.save()

    exp = dict(number="00141", issued_on="2026-07-10", due_on="2026-08-24", currency="CHF",
               issuer=dict(name="Fontana Sagl", address=dict(street="Via al Fiume", house_number="8", zip="6780",
                                                             city="Airolo", country="CH"), uid="CHE-794.515.516"),
               subtotal=float(sub), total=float(tot), payment=dict(iban=iban, reference=ref))
    return buf.getvalue(), exp


# ------------------------------------------------------------------ invoice 2: Brunner Repairs AG -> not_pay
def brunner() -> tuple[bytes, dict]:
    master_iban = "CH7320871503856307617"
    iban = make_iban("CH", "0078" + "7" + "550913482216")       # valid checksum, NOT the master IBAN
    assert iban != master_iban
    lines = [("Arbeitsstunden Reparatur Hydraulikpumpe", 24, "h", Decimal("135.00")),
             ("Ersatzteile Dichtungssatz HP-40", 6, "Stk", Decimal("145.00")),
             ("Anfahrtspauschale Sarnen–Basel", 1, "Psch", Decimal("150.00")),
             ("Druckprüfung inkl. Prüfprotokoll", 4, "Stk", Decimal("150.00"))]
    sub = sum(p * q for _, q, _, p in lines)
    vat = money(sub * Decimal("0.081"))
    tot = sub + vat

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    ink = Color(0.1, 0.1, 0.1)
    teal = Color(0.1, 0.35, 0.4)

    # recipient top-left, then the amount + due date before anything else
    c.setFillColor(ink)
    c.setFont("Helvetica", 10.5)
    for i, t in enumerate(["Elsinore Research AG", "Kreditorenbuchhaltung", "Austrasse 39", "4052 Basel"]):
        c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 10.5)
        c.drawString(55, H - 70 - 14 * i, t)

    c.setStrokeColor(teal)
    c.setLineWidth(1.5)
    c.rect(330, H - 140, 225, 80, fill=0, stroke=1)
    c.setFont("Helvetica", 9)
    c.drawString(342, H - 78, "Zu überweisender Betrag")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(342, H - 102, f"CHF {chf(tot)}")
    c.setFont("Helvetica", 9)
    c.drawString(342, H - 124, "zahlbar bis 30.08.2026, rein netto")

    c.setFont("Helvetica-Bold", 16)
    c.setFillColor(teal)
    c.drawString(55, H - 190, "Rechnung 00185")
    c.setFillColor(ink)
    c.setFont("Helvetica", 9.5)
    c.drawString(55, H - 207, "Auftrag A-2026-0412 · Einsatz vom 14.07.2026 · Ihr Kontakt: M. Brunner")

    # line items
    y = H - 245
    c.setFont("Helvetica-Bold", 9)
    for x, t in [(55, "Pos."), (85, "Bezeichnung"), (330, "Menge"), (400, "Ansatz"), (480, "Betrag CHF")]:
        c.drawString(x, y, t)
    c.setStrokeColor(ink)
    c.setLineWidth(0.6)
    c.line(55, y - 4, 545, y - 4)
    y -= 20
    c.setFont("Helvetica", 9.5)
    for i, (d, q, u, p) in enumerate(lines, 1):
        c.drawString(55, y, f"{i}")
        c.drawString(85, y, d)
        c.drawRightString(370, y, f"{q} {u}")
        c.drawRightString(440, y, chf(p))
        c.drawRightString(545, y, chf(p * q))
        y -= 18

    # UID as a stamp box floating right, between items and totals
    c.saveState()
    c.setStrokeColor(teal)
    c.setFillColor(teal)
    c.setLineWidth(1.2)
    c.roundRect(55, y - 62, 175, 46, 6, fill=0, stroke=1)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(65, y - 30, "MWST-REGISTER")
    c.setFont("Courier-Bold", 10)
    c.drawString(65, y - 46, "CHE-795.122.289 MWST")
    c.restoreState()

    c.setFont("Helvetica", 9.5)
    ty = y - 20
    for k, v in [("Zwischensumme", sub), ("MWST 8.1 %", vat)]:
        c.drawString(360, ty, k)
        c.drawRightString(545, ty, chf(v))
        ty -= 16
    c.line(360, ty + 10, 545, ty + 10)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(360, ty - 4, "Total CHF")
    c.drawRightString(545, ty - 4, chf(tot))

    # bank-change notice with the IBAN
    by = ty - 80
    c.setFillColor(Color(0.97, 0.94, 0.85))
    c.rect(55, by - 40, 490, 62, fill=1, stroke=0)
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(65, by + 6, "Wichtig: Bitte beachten Sie unsere neue Bankverbindung.")
    c.setFont("Helvetica", 9.5)
    c.drawString(65, by - 10, f"Zuger Kantonalbank, Zug  ·  IBAN {group4(iban)}")
    c.drawString(65, by - 26, "Zahlungen auf das bisherige Konto können nicht mehr berücksichtigt werden.")

    # place + date bottom right, next to the signature
    c.setFont("Helvetica", 10)
    c.drawString(330, 175, "Sarnen, 31. Juli 2026")
    c.setFont("Helvetica-Oblique", 10)
    c.drawString(330, 140, "Freundliche Grüsse")
    c.drawString(330, 126, "M. Brunner")

    # issuer only in the footer
    c.setStrokeColor(teal)
    c.line(55, 80, 545, 80)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(55, 66, "Brunner Repairs AG")
    c.setFont("Helvetica", 8.5)
    c.drawString(55, 54, "Birkenweg 16 · 6060 Sarnen · Schweiz · Tel. 041 660 21 30 · info@brunner-repairs.ch")
    c.showPage()
    c.save()

    exp = dict(number="00185", issued_on="2026-07-31", due_on="2026-08-30", currency="CHF",
               issuer=dict(name="Brunner Repairs AG", address=dict(street="Birkenweg", house_number="16", zip="6060",
                                                                   city="Sarnen", country="CH"), uid="CHE-795.122.289"),
               subtotal=float(sub), total=float(tot), payment=dict(iban=iban, reference=None))
    return buf.getvalue(), exp


def main() -> None:
    OUT.mkdir(exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    random.seed(0)
    expected = {}
    for doc_id, fn, disp, why, angle in [
        ("up-f0e7a1a00141", fontana, "pay", "clean invoice from a known vendor, master IBAN, VAT adds up", 0.8),
        ("up-b7e2c0000185", brunner, "not_pay", "IBAN differs from vendor master (bank-change notice)", -1.1),
    ]:
        pdf, ext = fn()
        dest = OUT / f"{doc_id}.pdf"
        to_scanned_pdf(pdf, dest, angle, seed=len(expected))
        (OUT / f"{doc_id}.vector.pdf").write_bytes(pdf)   # clean born-digital version, for comparison
        shutil.copy(dest, UPLOADS / dest.name)
        expected[doc_id] = dict(disposition=disp, reason=why, extraction=ext)
        print(f"{dest}  expected={disp}  total={ext['total']}  iban={ext['payment']['iban']}")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
