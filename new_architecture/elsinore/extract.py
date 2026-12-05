"""Stage 2 - Structured extraction.

  OCR/native text --(Apertus 70B, schema-constrained, verbatim spans)--> LLMSpans
  QR-bill payload --(deterministic parser)-------------------------------> QRBill
                         |
                         v  fusion (per-field source priority) + deterministic normalisation
                         v  consensus snapping: every string is re-anchored to the most frequent
                            near-identical substring actually present in the document, so the LLM
                            cannot "fix" intentional typos and single OCR glitches are outvoted
                     InvoiceExtraction (submission schema) + audit side-channel (VAT, lines, recipient...)
"""
from __future__ import annotations

import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from rapidfuzz import fuzz

from . import apertus, config, ingest, qrbill, taxid
from .models import InvoiceExtraction, LLMSpans
from .normalize import (amounts_in, clean_iban, clean_uid, country_code, currency_code, iban_length_ok, iban_valid,
                        norm_ws, parse_amount, parse_date, repair_amount, signed_amount, adjustment_kind, squash, terms_days,
                        uid_valid, UID_RE)

SYSTEM = """You are a meticulous Swiss accounts-payable clerk doing data entry from an invoice that was \
OCR'd from a scan or phone photo. The invoice is addressed to Elsinore Research AG (the customer); \
the issuer/vendor is the company that sends the invoice and receives the payment.

Rules:
- Copy every value CHARACTER-FOR-CHARACTER from the text. Never correct spelling, never translate, never \
reformat numbers or dates. Vendor names may contain deliberate typos - keep them exactly as printed, \
including the full legal form (AG, SA, GmbH, Sagl, Sàrl, S.p.A., Ltd, B.V. ...).
- Use null when a field is not printed in the document. Never compute, infer or invent a value \
(do not derive a due date from a payment term, do not compute totals).
- The issuer is NEVER Elsinore Research AG. Austrasse 39, 4052 Basel is Elsinore's (the customer's) address \
and must never be returned as issuer address. Take the issuer address from the letterhead, sender line or footer.
- Return values without their labels (the number after "Invoice no.", not the label itself).

Field guidance:
- invoice_number: the number of THIS invoice (Rechnung Nr., Facture N°, Fattura n., Invoice #, Factuur nr.). \
Not an order, customer, delivery or reference number.
- issue_date: the invoice date (Datum, Rechnungsdatum, Date de facturation, Data fattura, Date of issue, \
Invoice date). Not the service, delivery, order or period date.
- due_date: only an explicitly printed due date (Fällig am, Zahlbar bis, Échéance, Scadenza, Due date).
- subtotal: the amount next to the net-total label (Zwischentotal, Total netto, Total HT, Imponibile, \
Subtotale, Subtotal, Total before VAT, Netto). If a VAT table shows a different base amount, still take the \
amount printed next to the subtotal label. If a discount or shipping line sits between two net amounts, take \
the net amount just above the VAT lines (the amount VAT is charged on).
- total: the gross amount to pay (Total, Gesamtbetrag, Total TTC, Totale, Invoice total, Amount due). If a \
deposit already paid is deducted after the invoice total, total is still the invoice total and the remainder \
goes in amount_due.
- vat_amounts: the VAT amount of each rate in the VAT summary (not per-line VAT, not rates).
- adjustments: every other amount line of the totals block, label and amount with its sign: discount or rebate \
(Rabatt, Remise, Sconto, Discount), shipping or fees (Versand, Frais de port, Spese), rounding (Rundung, \
Arrondi), deposit already paid (Anzahlung, Acompte, Acconto). A discount line is NEVER a VAT amount, even when \
it shows a percentage. Early-payment terms (Skonto, escompte) are not deducted: leave them out.
- payment_reference: only a structured payment reference - 27 digits (QR reference, often in groups) or a \
creditor reference starting with RF. Otherwise null.
- issuer_street holds only the street name; the house number goes in issuer_house_number."""

SPAN_SCHEMA = apertus.strict_schema(LLMSpans)
SPAN_SCHEMA["properties"]["line_item_totals"]["maxItems"] = 30


def doc_text(rec: dict, max_chars: int = 16000) -> str:
    parts = []
    for p in rec["pages"]:
        parts.append(f"=== Page {p['page'] + 1} ({p['source']}) ===\n{p['text']}")
    for p in rec["pages"]:
        if p.get("text2"):
            parts.append(f"=== Page {p['page'] + 1} (second OCR engine - use it where the first OCR is garbled) ===\n"
                         f"{p['text2']}")
    for p in rec["pages"]:
        if p.get("text3"):
            parts.append(f"=== Page {p['page'] + 1} (zoomed header/footer re-read - small print) ===\n{p['text3']}")
    return "\n\n".join(parts)[:max_chars]


def all_text(rec: dict) -> str:
    return "\n".join([p["text"] for p in rec["pages"]] + [p["text2"] for p in rec["pages"] if p.get("text2")]
                     + [p["text3"] for p in rec["pages"] if p.get("text3")])


def primary_text(rec: dict) -> str:
    return "\n".join(p["text"] for p in rec["pages"])


def llm_spans(rec: dict) -> dict:
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "Invoice text:\n\n" + doc_text(rec) +
             "\n\nReturn the fields as JSON (verbatim spans)."}]
    try:
        return apertus.chat_json(msgs, SPAN_SCHEMA, model=config.MODEL_EXTRACT, max_tokens=1200)
    except Exception as e:  # never lose a document: fall back to QR + regex only
        return {"_error": repr(e)}


# ------------------------------------------------------------------ consensus snapping
def _windows(text: str, n_tokens: int):
    for line in text.splitlines():
        toks = line.split()
        for n in {max(1, n_tokens - 1), n_tokens, n_tokens + 1}:
            for i in range(0, max(0, len(toks) - n) + 1):
                yield " ".join(toks[i:i + n])


