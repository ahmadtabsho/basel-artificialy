"""Real-invoice patterns the challenge data (generated, not collected) never shows: one test invoice each.

    python scripts/make_realworld_pdfs.py
    python scripts/robustness_check.py robustness/realworld

Same known vendor as the stress set (Steiner AG, Chur, master IBAN), so only the pattern changes. Each one
must be read right and paid (a credit note must never be paid automatically):

  amounts      rw-discount-net       discount line, then a net subtotal after the discount, then VAT
               rw-discount-gross     discount line with only the gross subtotal printed (VAT on the net)
               rw-discount-sap       discount written SAP style, minus at the end: '296.30-'
               rw-line-discount      a negative line in the item table (loyalty discount)
               rw-shipping           shipping charge between subtotal and VAT
               rw-rounding           CHF 5-Rappen rounding line
               rw-rounding-implicit  total rounded to 5 Rappen, no rounding line printed
               rw-two-rates          two VAT rates (8.1 % and 2.6 %) with a VAT table
               rw-vat-included       retail style: total includes VAT, VAT and its base printed below
               rw-deposit            deposit already paid deducted after the total, amount due printed
               rw-skonto             early-payment discount offered in the terms (not deducted)
               rw-credit-note        a credit note (Gutschrift): booked, never paid out
  formats      rw-swiss-format       'Fr. 3'203.--', typographic apostrophes, space thousands
  structure    rw-many-ids           order, delivery note, customer and contract numbers and dates
               rw-stamp              receipt stamp with its own date across the header
               rw-multipage          two pages, carried-forward subtotal ('Übertrag'), totals on page 2

Writes robustness/realworld/<id>.pdf, <id>.png and expected.json; copies the PDFs to cache/uploads.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_stress_pdfs as ms  # noqa: E402
from make_robustness_pdfs import chf, money  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "robustness" / "realworld"
W, H = ms.W, ms.H
INK = ms.INK
F0, F1 = "Helvetica", "Helvetica-Bold"
R81, R26 = Decimal("0.081"), Decimal("0.026")

BASE_ITEMS = [  # description per language, qty, unit price, VAT rate
    ({"de": "Wartung Heizungsanlage", "fr": "Entretien installation de chauffage", "it": "Manutenzione impianto",
      "en": "Heating system maintenance"}, 1, Decimal("1450.00"), R81),
    ({"de": "Ersatzteil Umwälzpumpe", "fr": "Pièce de rechange pompe", "it": "Ricambio pompa",
      "en": "Spare part circulation pump"}, 2, Decimal("385.00"), R81),
    ({"de": "Arbeitsstunden Techniker", "fr": "Heures technicien", "it": "Ore tecnico", "en": "Technician hours"},
     12, Decimal("118.00"), R81),
    ({"de": "Anfahrt", "fr": "Déplacement", "it": "Trasferta", "en": "Call-out fee"}, 1, Decimal("95.00"), R81),
]


def items_for(lang, extra=()):
    return [(d[lang] if isinstance(d, dict) else d, q, p, r) for d, q, p, r in list(BASE_ITEMS) + list(extra)]


def line_sum(items):
    return sum(q * p for _, q, p, _ in items)


# ------------------------------------------------------------------ drawing
def head(c, t, title=None, number=None, meta_extra=()):
    ms.blk_issuer(c, 55, H - 50, t, (F0, F1), big=16)
    ms.blk_recipient(c, 340, H - 150, t, (F0, F1))
    c.setFont(F1, 18)
    c.drawString(55, H - 268, title or t["title"])
    c.setFont(F0, 9.5)
    rows = [(t["no"], number or ms.NUMBER), (t["date"], t["issued"]), (t["due"], t["due_d"]), (t["cust"], "K-20418")]
    rows += list(meta_extra)
    for i, (k, v) in enumerate(rows):
        c.drawString(55, H - 286 - 13 * i, f"{k}:")
        c.drawString(175, H - 286 - 13 * i, v)
    return H - 286 - 13 * len(rows) - 14


def table(c, t, items, y, fmt=chf):
    x, w = 55, 485
    c.setFont(F1, 9)
    for cx, s in [(x, t["desc"]), (x + w * 0.56, t["qty"]), (x + w * 0.70, t["price"]), (x + w * 0.84, t["amt"])]:
        c.drawString(cx, y - 10, s)
    c.setLineWidth(0.6)
    c.line(x, y - 14, x + w, y - 14)
    c.setFont(F0, 9.5)
    yy = y - 30
    for name, q, p, _ in items:
        c.drawString(x, yy, name)
        c.drawRightString(x + w * 0.66, yy, str(q))
        c.drawRightString(x + w * 0.80, yy, fmt(p))
        c.drawRightString(x + w, yy, fmt(p * q))
        yy -= 17
    return yy - 6


def totals(c, lines, y, x=300, w=240):
    """lines: (label, amount text, bold)."""
    for label, amt, bold in lines:
        if label == "-":
            c.setLineWidth(0.6)
            c.line(x, y + 4, x + w, y + 4)
            y -= 6
            continue
        c.setFont(F1 if bold else F0, 10.5 if bold else 9.5)
        c.drawString(x, y, label)
        c.drawRightString(x + w, y, amt)
        y -= 16
    return y - 8


def foot(c, t, y, notes=()):
    ms.blk_bank(c, 55, y, t, (F0, F1), ms.IBAN)
    c.setFont(F0, 9.5)
    for i, s in enumerate([t["thanks"], *notes]):
        c.drawString(55, y - 80 - 14 * i, s)
    c.setFont(F0, 8)
    c.drawString(55, 40, f"{ms.ISSUER['name']} · {ms.ISSUER['street']} {ms.ISSUER['house']} · {ms.ISSUER['zip']} "
                         f"{ms.ISSUER['city']} · {ms.UID} {t['uid_suffix']}")


def one_page(t, items, lines, title=None, number=None, notes=(), meta_extra=(), fmt=chf) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setFillColor(INK)
    y = head(c, t, title, number, meta_extra)
    y = table(c, t, items, y, fmt)
    y = totals(c, lines, y)
    foot(c, t, min(y, 250), notes)
    c.showPage()
    c.save()
    return buf.getvalue()


def two_pages(t, items, lines) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setFillColor(INK)
    first, rest = items[:12], items[12:]
    y = head(c, t)
    y = table(c, t, first, y)
    carry = line_sum(first)
    c.setFont(F1, 9.5)
    c.drawString(300, y, "Übertrag")
    c.drawRightString(540, y, chf(carry))
    c.setFont(F0, 8)
    c.drawRightString(540, 40, "Seite 1/2")
    c.showPage()
    c.setFillColor(INK)
    c.setFont(F0, 9.5)
    c.drawString(55, H - 60, f"{t['title']} {ms.NUMBER} · {ms.ISSUER['name']}")
    c.setFont(F1, 9.5)
    c.drawString(300, H - 90, "Übertrag")
    c.drawRightString(540, H - 90, chf(carry))
    y = table(c, t, rest, H - 100)
    y = totals(c, lines, y)
    foot(c, t, min(y, 250))
    c.setFont(F0, 8)
    c.drawRightString(540, 28, "Seite 2/2")
    c.showPage()
    c.save()
    return buf.getvalue()


def stamp(img: Image.Image, dpi: int, text: str) -> Image.Image:
    """Receipt stamp: a rotated box with its own date, over the header (as an AP clerk stamps on arrival)."""
    s = dpi / 72
    layer = Image.new("L", (int(220 * s), int(60 * s)), 0)
    d = ImageDraw.Draw(layer)
    try:
        font = ImageFont.truetype("arialbd.ttf", int(17 * s))
    except OSError:
        font = ImageFont.load_default()
    d.rectangle([2, 2, layer.width - 3, layer.height - 3], outline=255, width=int(2.2 * s))
    for i, line in enumerate(text.split("\n")):
        d.text((10 * s, (6 + 22 * i) * s), line, fill=255, font=font)
    layer = layer.rotate(12, expand=True)
    ink = Image.new("RGB", layer.size, (170, 40, 60))
    img = img.convert("RGB")
    img.paste(ink, (int(330 * s), int(70 * s)), layer.point(lambda v: int(v * 0.8)))
    return img


# ------------------------------------------------------------------ the patterns
def pct(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


def build():
    out = []
    L = ms.L

    def add(doc_id, lang, cap, label, pdf, sub, total, want=None, **kw):
        out.append(dict(id=doc_id, lang=lang, cap=cap, label=label, pdf=pdf, sub=sub, total=total, want=want, **kw))

    # 1. discount, then a net subtotal after the discount
    t = L["de"]
    it = items_for("de")
    s0 = line_sum(it)
    disc = money(s0 * Decimal("0.05"))
    net = s0 - disc
    vat = money(net * R81)
    add("rw-discount-net", "de", "digital", "German · discount 5 %, net after discount printed",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("Rabatt 5 %", "-" + chf(disc), False),
                         ("Total netto", chf(net), False), ("MWST 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Total CHF", chf(net + vat), True)]), net, net + vat)

    # 2. discount with only the gross subtotal printed
    t = L["fr"]
    it = items_for("fr")
    s0 = line_sum(it)
    disc = money(s0 * Decimal("0.03"))
    vat = money((s0 - disc) * R81)
    add("rw-discount-gross", "fr", "scan", "French · remise 3 %, only the gross subtotal printed",
        one_page(t, it, [("Sous-total", chf(s0), False), ("Remise 3 %", "-" + chf(disc), False),
                         ("TVA 8.1 %", chf(vat), False), ("-", "", 0), ("Total CHF", chf(s0 - disc + vat), True)]),
        s0, s0 - disc + vat)

    # 3. SAP style trailing minus
    t = L["en"]
    it = items_for("en")
    s0 = line_sum(it)
    disc = money(s0 * Decimal("0.10"))
    vat = money((s0 - disc) * R81)
    add("rw-discount-sap", "en", "scan", "English · discount 10 % written '296.30-' (SAP style)",
        one_page(t, it, [("Subtotal", chf(s0), False), ("Discount 10 %", chf(disc) + "-", False),
                         ("VAT 8.1 %", chf(vat), False), ("-", "", 0), ("Total CHF", chf(s0 - disc + vat), True)]),
        s0, s0 - disc + vat)

    # 4. negative line in the item table
    t = L["it"]
    it = items_for("it", [("Sconto fedeltà", 1, Decimal("-100.00"), R81)])
    s0 = line_sum(it)
    vat = money(s0 * R81)
    add("rw-line-discount", "it", "photo", "Italian · loyalty discount as a negative item line",
        one_page(t, it, [("Subtotale", chf(s0), False), ("IVA 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Totale CHF", chf(s0 + vat), True)], fmt=lambda v: ("-" + chf(-v)) if v < 0 else chf(v)),
        s0, s0 + vat)

    # 5. shipping between subtotal and VAT
    t = L["de"]
    it = items_for("de")
    s0 = line_sum(it)
    ship = Decimal("45.00")
    vat = money((s0 + ship) * R81)
    add("rw-shipping", "de", "fax", "German · shipping charge before VAT",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("Versandkosten", chf(ship), False),
                         ("MWST 8.1 %", chf(vat), False), ("-", "", 0), ("Total CHF", chf(s0 + ship + vat), True)]),
        s0, s0 + ship + vat)

    # 6 / 7. CHF rounding to 5 Rappen, with and without a printed rounding line
    def rounding_case(target):
        extra_p = Decimal("0.05")
        while True:
            it = items_for("de", [("Kleinmaterial", 1, Decimal("12.00") + extra_p, R81)])
            s0 = line_sum(it)
            vat = money(s0 * R81)
            raw = s0 + vat
            r = (raw * 20).quantize(Decimal("1"), rounding="ROUND_HALF_UP") / 20
            if abs(raw - r) == target:
                return it, s0, vat, raw, r
            extra_p += Decimal("0.05")

    it, s0, vat, raw, r = rounding_case(Decimal("0.02"))
    t = L["de"]
    add("rw-rounding", "de", "digital", "German · rounding line to 5 Rappen",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("MWST 8.1 %", chf(vat), False),
                         ("Rundungsdifferenz", ("-" if r < raw else "") + chf(abs(r - raw)), False), ("-", "", 0),
                         ("Total CHF", chf(r), True)]), s0, r)
    t = L["fr"]
    it, s0, vat, raw, r = rounding_case(Decimal("0.02"))
    it = [({"Kleinmaterial": "Petit matériel"}.get(d, d), q, p, rr) for d, q, p, rr in items_for("fr", it[4:])]
    add("rw-rounding-implicit", "fr", "scan", "French · total rounded to 5 Rappen, no rounding line",
        one_page(t, it, [("Sous-total", chf(s0), False), ("TVA 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Total CHF", chf(r), True)]), s0, r)

    # 8. two VAT rates
    t = L["de"]
    it = items_for("de", [("Fachbücher Heizungstechnik", 2, Decimal("89.00"), R26)])
    b81 = sum(q * p for _, q, p, rr in it if rr == R81)
    b26 = sum(q * p for _, q, p, rr in it if rr == R26)
    v81, v26 = money(b81 * R81), money(b26 * R26)
    s0 = b81 + b26
    add("rw-two-rates", "de", "scan", "German · two VAT rates with a VAT table",
        one_page(t, it, [("Zwischensumme", chf(s0), False), (f"MWST 8.1 % auf {chf(b81)}", chf(v81), False),
                         (f"MWST 2.6 % auf {chf(b26)}", chf(v26), False), ("-", "", 0),
                         ("Total CHF", chf(s0 + v81 + v26), True)]), s0, s0 + v81 + v26)

    # 9. VAT included (retail)
    t = L["de"]
    it = items_for("de")
    s0 = line_sum(it)
    vat = money(s0 * R81)
    gross_items = [(d, q, money(p * (1 + R81)), r) for d, q, p, r in it]
    g = sum(q * p for _, q, p, _ in gross_items)
    vat = g - money(g / (1 + R81))
    net = g - vat
    add("rw-vat-included", "de", "photo", "German · prices include VAT, VAT and its base printed below the total",
        one_page(t, gross_items, [("Total inkl. MWST CHF", chf(g), True), ("-", "", 0),
                                  (f"Darin enthalten: MWST 8.1 % auf {chf(net)}", chf(vat), False)]), net, g)

    # 10. deposit already paid
    t = L["en"]
    it = items_for("en")
    s0 = line_sum(it)
    vat = money(s0 * R81)
    dep = Decimal("1000.00")
    add("rw-deposit", "en", "digital", "English · deposit already paid, amount due printed",
        one_page(t, it, [("Subtotal", chf(s0), False), ("VAT 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Invoice total CHF", chf(s0 + vat), True), ("Deposit received 12.07.2026", "-" + chf(dep), False),
                         ("Amount due CHF", chf(s0 + vat - dep), True)]), s0, s0 + vat)

    # 11. Skonto offered, not deducted
    t = L["de"]
    it = items_for("de")
    s0 = line_sum(it)
    vat = money(s0 * R81)
    sk = money((s0 + vat) * Decimal("0.02"))
    add("rw-skonto", "de", "scan", "German · 2 % Skonto offered in the terms",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("MWST 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Total CHF", chf(s0 + vat), True)],
                 notes=(f"Zahlbar innert 30 Tagen netto, innert 10 Tagen abzüglich 2 % Skonto (CHF {chf(sk)}).",)),
        s0, s0 + vat)

    # 12. credit note
    t = L["de"]
    it = [("Gutschrift Rücksendung Umwälzpumpe", 1, Decimal("385.00"), R81)]
    s0 = line_sum(it)
    vat = money(s0 * R81)
    add("rw-credit-note", "de", "digital", "German · credit note (Gutschrift) for a returned part",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("MWST 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Gutschrift total CHF", chf(s0 + vat), True)], title="Gutschrift", number="G-00057",
                 notes=("Der Betrag wird Ihnen gutgeschrieben und mit der nächsten Rechnung verrechnet.",)),
        s0, s0 + vat, want=dict(decide=["review", "not_pay"], route=["review", "model", "evidence"],
                                disposition=["not_pay"], reason="a credit note is booked, never paid out"),
        number="G-00057")

    # 13. Swiss number formats
    t = L["fr"]
    it = items_for("fr")
    s0 = line_sum(it)
    vat = money(s0 * R81)

    def swiss(v):
        q = f"{v:,.2f}".replace(",", "’")
        return q[:-3] + ".--" if q.endswith(".00") else q
    add("rw-swiss-format", "fr", "scan", "French · 'Fr. 3’203.--' style amounts, typographic apostrophes",
        one_page(t, it, [("Sous-total", "Fr. " + swiss(s0), False), ("TVA 8.1 %", "Fr. " + swiss(vat), False),
                         ("-", "", 0), ("Total à payer", "Fr. " + swiss(s0 + vat), True)], fmt=swiss), s0, s0 + vat)

    # 14. many numbers and dates
    t = L["en"]
    it = items_for("en")
    s0 = line_sum(it)
    vat = money(s0 * R81)
    add("rw-many-ids", "en", "digital", "English · order, delivery note, contract numbers and dates printed",
        one_page(t, it, [("Subtotal", chf(s0), False), ("VAT 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Total CHF", chf(s0 + vat), True)],
                 meta_extra=[("Order no.", "PO-2026-7781"), ("Order date", "1 August 2026"),
                             ("Delivery note", "DN-55120"), ("Delivery date", "12 August 2026"),
                             ("Contract no.", "SV-0419")]), s0, s0 + vat)

    # 15. receipt stamp with its own date
    t = L["de"]
    it = items_for("de")
    s0 = line_sum(it)
    vat = money(s0 * R81)
    add("rw-stamp", "de", "scan+stamp", "German · receipt stamp 'EINGANG 19. AUG. 2026' over the header",
        one_page(t, it, [("Zwischensumme", chf(s0), False), ("MWST 8.1 %", chf(vat), False), ("-", "", 0),
                         ("Total CHF", chf(s0 + vat), True)]), s0, s0 + vat)

    # 16. two pages with a carried-forward subtotal
    t = L["de"]
    extra = [(f"Ventil DN{15 + 5 * i} Ersatz", 1, Decimal("42.50") + i, R81) for i in range(14)]
    it = items_for("de", extra)
    s0 = line_sum(it)
    vat = money(s0 * R81)
    add("rw-multipage", "de", "digital", "German · two pages, 'Übertrag', totals on page 2",
        two_pages(t, it, [("Zwischensumme", chf(s0), False), ("MWST 8.1 %", chf(vat), False), ("-", "", 0),
                          ("Total CHF", chf(s0 + vat), True)]), s0, s0 + vat)
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms.UPLOADS.mkdir(parents=True, exist_ok=True)
    ms.D = ms.facts()
    expected = {}
    for i, v in enumerate(build()):
        dest = OUT / f"{v['id']}.pdf"
        pdf, cap = v["pdf"], v["cap"]
        if cap == "digital":
            dest.write_bytes(pdf)
        elif cap == "scan":
            ms.scan(pdf, dest, 0.9, seed=100 + i)
        elif cap == "scan+stamp":
            img = stamp(ms._raster(pdf, 200), 200, "EINGANG\n19. AUG. 2026")
            tmp = io.BytesIO()
            img.save(tmp, "PDF", resolution=200)
            ms.scan(tmp.getvalue(), dest, 0.9, seed=100 + i)
        elif cap == "fax":
            ms.fax(pdf, dest, seed=100 + i)
        else:
            ms.photo(pdf, dest, seed=100 + i, angle=[3.0, -3.5][i % 2])
        ms._raster(dest.read_bytes(), 110).save(OUT / f"{v['id']}.png")
        shutil.copy(dest, ms.UPLOADS / dest.name)
        ext = ms.expected_for(ms.IBAN, ms.D)
        ext.update(subtotal=float(v["sub"]), total=float(v["total"]), number=v.get("number", ms.NUMBER))
        want = v["want"] or dict(decide=["pay"], route=["pay"], disposition=["pay"],
                                 reason="known vendor, master IBAN, amounts add up once the pattern is read right")
        expected[v["id"]] = dict(**want, label=v["label"], extraction=ext)
        print(f"{dest.name:28} {v['label']}  subtotal {v['sub']}  total {v['total']}")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
