"""Deterministic normalisers and validators (no ML here)."""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

# ------------------------------------------------------------------ amounts
_AMOUNT_RE = re.compile(r"-?\d[\d'’`´\s .,]*(?:[.,](?:\d{1,2}|[-–—]{1,2}))?")


def parse_amount(s) -> float | None:
    """'Fr. 66'847.31' / '1’727.25 EUR' / '235.–' / '1.234,56 €' / '12 223.-' -> float."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = unicodedata.normalize("NFKC", str(s))
    s = re.sub(r"[′″ʹʼ‘‛]", "'", s)
    s = _ocr_digits(s)
    s = re.sub(r"(?i)(chf|eur|fr\.?|sfr\.?|€|\$)", " ", s)
    s = s.replace(" ", " ").replace(" ", " ").strip()
    m = re.search(r"\d[\d'’`´\s.,]*(?:[-–—]+)?", s)
    if not m:
        return None
    t = m.group(0).strip()
    t = re.sub(r"[.,]\s*[-–—]+$", "", t)  # "235.–" -> "235"
    t = re.sub(r"[-–—]+$", "", t)
    t = re.sub(r"['’`´\s]", "", t)
    if not t:
        return None
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(",", ".")
    elif "," in t:
        head, _, tail = t.rpartition(",")
        if len(tail) in (1, 2):
            t = head.replace(",", "") + "." + tail
        else:
            t = t.replace(",", "")
    elif t.count(".") > 1:
        head, _, tail = t.rpartition(".")
        t = head.replace(".", "") + ("." + tail if len(tail) in (1, 2) else tail)
    elif "." in t:
        head, _, tail = t.partition(".")
        if len(tail) == 3 and len(head) <= 3 and head != "0":  # "12.223" thousands sep (EU)
            t = head + tail
    try:
        return round(float(t), 2)
    except ValueError:
        return None


# Lines of a totals block that are neither subtotal, VAT nor total (real invoices; never in the training set).
# kind: discount (lowers the VAT base), charge (raises it: shipping, fees), rounding (CHF 5-Rappen, after VAT),
#       deposit (already paid: lowers the amount still due, not the invoice total), early (Skonto offered for
#       early payment: not deducted from the total at all).
_ADJ_KIND = [
    ("carry", r"[üu]e?bertrag|vortrag|carried forward|brought forward|balance forward|(?<![a-z])report(?![a-z])|"
              r"[àa] reporter|riporto|da riportare|transporto"),   # page subtotal of a multi-page invoice
    ("early", r"skonto|escompte|sconto per pagamento|early.?payment|cash discount|bei zahlung innert|if paid within|"
              r"en cas de paiement|se pagat"),
    ("deposit", r"anzahlung|akonto|a.?conto|vorauszahlung|teilzahlung|bereits bezahlt|bezahlt am|erhalten|acompte|"
                r"d[ée]j[àa] pay|avance|acconto|anticipo|gi[àa] pagat|deposit|advance|already paid|paid on|prepay"),
    ("rounding", r"rundung|gerundet|arrondi|arrotondament|rounding|rounded"),
    ("discount", r"rabatt|nachlass|abzug|abz[üu]glich|reduktion|preisreduktion|gutschrift|remise|rabais|r[ée]duction|"
                 r"ristorno|sconto|riduzione|discount|rebate|reduction|(?<![a-z])(?:less|minus|credit)(?![a-z])"),
    ("charge", r"versand|porto|fracht|transport|lieferkosten|zuschlag|geb[üu]hr|pauschale|verpackung|frais|(?<![a-z])port(?![a-z])|"
               r"emballage|spese|spedizione|trasporto|imballaggio|supplement|surcharge|shipping|freight|delivery|"
               r"handling|packaging|(?<![a-z])fees?(?![a-z])"),
]
_NEGATIVE_KINDS = {"discount", "deposit", "early"}


def adjustment_kind(label: str | None) -> str:
    t = unicodedata.normalize("NFKC", str(label or "")).lower()
    for kind, pat in _ADJ_KIND:
        if re.search(pat, t):
            return kind
    return "other"


def signed_amount(s, kind: str | None = None) -> float | None:
    """Amount with its sign: '-148.15', '− 148.15', '148.15-' (SAP), '(148.15)', or a deduction word in the label.
    '3'203.--' is 3203.00, not a negative. kind: adjustment_kind of the label, when known."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = unicodedata.normalize("NFKC", str(s)).strip().replace("−", "-")
    body = re.sub(r"([.,])\s*[-–—]{1,2}(?!\s*\d)", r"\g<1>00", t)    # 'Fr. 235.--' -> 235.00 (not a minus)
    found = list(re.finditer(r"\d{1,3}(?:['’`´  .,]?\d{3})*(?:[.,]\d{1,2})?(?!\s*%)(?![\d])", body))
    if not found:
        return None
    m = found[-1]                                                   # the amount is the last number, not the '5 %'
    v = parse_amount(m.group(0))
    if v is None:
        return None
    before, after = body[:m.start()], body[m.end():]
    neg = bool(re.search(r"[-–](?:\s*(?:chf|eur|fr\.?|€))?\s*$", before, re.I) or re.match(r"\s*[-–]", after)
               or (re.search(r"\(\s*(?:chf|eur|fr\.?|€)?\s*$", before, re.I) and re.match(r"\s*(?:chf|eur|€)?\s*\)", after, re.I)))
    if not neg and (kind or adjustment_kind(t)) in _NEGATIVE_KINDS:
        neg = True
    return -abs(v) if neg else abs(v)