def snap(value: str | None, text: str, min_score: float = 88.0) -> tuple[str | None, str]:
    """Re-anchor an LLM span to the document text.

    * value occurs verbatim            -> kept (typos as printed survive)
    * otherwise                        -> the most similar same-length substring (ties: most frequent),
                                          which undoes LLM "corrections" and normalisations
    * nothing similar                  -> kept, flagged 'unverified' (audit feature)"""
    if not value:
        return value, "none"
    v = norm_ws(value)
    flat = re.sub(r"\s+", " ", text)
    if v in flat:
        return v, "exact"
    n = len(v.split())
    cands: Counter = Counter()
    best_sim: dict = {}
    for w in _windows(text, n):
        w = w.strip(" ,;:·")
        if not w:
            continue
        s = fuzz.ratio(v, w)
        if s >= min_score:
            cands[w] += 1
            best_sim[w] = max(best_sim.get(w, 0), s)
    if not cands:
        return v, "unverified"
    top = max(cands, key=lambda w: (best_sim[w], cands[w]))
    return top, "snapped"


def _clean_number(s: str | None) -> str | None:
    if not s:
        return None
    s = norm_ws(s)
    s = re.sub(r"(?i)^(rechnung|facture|fattura|invoice|factuur|fatura|factura|lasku|nr\.?|no\.?|n°|n\.|"
               r"nummer|numéro|numero|#|:)\s*", "", s)
    s = re.sub(r"(?i)^(nr\.?|no\.?|n°|n\.|:)\s*", "", s)
    return s.strip(" :") or None


def _number_from_qr(msg: str | None) -> str | None:
    if not msg:
        return None
    m = re.search(r"(?i)(?:rechnung|facture|fattura|invoice|factuur|fatura|factura|lasku|nr\.?|no\.?)\s*[:#]?\s*(\S+)",
                  msg)
    return m.group(1) if m else None


_UNUSUAL = re.compile(
    r"(?i)\b(neue[sn]?\s+(bank|konto|kontoverbindung|iban)|geänderte|änderung der bank|nouveau compte|nouvel(le)? iban|"
    r"nouvelles coordonnées|nuovo (conto|iban)|nuove coordinate|new (bank|account|iban)|changed (bank|account)|"
    r"updated (bank|account)|dringend|urgent[e]?|urgently|sofort|immediately|immédiatement|subito|"
    r"third[- ]party|treuhand|escrow|bitcoin|crypto|gift card)\b")


_NUM_FMT = re.compile(r"\d{4}/\d{4}|\d{5}|\d{4}-\d{4}")
_NUM_LBL = re.compile(r"(?i)(rechnung|facture|fattura|invoice|factuur|fatura|factura|lasku|n°\s?documento|"
                      r"numero documento|documento n|beleg-?nr|belegnummer|document no|n°\s?document|n°\s?de facture|"
                      r"rechnungsnummer|numéro de facture|numero fattura)"
                      r"[^\n\d]{0,25}?(\d{4}/\d{4}|\d{4}-\d{4}|\d{5})(?!\d)")
_SUBTOTAL_LBL = (r"zwischentotal|zwischensumme|total netto|nettobetrag|nettosumme|summe netto|total ht|total hors|"
                 r"sous-total|montant net|montant ht|imponibile|totale imponibile|subtotale|totale netto|importo netto|"
                 r"totale escl|subtotal|total before vat|net total|net amount|total net|netto|total excl|"
                 r"total exkl|totaal excl|subtotaal")
_TOTAL_LBL = (r"total à payer|totale da pagare|gesamtbetrag|rechnungsbetrag|total ttc|importo totale|"
              r"invoice total|amount due|total due|totale fattura|total chf|total eur")


_IBAN_CC = {"CH", "LI", "DE", "AT", "FR", "MC", "BE", "LU", "NL", "IT", "SM", "IE", "ES", "PT", "FI", "MT", "GR"}


def _amount_on_vat_row(v: float, text: str) -> bool:
    """True if every line printing `v` also prints a percentage (VAT-table base, not the subtotal line)."""
    rows = [l for l in text.splitlines() if any(abs(a - v) < 0.005 for a in amounts_in(l))]
    return bool(rows) and all("%" in l for l in rows)


_ANY_TOTAL = re.compile(r"(?i)total|totale|gesamt|rechnungsbetrag|montant|importo|amount due|à payer|da pagare|"
                        r"zu zahlen|endbetrag|totaal|te betalen")
_SUBTOTAL_RE = re.compile(r"(?i)zwischen|netto|net\b|imponibile|subtot|sous-total|\bht\b|hors|excl|escl|before|"
                          r"exkl|ohne mwst|o\. mwst|senza iva|esclusa")


def _amount_on_total_line(v: float, text: str) -> bool:
    for l in text.splitlines():
        if _ANY_TOTAL.search(l) and not _SUBTOTAL_RE.search(l) and any(abs(a - v) < 0.005 for a in amounts_in(l)):
            return True
    return False


def _labelled_amount(text: str, labels: str) -> float | None:
    for line in text.splitlines():
        if re.search(rf"(?i)({labels})", line):
            a = amounts_in(line)
            if a:
                return a[-1]
    return None


_DATE_PAT = r"(\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}|\d{1,2}(?:er)?\.?\s+[A-Za-zÀ-ÿ]{3,10}\.?\s+\d{4})"
_ISSUE_LBL = (r"rechnungsdatum|datum der rechnung|date de facturation|date de (?:la )?facture|date d'émission|"
              r"data emissione|data (?:della )?fattura|data documento|date of issue|invoice date|issue date|"
              r"factuurdatum|data da fatura|data de emissão|fecha de (?:la )?factura|laskun päivämäärä|"
              r"(?<![a-zà-ÿ ])datum|(?<![a-zà-ÿ ])date(?! d['e]\s?(?:échéance|livraison|commande|prestation))|"
              r"(?<![a-zà-ÿ ])data(?! (?:prestazione|di scadenza|consegna|ordine))")
_DUE_LBL = (r"fällig(?:keit)?(?: am)?|zahlbar bis|zahlungsfrist bis|date d'échéance|échéance|à payer jusqu'au|"
            r"data di scadenza|data di [a-z]{1,9}|scadenza|da pagare entro|due date|due on|payable by|pay by|payment due|"
            r"vervaldatum|data de vencimento|vencimento|fecha de vencimiento|eräpäivä")
_SERVICE_CTX = re.compile(r"(?i)(prestazione|leistung|lieferung|livraison|delivery|supply|consegna|ordine|order|"
                          r"bestell|commande|auftrag|periode|period|période|periodo)[^\n]{0,25}$")


def _labelled_date(text: str, labels: str):
    c = Counter()
    for m in re.finditer(rf"(?i)(?:{labels})\s*[:.]?\s*{_DATE_PAT}", text):
        d = parse_date(m.group(m.lastindex))
        if d:
            c[d] += 1
    return c.most_common(1)[0][0] if c else None


def _date_is_service(span: str | None, text: str) -> bool:
    if not span:
        return False
    i = text.find(span)
    return i > 0 and bool(_SERVICE_CTX.search(text[max(0, i - 40):i]))


_L_DUE = re.compile(r"(?i)échéance|echeance|scadenza|fällig|due|zahlbar bis|vervaldatum|vencimento|eräpäivä|"
                    r"pagabile entro|payable (?:by|until)|payable jusqu|à payer|zahlbar innert")
_L_SERVICE = re.compile(r"(?i)prestation|prestazione|leistung|lieferung|livraison|delivery|supply|consegna|"
                        r"ordine|order|bestell|commande|auftrag|period|période|periodo")
_L_ISSUE = re.compile(r"(?i)émission|emission|emissione|facturation|rechnungsdatum|issue|invoice date|fattura|"
                      r"data (?:del )?documento|belegdatum|document date|date du document|dokumentdatum|"
                      r"factuurdatum|^\s*(datum|date|data)\s*:?\s*$")


def _xov(a: dict, b: dict) -> float:
    return max(0.0, min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])) / max(1.0, min(a["x1"] - a["x0"], b["x1"] - b["x0"]))


def layout_dates(rec: dict) -> dict:
    """Read 'label above value' tables and stacked labels ('DATA' / 11 maggio 2025 / 'EMISSIONE') from OCR
    word geometry: for every stand-alone date, look at the boxes directly above / below it."""
    found: dict[str, Counter] = {"issue": Counter(), "due": Counter(), "service": Counter()}
    for p in rec["pages"]:
        if p["source"] != "ocr":
            continue
        L = p["lines"]
        for i, ln in enumerate(L):
            for w in ln.get("words", []):
                t = w["text"].strip(" :")
                d = parse_date(t)
                if not d or len(t) > 22 or not re.match(r"^\d", t):
                    continue
                above = [x["text"] for x in (L[i - 1]["words"] if i > 0 else []) if _xov(x, w) > 0.3]
                below = [x["text"] for x in (L[i + 1]["words"] if i + 1 < len(L) else []) if _xov(x, w) > 0.3]
                a, b = " ".join(above), " ".join(below)
                # key-value column: label boxes left of the value, possibly split over the lines around it
                left = [x for j in (i - 1, i, i + 1) if 0 <= j < len(L) for x in L[j]["words"]
                        if x["x1"] <= w["x0"] + 2 and w["x0"] - x["x1"] < 320 and not parse_date(x["text"])
                        and abs((x["y0"] + x["y1"]) / 2 - (w["y0"] + w["y1"]) / 2) < 2.2 * (w["y1"] - w["y0"])]
                lf = " ".join(x["text"] for x in sorted(left, key=lambda x: (x["y0"], x["x0"])))
                for lab in (a, lf, f"{a} {b}"):
                    if not lab.strip():
                        continue
                    if _L_DUE.search(lab):
                        found["due"][d] += 1
                        break
                    if _L_SERVICE.search(lab):
                        found["service"][d] += 1
                        break
                    if _L_ISSUE.search(lab):
                        found["issue"][d] += 1
                        break
    out = {k: (c.most_common(1)[0][0] if c else None) for k, c in found.items() if k != "service"}
    out["service"] = set(found["service"])
    return out


def _labelled_number(text: str) -> str | None:
    c = Counter(m.group(2) for m in _NUM_LBL.finditer(text))
    return c.most_common(1)[0][0] if c else None


def _rf_ok(r: str) -> bool:
    """ISO 11649 creditor reference checksum."""
    t = r[4:] + r[:4]
    try:
        return int("".join(str(int(ch, 36)) for ch in t)) % 97 == 1
    except ValueError:
        return False


def _valid_ref(r: str | None) -> str | None:
    if not r:
        return None
    r = re.sub(r"\s+", "", r).upper()
    if re.fullmatch(r"RF\d{2}[A-Z0-9]{1,21}", r) or re.fullmatch(r"\d{27}", r):
        return r
    return None


def _best_ref(llm_ref: str | None, text: str) -> str | None:
    """Prefer a checksum-valid RF reference; OCR often splits or truncates the 4-char groups."""
    cands = []
    v = _valid_ref(llm_ref)
    if v:
        cands.append(v)
    lines = text.upper().splitlines()
    for li, line in enumerate(lines):
        for m in re.finditer(r"\bRF\s?\d{2}(?:\s[A-Z0-9]{1,4}\b)*", line):
            base = re.sub(r"\s+", "", m.group(0))
            # the reference often wraps: continuation groups sit on the next line(s)
            cont = [t for l2 in lines[li + 1:li + 3] for t in l2.split() if re.fullmatch(r"[A-Z0-9]{1,4}", t)]
            cont = cont[:8]
            prefix = [base] + [base + "".join(cont[:j]) for j in range(1, len(cont) + 1)]
            ok = [t for t in prefix if 5 <= len(t) <= 25 and _rf_ok(t)]
            if not ok:
                trials = [base + "".join(cont[i:j]) for i in range(1, len(cont)) for j in range(i + 1, len(cont) + 1)]
                ok = [t for t in trials if 5 <= len(t) <= 25 and _rf_ok(t)]
            if ok:  # base if valid, else the shortest valid continuation (long strings pass mod-97 by chance)
                cands.append(min(ok, key=len))
            else:
                g = base
                for k in range(len(g), 5, -1):  # longest checksum-valid prefix
                    if _rf_ok(g[:k]):
                        cands.append(g[:k])
                        break
    good = [c for c in cands if c.startswith("RF") and _rf_ok(c)]
    if good:
        return Counter(good).most_common(1)[0][0]
    return v


def _is_buyer_addr(street, zip_=None, city=None) -> bool:
    s = squash(street)
    return bool(s) and s.startswith(squash(config.BUYER_STREET))


_LEGAL = r"(AG|SA|GmbH|Sagl|Sàrl|S\.à r\.l\.|S\.p\.A\.|S\.r\.l\.s?\.?|S\.n\.c\.|S\.a\.s\.|Ltd\.?|DAC|B\.?V\.?|N\.?V\.?|" \
         r"e\.K\.|KG|& Co\. KG|Oy|SNC|SAS|SASU|S\.A\.|Lda\.?|Unipessoal Lda\.|Srl|SpA|SE|Inc\.)"