def _ocr_digits(s: str) -> str:
    """OCR confusions inside numbers: 1l'468.33 -> 11'468.33, 2O5.00 -> 205.00."""
    s = re.sub(r"(?<=\d)[:;](?=\d{3}(?:\D|$))", "'", s)  # 9:000.00 -> 9'000.00
    s = re.sub(r"(?<=\d)[lI|](?=['’\d.,])|(?<=['’])[lI|](?=\d)", "1", s)
    s = re.sub(r"(?<=\d)[Oo](?=[\d.,'’])|(?<=[\d'’.,])[Oo](?=\d)", "0", s)
    return s


def amounts_in(text: str) -> list[float]:
    text = re.sub(r"[′″ʹʼ‘‛]", "'", text)
    text = _ocr_digits(text)
    text = re.sub(r"(?i)(chf|eur|sfr\.?|fr\.|€|\$)(?=\d)", r"\1 ", text)  # "Fr.14'906.99", "CHF11009.99"
    out = []
    for m in re.finditer(r"(?<![\w/.-])\d{1,3}(?:['’`´  .,]?\d{3})*(?:[.,](?:\d{2}|[-–—]))", text):
        v = parse_amount(m.group(0))
        if v is not None:
            out.append(v)
    return out


# ------------------------------------------------------------------ dates
_MONTHS = {
    # de
    "januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
    "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12,
    # fr
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "juin": 6, "juillet": 7, "août": 8,
    "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
    # it
    "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6, "luglio": 7, "agosto": 8,
    "settembre": 9, "ottobre": 10, "dicembre": 12,
    # en
    "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "october": 10, "december": 12,
    # nl / pt / es / misc
    "januari": 1, "februari": 2, "maart": 3, "mei": 5, "augustus": 8, "juli_": 7,
    "janeiro": 1, "fevereiro": 2, "março": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "setembro": 9,
    "outubro": 10, "novembro": 11, "dezembro": 12, "enero": 1, "febrero": 2, "mayo": 5, "junio": 6,
    "julio": 7, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_MON_ABBR = {k[:3]: v for k, v in _MONTHS.items()}


def _fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


_MONTHS_FOLD = {_fold(k): v for k, v in _MONTHS.items()}


def _month(tok: str) -> int | None:
    tok = tok.lower().strip(".")
    m = _MONTHS.get(tok) or _MONTHS_FOLD.get(_fold(tok))
    if m:
        return m
    if len(tok) >= 3 and _fold(tok)[:3] in {_fold(k)[:3] for k in _MONTHS}:
        cands = {v for k, v in _MONTHS.items() if _fold(k)[:3] == _fold(tok)[:3]}
        if len(cands) == 1:
            return cands.pop()
    if len(tok) >= 4:  # OCR-garbled month: closest name
        from rapidfuzz import fuzz, process
        best = process.extractOne(_fold(tok), list(_MONTHS_FOLD), scorer=fuzz.ratio)
        if best and best[1] >= 80:
            return _MONTHS_FOLD[best[0]]
    return None


def _mk(y: int, m: int, d: int) -> dt.date | None:
    if y < 100:
        y += 2000
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def parse_date(s) -> dt.date | None:
    if not s:
        return None
    s = unicodedata.normalize("NFKC", str(s)).strip().lower()
    s = re.sub(r"(?<![\d])0(?=[a-zäöüéû]{3,})", "o", s)  # OCR: '0ktober' -> 'oktober'
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return _mk(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4}|\d{2})(?!\d)", s)
    if m:
        return _mk(int(m[3]), int(m[2]), int(m[1]))
    m = re.search(r"(\d{1,2})(?:er|º|°)?\.?\s*(?:de\s+)?([a-zäöüéèêûôîìòàçãõ]+)\.?\s*(?:de\s+)?(\d{4})", s)
    if m:
        mon = _month(m[2])
        if mon:
            return _mk(int(m[3]), mon, int(m[1]))
    m = re.search(r"([a-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", s)  # January 21, 2026
    if m:
        mon = _month(m[1])
        if mon:
            return _mk(int(m[3]), mon, int(m[2]))
    return None