def fix_l_I(s: str | None) -> str | None:
    """OCR reads lower-case l as capital I inside abbreviations: 'S.r.I.s.' 'S.à r.I.' 'de I'Industrie'."""
    if not s:
        return s
    s = re.sub(r"(?<=[.\s])I(?=\.)", "l", s)        # r.I.  S.r.I.s.
    s = re.sub(r"(?<=\br\.)L(?=\.)", "l", s)        # r.L.
    s = re.sub(r"(?<=\s)I(?=['’][A-ZÀ-Ÿa-z])", "l", s)  # de I'Industrie
    s = re.sub(r"S\.àr\.l\.", "S.à r.l.", s)
    s = re.sub(r"(?<=['’])l(?=[bcdfghjkmnpqrstvwxz])", "I", s)  # l'lndustrie
    return s


_CANON_LEGAL = ["S.à r.l.", "S.r.l.s.", "S.r.l.", "S.p.A.", "S.n.c.", "S.a.s.", "S.A.", "Sàrl", "Sagl", "GmbH",
                "AG", "SA", "e.K.", "B.V.", "N.V.", "Lda.", "Unipessoal Lda.", "Ltd", "DAC", "Oy", "SASU", "SAS",
                "SNC", "KG", "& Co. KG", "BV", "NV",
                # valid spellings that must never be rewritten
                "SRL", "Srl", "SpA", "SPA", "S.P.A.", "SARL", "S.A.R.L.", "Sarl", "SPRL", "BVBA", "SL", "S.L.",
                "S.L.U.", "SLU", "Ltd.", "Limited", "PLC", "plc", "LLC", "Inc.", "SE", "OHG", "OG", "e.V.", "AB",
                "ApS", "A/S", "AS", "Oyj", "Lda", "Unipessoal Lda", "EURL", "SCS", "SCA", "SAS.", "S.A.S.", "Sàrl.",
                "Sagl.", "AG.", "SA.", "GmbH.", "KGaA", "GbR", "UG", "eG", "Ltda.", "S.C.", "SC"]


def _legal_key(s: str) -> str:
    return re.sub(r"[\s.]", "", s).replace("1", "l").replace("I", "l").replace("|", "l").lower()


def canon_legal(name: str | None) -> str | None:
    """'Placement Schiltz S.à rl.' / 'S.à r.1l.' -> 'S.à r.l.' when the suffix differs only by OCR noise."""
    if not name:
        return name
    from rapidfuzz.distance import Levenshtein
    toks = name.split()
    for k in (1, 2, 3):  # a suffix that is already a valid legal form is never touched
        if len(toks) > k and " ".join(toks[-k:]) in _CANON_LEGAL:
            return name
    for k in (3, 2, 1):
        if len(toks) <= k:
            continue
        tail = " ".join(toks[-k:])
        same = [c for c in _CANON_LEGAL if _legal_key(c) == _legal_key(tail)]
        if same:
            best = min(same, key=lambda c: Levenshtein.distance(c, tail))
            return " ".join(toks[:-k] + [best])
    return name


def house_after_street(street: str | None, text: str) -> str | None:
    if not street:
        return None
    c = Counter(m.group(1) for m in re.finditer(rf"{re.escape(street)}\s*,?\s+(\d{{1,4}}[a-zA-Z]?)\b", text))
    return c.most_common(1)[0][0] if c else None


def prefer_accented(v: str | None, rec_primary: str) -> str | None:
    """LLMs and Tesseract drop diacritics ('Guimaraes'); prefer the accented spelling the primary OCR shows."""
    if not v or not v.isascii():
        return v
    pat = re.compile(r"\b" + r"".join(f"[{re.escape(ch)}\u00C0-\u017F]" if ch.isalpha() else re.escape(ch)
                                       for ch in v) + r"\b", re.I)
    found = Counter(m.group(0) for m in pat.finditer(rec_primary) if not m.group(0).isascii())
    if found and found.most_common(1)[0][1] >= rec_primary.count(v):
        cand = found.most_common(1)[0][0]
        if _fold_eq(cand, v):
            return cand
    return v


def _fold_eq(a: str, b: str) -> bool:
    import unicodedata as _u
    f = lambda s: _u.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()  # noqa: E731
    return f(a) == f(b)


def strip_logo_prefix(name: str | None, text: str) -> str | None:
    """'IJ Industrieservice Jacoby S.à r.l.' -> drop a 1-3 letter logo monogram glued in front."""
    if not name:
        return name
    m = re.match(r"^([A-Z]{1,3})\s+(.+)$", name)
    if m and len(m.group(2)) > 6 and m.group(2) in text:
        return m.group(2)
    return name


_CANTONS = ("AG AI AR BE BL BS FR GE GL GR JU LU NE NW OW SG SH SO SZ TG TI UR VD VS ZG ZH").split()


def extend_canton(city: str | None, zip_: str | None, text: str) -> str | None:
    """'Ecublens' -> 'Ecublens VD' when the canton is printed after the town."""
    if not city or re.search(r"\s[A-Z]{2}$", city):
        return city
    pat = rf"{re.escape(zip_) + r'[ \t]+' if zip_ else ''}{re.escape(city)}[ \t]+({'|'.join(_CANTONS)})\b(?![ \t]*:)"
    c = Counter(m.group(1) for m in re.finditer(pat, text))
    return f"{city} {c.most_common(1)[0][0]}" if c else city


def amount_in_text(v: float | None, text: str) -> bool:
    if v is None:
        return False
    return any(abs(a - v) < 0.005 for a in amounts_in(text)) or any(abs(a - v) < 0.005 for a in
                                                                      amounts_in(text.replace(" ", "")))


def _extend_legal_form(name: str | None, text: str) -> str | None:
    """'Telecom Bianchi' -> 'Telecom Bianchi S.p.A.' when the full legal name is printed."""
    if not name or re.search(rf"\s{_LEGAL}$", name):
        return name
    c = Counter(m.group(0) for m in re.finditer(rf"{re.escape(name)}\s+{_LEGAL}(?=$|[\s,·|])", text, re.M))
    return c.most_common(1)[0][0] if c else name