# ------------------------------------------------------------------ identifiers
def clean_iban(s) -> str | None:
    if not s:
        return None
    t = re.sub(r"[^0-9A-Za-z]", "", unicodedata.normalize("NFKC", str(s))).upper()
    if t.startswith("IBAN"):
        t = t[4:]
    n = _IBAN_LEN.get(t[:2])
    if n and len(t) > n and (t[n:].startswith(("BIC", "SWIFT", "BANK")) or not t[n:].isdigit()):
        t = t[:n]  # OCR/LLM glued the BIC label or bank name onto the IBAN
    return t or None


def iban_valid(s) -> bool | None:
    s = clean_iban(s)
    if not s:
        return None
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{8,30}", s):
        return False
    r = s[4:] + s[:4]
    try:
        return int("".join(str(int(c, 36)) for c in r)) % 97 == 1
    except ValueError:
        return False


_IBAN_LEN = {"CH": 21, "LI": 21, "DE": 22, "AT": 20, "FR": 27, "MC": 27, "BE": 16, "LU": 20, "NL": 18,
             "IT": 27, "SM": 27, "IE": 22, "ES": 24, "PT": 25, "FI": 18, "MT": 31, "GR": 27}


def iban_length_ok(s) -> bool | None:
    s = clean_iban(s)
    if not s:
        return None
    n = _IBAN_LEN.get(s[:2])
    return None if n is None else len(s) == n


UID_RE = re.compile(r"CHE[\s\-–.]*(\d{3})[\s.,]*(\d{3})[\s.,]*(\d{3})")


def clean_uid(s) -> str | None:
    """Swiss UID in canonical form. Website addresses, e-mails, IBANs, phone numbers and bare labels that an
    extraction model sometimes returns for this field give None (see taxid.is_noise)."""
    from .taxid import is_noise
    if not s or (is_noise(s) and not UID_RE.search(unicodedata.normalize("NFKC", str(s)).upper())):
        return None
    m = UID_RE.search(unicodedata.normalize("NFKC", str(s)).upper().replace("O", "0"))
    if not m:
        return str(s).strip() or None
    return f"CHE-{m[1]}.{m[2]}.{m[3]}"


def uid_valid(s) -> bool | None:
    if not s:
        return None
    d = [int(c) for c in str(s) if c.isdigit()]
    if len(d) != 9:
        return False
    chk = 11 - sum(a * b for a, b in zip(d[:8], [5, 4, 3, 2, 7, 6, 5, 4])) % 11
    chk = 0 if chk == 11 else chk
    return chk == d[8]


# ------------------------------------------------------------------ misc
_COUNTRY = {
    "CH": ["schweiz", "suisse", "svizzera", "switzerland", "svizra", "ch"],
    "LI": ["liechtenstein", "li"], "DE": ["deutschland", "germany", "allemagne", "germania", "de"],
    "AT": ["österreich", "osterreich", "austria", "autriche", "at"], "FR": ["france", "frankreich", "francia", "fr"],
    "MC": ["monaco", "mc"], "BE": ["belgique", "belgië", "belgie", "belgium", "belgien", "be"],
    "LU": ["luxembourg", "luxemburg", "lussemburgo", "lu"], "NL": ["nederland", "netherlands", "niederlande", "nl"],
    "IT": ["italia", "italy", "italien", "italie", "it"], "SM": ["san marino", "sm"],
    "IE": ["ireland", "éire", "eire", "irland", "ie"], "ES": ["españa", "espana", "spain", "spanien", "es"],
    "PT": ["portugal", "pt"], "FI": ["suomi", "finland", "finnland", "fi"], "MT": ["malta", "mt"],
    "GR": ["ελλάδα", "greece", "hellas", "griechenland", "grèce", "grecia", "gr"],
}
_COUNTRY_LOOKUP = {alias: code for code, al in _COUNTRY.items() for alias in al}


_VEHICLE = {"I": "IT", "D": "DE", "F": "FR", "A": "AT", "B": "BE", "L": "LU", "P": "PT", "E": "ES", "FL": "LI",
            "IRL": "IE", "GR": "GR", "M": "MT", "FIN": "FI", "SF": "FI", "RSM": "SM", "MC": "MC", "NL": "NL", "CH": "CH"}


def country_code(s) -> str | None:
    if not s:
        return None
    t = unicodedata.normalize("NFKC", str(s)).strip().lower().strip(".")
    return (_COUNTRY_LOOKUP.get(t) or (t.upper() if t.upper() in _COUNTRY else None)
            or _VEHICLE.get(t.upper()))


def currency_code(s) -> str | None:
    if not s:
        return None
    t = str(s).upper()
    if "EUR" in t or "€" in t:
        return "EUR"
    if "CHF" in t or "FR" in t:
        return "CHF"
    return None


def norm_ws(s) -> str | None:
    if s is None:
        return None
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s))).strip()
    return s or None


def squash(s) -> str:
    """Lower-case alnum skeleton for fuzzy comparisons."""
    return re.sub(r"[^0-9a-z]", "", unicodedata.normalize("NFKD", str(s or "")).lower()
                  .encode("ascii", "ignore").decode())


_TERMS_RE = re.compile(r"(?i)(\d{1,3})\s*(?:tage|tagen|days|day|jours|giorni|gg\.?|dagen|dias|días|päivää)\b")


def terms_days(text: str | None) -> int | None:
    if not text:
        return None
    m = _TERMS_RE.search(str(text))
    return int(m.group(1)) if m and 0 < int(m.group(1)) <= 180 else None


def repair_amount(raw: str | None, value: float | None, expected: float | None) -> float | None:
    """OCR reads the Swiss thousands apostrophe as '1' or '7' ("58'879.48" -> "581879.48").
    If deleting one such digit makes the amount equal the arithmetic expectation, take it."""
    if raw is None or value is None or expected is None or abs(value - expected) < 0.01:
        return value
    digits = re.sub(r"[^0-9.,]", "", str(raw))
    for i, ch in enumerate(digits):
        if ch in "17":
            v = parse_amount(digits[:i] + digits[i + 1:])
            if v is not None and abs(v - expected) < 0.01:
                return v
    return value