def _address_after_name(name: str, text: str) -> dict:
    """Deterministic sender-block parser: '<name>' then '<street> <no>' then '<zip> <city>'."""
    lines = [l.strip() for l in text.splitlines()]
    for i, l in enumerate(lines):
        if squash(name) and squash(name) in squash(l):
            blk = lines[i + 1:i + 5]
            out = {}
            for b in blk:
                m = re.match(r"^([A-Za-zÀ-ÿ'.\- ]+?)\s*,?\s+(\d+\s?[a-zA-Z]?)$", b)
                if m and "issuer_street" not in out and not _is_buyer_addr(m.group(1), None, None):
                    out["issuer_street"], out["issuer_house_number"] = m.group(1), m.group(2)
                    continue
                m = re.match(r"^(?:[A-Z]{1,2}-)?(\d{4,5})\s+([A-Za-zÀ-ÿ'.\- ]+)$", b)
                if m and "issuer_street" in out and m.group(1) != config.BUYER_ZIP:
                    out["issuer_zip"], out["issuer_city"] = m.group(1), m.group(2).strip()
                    return out
    return {}


# ------------------------------------------------------------------ fusion
def fuse(rec: dict, spans: dict) -> dict:
    text = all_text(rec)
    qb = None
    for payload in rec.get("qr", []):
        qb = qrbill.parse(payload)
        if qb:
            break
    src: dict[str, str] = {}
    sp = {k: (norm_ws(v) if isinstance(v, str) else v) for k, v in spans.items()}

    def pick(field, qr_val, llm_val, snap_it=True):
        if qr_val not in (None, ""):
            src[field] = "qr"
            return qr_val
        if llm_val in (None, ""):
            src[field] = "none"
            return None
        if snap_it:
            v, how = snap(llm_val, text)
            src[field] = f"llm:{how}"
            return v
        src[field] = "llm"
        return llm_val

    c = qb.creditor if qb else None
    structured = bool(c and c.kind == "S")

    # --- issuer address: reject the buyer's own address (classic LLM confusion), then fall back
    if _is_buyer_addr(sp.get("issuer_street"), sp.get("issuer_zip"), sp.get("issuer_city")):
        for k in ("issuer_street", "issuer_house_number", "issuer_zip", "issuer_city"):
            sp[k] = None
        src["issuer.address.rejected"] = "buyer-address"
    if not c and not sp.get("issuer_zip") and sp.get("issuer_name"):
        sp.update({k: v for k, v in _address_after_name(sp["issuer_name"], text).items() if not sp.get(k)})

    name = pick("issuer.name", c.name if c else None, sp.get("issuer_name"))
    if src["issuer.name"].startswith("llm"):
        name = canon_legal(_extend_legal_form(strip_logo_prefix(fix_l_I(name), text), text))
        name = prefer_accented(name, primary_text(rec))
    street = pick("issuer.street", c.street if structured else None, sp.get("issuer_street"))
    house = pick("issuer.house_number", c.house_number if structured else None, sp.get("issuer_house_number"), False)
    if street and not house and not structured:  # "Via Milano 150" in one span
        m = re.match(r"^(.*\D)\s+(\d+\s?[a-zA-Z]?)$", street)
        if m:
            street, house = m.group(1).rstrip(" ,"), m.group(2)
    if street and not structured:
        street = prefer_accented(fix_l_I(street), primary_text(rec))
        if not house:
            house = house_after_street(street, text)
            if house:
                src["issuer.house_number"] = "regex"
    zip_ = pick("issuer.zip", c.zip if c else None, sp.get("issuer_zip"), False)
    city = pick("issuer.city", c.city if c else None, sp.get("issuer_city"))
    if city and not c:
        mz = re.fullmatch(r"(?:[A-Z]{1,2}-)?(\d{4,5}(?:-\d{3})?)\s+(\D.+)", city.strip())
        if mz:
            city = mz.group(2)
            if not zip_:
                zip_, src["issuer.zip"] = mz.group(1), "split-city"
        city = prefer_accented(extend_canton(city, zip_, text), primary_text(rec))
    if not zip_ and city:
        zc = Counter(m.group(1) for m in re.finditer(rf"(?<![\w.-])(?:[A-Z]{{1,2}}-)?(\d{{4,5}})[ \t]+{re.escape(city)}\b", text)
                     if m.group(1) != config.BUYER_ZIP)
        if zc:
            zip_, src["issuer.zip"] = zc.most_common(1)[0][0], "regex"
    country = (c.country if c else None) or country_code(sp.get("issuer_country"))
    if not country:
        ib = clean_iban(qb.iban if qb else sp.get("iban"))
        country = country_code(ib[:2]) if ib and ib[:2].isalpha() else None
    if country and country_code(country) is None:  # QR country outside the schema enum
        country = None
    src["issuer.country"] = "qr" if c and c.country else "llm/derived"

    # --- IBAN: QR is exact; printed IBAN kept for the QR-vs-print consistency audit
    printed_iban = clean_iban(sp.get("iban"))
    if printed_iban:
        # consensus over every IBAN-like token in the text (OCR noise is outvoted)
        toks = [clean_iban(m.group(0)) for m in re.finditer(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{1,4}){3,8}\b", text)]
        near = [t for t in toks if t and t[:2] == printed_iban[:2] and fuzz.ratio(t, printed_iban) >= 85
                and iban_length_ok(t)]
        if not near and printed_iban not in toks:
            # the LLM sometimes swaps the country prefix ("GR61 0161..." read as "CH91 0161..."):
            # take the printed token whose account part (after CCkk) is the same
            near = [t for t in toks if t and t[:2] != printed_iban[:2] and t[:2] in _IBAN_CC and iban_length_ok(t)
                    and len(t) == len(printed_iban) and fuzz.ratio(t[4:], printed_iban[4:]) >= 90]
            if near:
                src["iban.prefix_fix"] = f"{printed_iban} -> {near[0]}"
        if near:
            printed_iban = Counter(near).most_common(1)[0][0]
    if printed_iban and not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", printed_iban):
        src["iban.rejected"] = f"not IBAN-shaped: {printed_iban}"
        printed_iban = None
    if not printed_iban:
        toks = [clean_iban(m.group(0)) for m in re.finditer(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{1,4}){3,8}\b", text)]
        toks = [t for t in toks if t and iban_length_ok(t) and t[:2] in _IBAN_CC]
        if toks:
            printed_iban = Counter(toks).most_common(1)[0][0]
            src["iban.regex"] = printed_iban
    printed_iban_raw = printed_iban
    if printed_iban and iban_length_ok(printed_iban) is False:
        printed_iban = None  # truncated / garbled IBAN = not a usable IBAN (ground truth: null)
    iban = (qb.iban if qb and qb.iban else None) or printed_iban
    src["payment.iban"] = "qr" if qb and qb.iban else ("llm" if printed_iban else "none")

    # --- reference (27-digit QR reference or ISO-11649 RF creditor reference only)
    if qb:
        ref = qb.reference if qb.ref_type in ("QRR", "SCOR") else None
        src["payment.reference"] = "qr"
    else:
        ref = _best_ref(sp.get("payment_reference"), text)
        src["payment.reference"] = "llm/regex" if ref else "none"

    # --- amounts
    total_printed = parse_amount(sp.get("total"))
    if total_printed is not None and not amount_in_text(total_printed, text) and not (
            qb and qb.amount is not None and abs(qb.amount - total_printed) < 0.005):
        src["total.rejected"] = f"not printed: {total_printed}"
        total_printed = None
    subtotal = parse_amount(sp.get("subtotal"))
    if subtotal is not None and not amount_in_text(subtotal, text):
        src["subtotal.rejected"] = f"not printed: {subtotal}"
        subtotal = None
    lab_sub = _labelled_amount(text, _SUBTOTAL_LBL)
    if subtotal is not None and lab_sub is not None and abs(lab_sub - subtotal) > 0.005 \
            and 0.5 * subtotal <= lab_sub <= 2 * subtotal \
            and _amount_on_vat_row(subtotal, text) and not _amount_on_vat_row(lab_sub, text):
        src["subtotal.vat_base"] = f"{subtotal} -> {lab_sub}"
        subtotal = lab_sub
    if subtotal is None:
        subtotal = lab_sub
        src["subtotal"] = "regex" if subtotal is not None else "none"
    vat_amount = parse_amount(sp.get("vat_amount"))
    vat_list = [v for v in ((amounts_in(x) or [parse_amount(x)])[-1] for x in (spans.get("vat_amounts") or []) if x)
                if v is not None and (not subtotal or v < subtotal)]
    # VAT total: the printed total VAT or the sum of per-rate VAT lines. The LLM sometimes lists a net base
    # among the VAT lines, so take the reading under which the document is internally consistent; a real
    # arithmetic error is inconsistent under every reading and is still caught by the audit.
    vat_cands = [v for v in (vat_amount, round(sum(vat_list), 2) if vat_list else None) if v is not None]
    vat_sum = vat_cands[0] if vat_cands else None
    _tot = parse_amount(sp.get("total"))
    # Totals-block lines real invoices carry and the training set never does: discount, shipping, rounding,
    # deposit already paid. Same principle as for VAT: take the reading under which the document adds up.
    adj = adjustments(spans.get("adjustments"), text, (subtotal, _tot, vat_amount, *vat_list))
    base_adj = round(sum(a["amount"] for a in adj if a["kind"] in ("discount", "charge", "other")), 2)
    rnd = round(sum(a["amount"] for a in adj if a["kind"] == "rounding"), 2)
    dep = round(sum(a["amount"] for a in adj if a["kind"] == "deposit"), 2)
    adj_applied = 0.0
    if subtotal is not None and _tot is not None and (vat_cands or base_adj):
        readings = [(v, a) for a in dict.fromkeys((0.0, base_adj)) for v in (vat_cands or [0.0])]
        vat_best, adj_applied = min(readings, key=lambda r: abs(subtotal + r[1] + r[0] + rnd - _tot))
        if len(vat_cands) > 1 or base_adj:
            vat_sum = vat_best if vat_cands else vat_sum
        if dep and abs(subtotal + adj_applied + (vat_sum or 0) + rnd - _tot) > 0.011 \
                and abs(subtotal + adj_applied + (vat_sum or 0) + rnd + dep - _tot) <= 0.011:
            # the LLM took the amount still due as the total: the invoice total is before the deposit
            src["total.before_deposit"] = f"{_tot} -> {round(_tot - dep, 2)}"
            total_printed = round(_tot - dep, 2)
    if total_printed is None and "total.rejected" not in src:
        total_printed = _labelled_amount(text, _TOTAL_LBL)
    if subtotal is not None and vat_sum is not None and total_printed is not None and "total.before_deposit" not in src:
        fixed = repair_amount(sp.get("total"), total_printed, round(subtotal + adj_applied + vat_sum + rnd, 2))
        if fixed != total_printed:
            src["total.repaired"] = f"{total_printed} -> {fixed}"
            total_printed = fixed
    if (total_printed is not None and subtotal is not None and abs(total_printed - subtotal) < 0.005
            and not (qb and qb.amount is not None) and not _amount_on_total_line(total_printed, text)):
        src["total.rejected"] = "equals subtotal and no total line printed"
        total_printed = None
    total = total_printed if total_printed is not None else (qb.amount if qb else None)
    src["total"] = "llm" if total_printed is not None else ("qr" if qb and qb.amount else "none")
    currency = currency_code(sp.get("currency")) or (qb.currency if qb else None)

    # --- identifiers
    uid = clean_uid(sp.get("issuer_uid"))
    if uid and (not UID_RE.fullmatch(uid) or uid == config.BUYER_UID):
        uid = None
    if not uid:
        others = {f"CHE-{m[1]}.{m[2]}.{m[3]}" for m in UID_RE.finditer(text.upper())} - {config.BUYER_UID}
        if len(others) == 1:
            uid, src["issuer.uid"] = others.pop(), "regex"
        elif len(others) > 1:
            # several Swiss UIDs printed (vendor, customer, a group company): drop those printed next to a
            # customer label, then those failing the mod-11 check digit; take the vendor's only if one is left
            che = [h for h in taxid.find_tax_ids(text, need_label=False) if h["prefix"] == "CHE"]
            keep = {taxid.format_id(h["id"]) for h in che if not h["buyer"] and h["valid"]} & others
            if len(keep) == 1:
                uid, src["issuer.uid"] = keep.pop(), "regex:vendor-side+checksum"
    # every VAT / company id on the page, any country; the vendor's own non-Swiss VAT id kept separately
    # (real foreign suppliers often have no Swiss UID). Not a scored field: used by the audit and the desk.
    tax_ids = [h for h in taxid.find_tax_ids(text) if taxid.format_id(h["id"]) != config.BUYER_UID]
    span_tid = taxid.norm_tax_id(sp.get("issuer_uid")) if not taxid.is_noise(sp.get("issuer_uid")) else None
    foreign = [h for h in tax_ids if h["prefix"] != "CHE" and not h["buyer"]]
    foreign.sort(key=lambda h: (h["id"] != span_tid, h["valid"] is False, not h["labelled"]))
    issuer_vat_id = foreign[0] if foreign else None
    number = _clean_number(sp.get("invoice_number"))
    qr_number = _number_from_qr(qb.message if qb else None)
    if number:
        number, how = snap(number, text, 90)
        src["number"] = f"llm:{how}"
    if number and not _NUM_FMT.fullmatch(number):
        m = _NUM_FMT.search(number)
        if m and len(re.sub(r"\D", "", number)) == len(re.sub(r"\D", "", m.group(0))):
            number = m.group(0)
    if qr_number and _NUM_FMT.fullmatch(qr_number) and number != qr_number:
        number, src["number"] = qr_number, "qr"
    if not (number and _NUM_FMT.fullmatch(number)):
        cand = qr_number if qr_number and _NUM_FMT.fullmatch(qr_number) else _labelled_number(text)
        number, src["number"] = (cand, "qr/regex") if cand else (None, "rejected-format")

    issued = parse_date(sp.get("issue_date"))
    due = parse_date(sp.get("due_date"))
    lay = layout_dates(rec)
    lab_issue = lay["issue"] or _labelled_date(text, _ISSUE_LBL)
    lab_due = lay["due"] or _labelled_date(text, _DUE_LBL)
    # layout evidence only overrides the LLM when the LLM picked a service/delivery/order date
    inline_issue = _labelled_date(text, _ISSUE_LBL)
    if lay["issue"] and issued and lay["issue"] != issued and issued != inline_issue \
            and (issued in lay["service"] or issued == lay["due"]):
        issued, src["issued_on"] = lay["issue"], "layout"
    if lay["due"] and due and due in lay["service"] and lay["due"] != due and due != _labelled_date(text, _DUE_LBL):
        due, src["due_on"] = lay["due"], "layout"
    if lab_issue and (issued is None or (lab_issue != issued and _date_is_service(sp.get("issue_date"), text))):
        issued, src["issued_on"] = lab_issue, "regex-label"
    if due is None and lab_due:
        due, src["due_on"] = lab_due, "regex-label"
    n_terms = terms_days(sp.get("payment_terms")) or terms_days(text)
    if issued and due and n_terms and (due - issued).days != n_terms:
        import datetime as _dt
        printed = {d for d in (parse_date(m.group(0)) for m in re.finditer(_DATE_PAT, text)) if d}
        want = due - _dt.timedelta(days=n_terms)
        if want in printed and want not in lay["service"]:
            issued, src["issued_on"] = want, f"terms-consistency({n_terms}d)"
    if due is None and issued is not None:
        n = terms_days(sp.get("payment_terms")) or terms_days(sp.get("due_date")) or terms_days(text)
        if n:  # dataset convention: due date = issue date + payment term when no date is printed
            import datetime as _dt
            due, src["due_on"] = issued + _dt.timedelta(days=n), f"terms+{n}d"

    ext = InvoiceExtraction.model_validate(dict(
        number=number, issued_on=issued, due_on=due, currency=currency,
        issuer=dict(name=name, uid=uid,
                    address=dict(street=street, house_number=house, zip=zip_, city=city, country=country)),
        subtotal=subtotal, total=total, payment=dict(iban=iban, reference=ref)))

    line_totals = [(amounts_in(x) or [parse_amount(x)])[-1] for x in (spans.get("line_item_totals") or []) if x]
    line_totals = [x for x in line_totals if x is not None]
    # a discount line inside the item table ('Treuerabatt -100.00') is a negative line total
    signs = [signed_amount(x) for x in (spans.get("line_item_totals") or []) if x]
    if any(s is not None and s < 0 for s in signs) and len(signs) == len(line_totals):
        line_totals = [-abs(v) if s is not None and s < 0 else v for v, s in zip(line_totals, signs)]
    due_printed = parse_amount(sp.get("amount_due"))
    if due_printed is not None and total is not None and abs(due_printed - total) < 0.005:
        due_printed = None                                 # the model repeats the total: nothing deducted
    credit_note = bool(_CREDIT_NOTE.search("\n".join(primary_text(rec).splitlines()[:15]))) or (
        signed_amount(sp.get("total")) or 0) < 0
    aux = dict(
        sources=src, qr_present=qb is not None,
        qr=qb.to_dict() if qb else None, qr_number=qr_number,
        printed_iban=printed_iban_raw, total_printed=total_printed, vat_amount=vat_amount,
        vat_rate=parse_amount(sp.get("vat_rate")), line_sum=round(sum(line_totals), 2) if line_totals else None,
        n_lines=len(line_totals), recipient_name=sp.get("recipient_name"),
        vat_amounts=vat_list, vat_sum=vat_sum,
        recipient_name_snapped=snap(sp.get("recipient_name"), text)[0],
        recipient_address=sp.get("recipient_address"), payment_terms=sp.get("payment_terms"),
        unusual_instructions=(sp.get("unusual_instructions")
                              if sp.get("unusual_instructions") and _UNUSUAL.search(sp["unusual_instructions"]) else None),
        unusual_keywords=sorted({m.group(0).lower() for m in _UNUSUAL.finditer(text)}),
        all_uids=sorted({f"CHE-{m[1]}.{m[2]}.{m[3]}" for m in UID_RE.finditer(text.upper())}),
        tax_ids=tax_ids, issuer_vat_id=issuer_vat_id, reverse_charge=bool(taxid.REVERSE_CHARGE.search(text)),
        amounts_in_text=amounts_in(text)[:200],
        ocr_mean_score=min((p["mean_score"] for p in rec["pages"]), default=1.0),
        digital=rec["digital"], n_pages=rec["n_pages"], llm_error=spans.get("_error"),
        iban_valid=iban_valid(iban), printed_iban_valid=iban_valid(printed_iban_raw),
    )
    if adj or due_printed is not None or credit_note:          # real-invoice extras; absent = old record exactly
        aux.update(adjustments=adj, adj_applied=adj_applied, rounding=rnd, deposit=dep,
                   amount_due=due_printed if due_printed is not None else (round(total + dep, 2) if dep and total else None),
                   credit_note=credit_note)
    return dict(id=rec["id"], extraction=json.loads(ext.to_json()), spans=spans, aux=aux)


_VAT_LINE = re.compile(r"(?i)\b(mwst|mehrwertsteuer|ust|tva|iva|vat|btw|moms)\b")
_CREDIT_NOTE = re.compile(r"(?im)^\W*(gutschrift|credit\s*note|note\s+de\s+cr[ée]dit|nota\s+di\s+credito|avoir)\b")


def adjustments(items, text: str = "", known=()) -> list[dict]:
    """Totals-block lines that are not subtotal, VAT or total, signed and classified (normalize.adjustment_kind).
    Early-payment terms (Skonto) are offered, not deducted, so they are left out, and so is a line the model
    copies in although it is the VAT, the subtotal or the total (known: those amounts)."""
    out = []
    text = re.sub(r"[-−–](?=\s?\d)", "- ", text)        # amounts_in skips a number glued to a minus: '-148.15'
    for x in items or []:
        if not x:
            continue
        kind = adjustment_kind(x)
        v = signed_amount(x, kind)
        if v is None or kind in ("early", "carry") or v == 0:
            continue
        if kind == "rounding" and abs(v) > 0.05:
            kind = "other"
        if _VAT_LINE.search(x) or any(k is not None and abs(abs(v) - k) < 0.005 for k in known):
            continue
        if text and not amount_in_text(abs(v), text):
            continue                                       # the amount must be printed, as for every other amount
        out.append(dict(label=norm_ws(x), amount=v, kind=kind))
    return out


_MANDATORY = ("number", "issued_on", "due_on", "currency", "subtotal", "total")
_FIELD_SPANS = {  # extraction field -> LLM span keys that feed it
    "number": ("invoice_number",), "issued_on": ("issue_date",), "due_on": ("due_date",), "currency": ("currency",),
    "subtotal": ("subtotal",), "total": ("total",), "issuer.name": ("issuer_name",), "issuer.uid": ("issuer_uid",),
    "address.street": ("issuer_street", "issuer_house_number"), "address.zip": ("issuer_zip",),
    "address.city": ("issuer_city",), "payment.iban": ("iban",),
}


def _missing(e: dict) -> list[str]:
    m = [k for k in _MANDATORY if e.get(k) in (None, "")]
    m += [f"issuer.{k}" for k in ("name", "uid") if not e["issuer"].get(k)]
    m += [f"address.{k}" for k in ("street", "zip", "city") if not e["issuer"]["address"].get(k)]
    m += ["payment.iban"] if not e["payment"].get("iban") else []
    return m


def _checksum_failed(e: dict) -> bool:
    return iban_valid(e["payment"].get("iban")) is False or uid_valid(e["issuer"].get("uid")) is False


def extract_doc(doc_id: str, overwrite: bool = False) -> dict:
    out = config.EXTRACT_CACHE / f"{doc_id}.json"
    if out.exists() and not overwrite:
        return json.loads(out.read_text(encoding="utf-8"))
    rec = ingest.load(doc_id)
    spans = llm_spans(rec)
    res = fuse(rec, spans)
    missing = _missing(res["extraction"])
    if missing and not rec["digital"] and not spans.get("_error"):
        # Rescue pass: a false null triggers the 'missing field' reject rule, so before accepting a null
        # the scanned pages are re-read by a second, independent OCR engine and Apertus is asked again.
        ingest.add_secondary_ocr(rec)
        ingest.add_zoom_ocr(rec)
        spans2 = llm_spans(rec)
        if not spans2.get("_error"):
            merged = dict(spans)
            redo = {k for f in missing for k in _FIELD_SPANS.get(f, ())}
            for k, v in spans2.items():
                if (merged.get(k) in (None, "", []) or k in redo) and v not in (None, "", []):
                    merged[k] = v
            if parse_date(spans.get("issue_date")) and parse_date(spans2.get("issue_date")) and \
                    spans.get("due_date") in (None, "") and spans2.get("due_date"):
                merged["issue_date"] = spans2["issue_date"]  # first pass likely grabbed a service date
            res2 = fuse(rec, merged)
            if len(_missing(res2["extraction"])) <= len(missing):
                res, spans = res2, merged
        res["aux"]["rescue"] = {"missing_before": missing, "missing_after": _missing(res["extraction"])}
    elif _checksum_failed(res["extraction"]) and not rec["digital"]:
        # A failing IBAN / UID check digit is a misread or a deliberate fraud; only a second, independent read
        # tells which (elsinore/confirm.py). OCR only: the extraction itself is not asked again.
        ingest.add_secondary_ocr(rec)
        ingest.add_zoom_ocr(rec)
        res["aux"]["rescue"] = {"checksum": True}
    from . import confirm
    res["aux"]["confirm"] = confirm.confirm(res["extraction"], res["aux"], rec)
    if not spans.get("_error"):
        out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def load(doc_id: str) -> dict:
    return json.loads((config.EXTRACT_CACHE / f"{doc_id}.json").read_text(encoding="utf-8"))


def refuse_all(doc_ids: list[str]) -> None:
    """Re-run fusion only (no LLM calls; spans come from the cache). Use after changing fusion rules."""
    for d in doc_ids:
        p = config.EXTRACT_CACHE / f"{d}.json"
        if p.exists():
            r = json.loads(p.read_text(encoding="utf-8"))
            p.write_text(json.dumps(fuse(ingest.load(d), r["spans"]), ensure_ascii=False, indent=1),
                         encoding="utf-8")


def extract_all(doc_ids: list[str], workers: int = 8, overwrite: bool = False) -> None:
    todo = [d for d in doc_ids if ingest.cache_path(d).exists()
            and (overwrite or not (config.EXTRACT_CACHE / f"{d}.json").exists())]
    missing = [d for d in doc_ids if not ingest.cache_path(d).exists()]
    if missing:
        print(f"[extract] {len(missing)} documents not ingested yet - skipped")
    print(f"[extract] {len(todo)} documents to extract with {config.MODEL_EXTRACT}", flush=True)
    errs = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(extract_doc, d, overwrite): d for d in todo}
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            errs += bool(r["aux"]["llm_error"])
            if i % 25 == 0 or i == len(todo):
                print(f"[extract] {i}/{len(todo)}  llm errors: {errs}", flush=True)
