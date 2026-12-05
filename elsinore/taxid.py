"""VAT and company identifiers on real invoices, for any country the buyer is likely to see.

The challenge data only uses Swiss UIDs (CHE-123.456.789) as the vendor key, but real invoices carry the
vendor's own VAT number: DE123456789 (USt-IdNr.), ATU12345678, IT01234567890 (P.IVA), FR12345678901 (TVA),
EL123456789 (Greece: VAT prefix EL, ISO country GR), XI for Northern Ireland, NO 123456789 MVA, and so on.

    find_tax_ids(text)   every VAT / UID number printed in a text, with country, check-digit result and
                         whether it sits next to a customer label (so it is the buyer's, not the vendor's)
    norm_tax_id(s)       one canonical form for comparing ids (vendor master vs invoice)
    is_noise(s)          True for strings that are clearly not a tax id: URLs, e-mail, IBAN, phone, a bare label
    vat_rates(country)   standard and reduced VAT rates (fractions) of a country, for the rate plausibility check
    jurisdiction(...)    which country's VAT the invoice is charged under

Check digits follow the published national algorithms (the same ones the EU VIES front ends use). Where a country
has no public algorithm the format is checked only (valid = None, never False)."""
from __future__ import annotations

import re
import unicodedata

# ------------------------------------------------------------------ countries
# iso: (VAT prefix, local names of VAT / the VAT number, VAT rates in %)
# Rates: standard and reduced rates in force 2024-2026 plus the previous ones still seen on older invoices.
COUNTRIES: dict[str, tuple[str, tuple[str, ...], tuple[float, ...]]] = {
    "CH": ("CHE", ("MWST", "MWST-NR", "TVA", "IVA", "UID", "IDE", "UST", "VAT"), (8.1, 2.6, 3.8, 7.7, 2.5, 3.7, 8.0)),
    "LI": ("CHE", ("MWST", "MWST-NR", "UID"), (8.1, 2.6, 3.8, 7.7, 2.5, 3.7, 8.0)),
    "DE": ("DE", ("UST-IDNR", "UST-ID", "USTIDNR", "UMSATZSTEUER-ID", "MWST", "UST"), (19, 7, 16, 5)),
    "AT": ("ATU", ("UID", "UID-NR", "UST", "UST-IDNR", "MWST"), (20, 13, 10, 19)),
    "FR": ("FR", ("TVA", "N° TVA", "TVA INTRACOMMUNAUTAIRE", "NUMERO DE TVA"), (20, 10, 5.5, 2.1)),
    "IT": ("IT", ("IVA", "P.IVA", "P. IVA", "PARTITA IVA", "P.I."), (22, 10, 5, 4)),
    "ES": ("ES", ("IVA", "NIF", "CIF", "NIF-IVA"), (21, 10, 4, 5)),
    "PT": ("PT", ("IVA", "NIF", "NIPC", "CONTRIBUINTE"), (23, 13, 6, 22, 12, 5, 16, 9, 4)),
    "NL": ("NL", ("BTW", "BTW-NR", "BTW-NUMMER", "BTW-ID"), (21, 9)),
    "BE": ("BE", ("BTW", "TVA", "ONDERNEMINGSNUMMER", "BCE", "KBO"), (21, 12, 6)),
    "LU": ("LU", ("TVA", "N° TVA", "MWST"), (17, 14, 8, 3, 16, 13, 7)),
    "IE": ("IE", ("VAT", "VAT NO", "VAT REG"), (23, 13.5, 9, 4.8)),
    "DK": ("DK", ("MOMS", "CVR", "SE-NR"), (25,)),
    "SE": ("SE", ("MOMS", "MOMSREG", "MOMSREGISTRERINGSNUMMER", "VAT"), (25, 12, 6)),
    "FI": ("FI", ("ALV", "ALV-NRO", "Y-TUNNUS", "MOMS"), (25.5, 24, 14, 13.5, 10)),
    "PL": ("PL", ("NIP", "VAT", "PTU"), (23, 8, 5)),
    "CZ": ("CZ", ("DIC", "DPH"), (21, 12, 15, 10)),
    "SK": ("SK", ("IC DPH", "DPH"), (23, 19, 5, 20, 10)),
    "HU": ("HU", ("AFA", "ADOSZAM", "KOZOSSEGI ADOSZAM"), (27, 18, 5)),
    "RO": ("RO", ("TVA", "CIF", "CUI", "COD TVA"), (21, 19, 11, 9, 5)),
    "BG": ("BG", ("ДДС", "DDS", "ИН ПО ЗДДС"), (20, 9)),
    "GR": ("EL", ("ΦΠΑ", "ΑΦΜ", "FPA", "AFM", "VAT"), (24, 13, 6, 17, 9, 4)),
    "HR": ("HR", ("PDV", "OIB"), (25, 13, 5)),
    "SI": ("SI", ("DDV", "ID ZA DDV"), (22, 9.5, 5)),
    "EE": ("EE", ("KMKR", "KM"), (24, 22, 20, 13, 9)),
    "LV": ("LV", ("PVN",), (21, 12, 5)),
    "LT": ("LT", ("PVM",), (21, 9, 5)),
    "CY": ("CY", ("ΦΠΑ", "FPA", "VAT"), (19, 9, 5)),
    "MT": ("MT", ("VAT",), (18, 7, 5)),
    "GB": ("GB", ("VAT", "VAT REG", "VAT NO"), (20, 5)),
    "XI": ("XI", ("VAT",), (20, 5)),
    "NO": ("NO", ("MVA", "ORG.NR", "FORETAKSREGISTERET"), (25, 15, 12)),
    "TR": ("TR", ("VKN", "VERGI"), (20, 10, 1)),
    "US": ("", (), ()),  # no VAT: sales tax varies by state, the rate check does not apply
}
PREFIX_TO_ISO = {v[0]: k for k, v in COUNTRIES.items() if v[0] and k not in ("LI",)}
PREFIX_TO_ISO["GR"] = "GR"  # ISO code used by mistake instead of the VAT prefix EL; normalised to EL
PREFIX_TO_ISO["CHE"] = "CH"

# formats after removing spaces, dots, hyphens, slashes (prefix included)
_FMT = {
    "CHE": r"CHE\d{9}", "ATU": r"ATU\d{8}", "DE": r"DE\d{9}", "FR": r"FR[0-9A-HJ-NP-Z]{2}\d{9}", "IT": r"IT\d{11}",
    "ES": r"ES[0-9A-Z]\d{7}[0-9A-Z]", "PT": r"PT\d{9}", "NL": r"NL\d{9}B\d{2}", "BE": r"BE[01]\d{9}",
    "LU": r"LU\d{8}", "IE": r"IE\d{7}[A-W][A-IW]?|IE\d[A-Z+*]\d{5}[A-W]", "DK": r"DK\d{8}", "SE": r"SE\d{10}01",
    "FI": r"FI\d{8}", "PL": r"PL\d{10}", "CZ": r"CZ\d{8,10}", "SK": r"SK\d{10}", "HU": r"HU\d{8}",
    "RO": r"RO\d{2,10}", "BG": r"BG\d{9,10}", "EL": r"EL\d{9}", "HR": r"HR\d{11}", "SI": r"SI\d{8}",
    "EE": r"EE\d{9}", "LV": r"LV\d{11}", "LT": r"LT\d{9}|LT\d{12}", "CY": r"CY\d{8}[A-Z]", "MT": r"MT\d{8}",
    "GB": r"GB\d{9}|GB\d{12}|GBGD\d{3}|GBHA\d{3}", "XI": r"XI\d{9}|XI\d{12}", "NO": r"NO\d{9}(?:MVA)?",
}
_FMT_RE = {k: re.compile(v) for k, v in _FMT.items()}
# prefixes that are also ordinary words or abbreviations need a VAT label nearby to count
_NEEDS_LABEL = {"ES", "SE", "SI", "NO", "IT", "EE", "LT", "LV", "MT", "CY", "HU", "RO", "BG", "CZ", "SK", "PL",
                "FI", "DK", "PT", "IE", "HR", "LU", "BE", "NL", "GB", "XI"}

_VAT_LABEL = re.compile(
    r"(MWST|MWSt|MwSt|Mehrwertsteuer|UID|USt|Umsatzsteuer|TVA|T\.V\.A|IVA|I\.V\.A|P\.\s?I\.?|Partita|VAT|BTW|NIF|CIF|NIPC|"
    r"MOMS|Moms|CVR|ALV|Y-tunnus|NIP|DI[CČ]|DPH|ÁFA|AFA|PDV|OIB|DDV|KMKR|PVN|PVM|ΦΠΑ|ΑΦΜ|MVA|Org\.?\s?nr|VKN|"
    r"Steuer|Tax|Imposta|Taxe|IDE|Reg\.?\s?No)", re.I)
_BUYER_LABEL = re.compile(
    r"(client|kunde|kunden|customer|cliente|destinatari|empf[aä]nger|bill\s*to|billed\s*to|invoice\s*to|"
    r"factur[eé]\s*[àa]|fatturare\s*a|your\s|votre|vostr|ihre\s|acheteur|buyer|recipient|bestell)", re.I)


# ------------------------------------------------------------------ check digits
def _d(s):
    return [int(c) for c in s]


def _iso7064_11_10(digits: str) -> bool:
    p = 10
    for c in digits[:-1]:
        s = (int(c) + p) % 10 or 10
        p = (2 * s) % 11
    return (11 - p) % 10 == int(digits[-1])


def _luhn(digits: str) -> bool:
    tot = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        tot += n
    return tot % 10 == 0


def _chk_che(b):
    d = _d(b)
    c = 11 - sum(a * w for a, w in zip(d[:8], (5, 4, 3, 2, 7, 6, 5, 4))) % 11
    return c != 10 and (0 if c == 11 else c) == d[8]


def _chk_atu(b):
    d = _d(b)
    s = sum(d[i] if i % 2 == 0 else (d[i] * 2 // 10 + d[i] * 2 % 10) for i in range(7))
    return (96 - s) % 10 == d[7]


def _chk_fr(b):
    key, siren = b[:2], b[2:]
    if not key.isdigit():
        return None  # new-style alphanumeric keys: format only
    return int(key) == (12 + 3 * (int(siren) % 97)) % 97


def _chk_be(b):
    return 97 - int(b[:8]) % 97 == int(b[8:])


def _chk_nl(b):
    num = "NL" + b
    if int("".join(str(ord(c) - 55) if c.isalpha() else c for c in num)) % 97 == 1:
        return True  # sole-proprietor numbers since 2020
    d = _d(b[:9])
    return (sum(a * w for a, w in zip(d[:8], range(9, 1, -1))) - d[8]) % 11 == 0


def _chk_lu(b):
    return int(b[:6]) % 89 == int(b[6:])


def _chk_dk(b):
    return sum(a * w for a, w in zip(_d(b), (2, 7, 6, 5, 4, 3, 2, 1))) % 11 == 0


def _chk_fi(b):
    d = _d(b)
    r = sum(a * w for a, w in zip(d[:7], (7, 9, 10, 5, 8, 4, 2))) % 11
    return r != 1 and (0 if r == 0 else 11 - r) == d[7]


def _chk_pl(b):
    d = _d(b)
    r = sum(a * w for a, w in zip(d[:9], (6, 5, 7, 2, 3, 4, 5, 6, 7))) % 11
    return r != 10 and r == d[9]


def _chk_pt(b):
    d = _d(b)
    c = 11 - sum(a * w for a, w in zip(d[:8], range(9, 1, -1))) % 11
    return (0 if c >= 10 else c) == d[8]


def _chk_el(b):
    d = _d(b)
    return sum(d[i] * 2 ** (8 - i) for i in range(8)) % 11 % 10 == d[8]


def _chk_sk(b):
    return int(b) % 11 == 0


def _chk_no(b):
    d = _d(b[:9])
    r = 11 - sum(a * w for a, w in zip(d[:8], (3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return r != 10 and (0 if r == 11 else r) == d[8]


def _chk_gb(b):
    if not b.isdigit() or len(b) not in (9, 12):
        return None
    d = _d(b[:9])
    s = sum(a * w for a, w in zip(d[:7], range(8, 1, -1))) + int(b[7:9])
    return s % 97 == 0 or (s + 55) % 97 == 0


_CHECK = {"CHE": _chk_che, "ATU": _chk_atu, "DE": lambda b: _iso7064_11_10(b), "FR": _chk_fr, "IT": _luhn,
          "PT": _chk_pt, "NL": _chk_nl, "BE": _chk_be, "LU": _chk_lu, "DK": _chk_dk, "SE": lambda b: _luhn(b[:10]),
          "FI": _chk_fi, "PL": _chk_pl, "SK": _chk_sk, "EL": _chk_el, "HR": lambda b: _iso7064_11_10(b),
          "GB": _chk_gb, "XI": _chk_gb, "NO": _chk_no}


# ------------------------------------------------------------------ parsing
def _fold(s: str) -> str:
    """Upper case, OCR look-alikes inside digit runs fixed (O->0, I/l->1, S->5 only between digits)."""
    t = unicodedata.normalize("NFKC", str(s)).upper()
    t = re.sub(r"(?<=\d)[O](?=[\d .\-])|(?<=[\d .\-])[O](?=\d)", "0", t)
    t = re.sub(r"(?<=\d)[IL|](?=\d)", "1", t)
    return t


def _compact(s: str) -> str:
    return re.sub(r"[\s.\-–—/:,']", "", s)


def check(prefix: str, body: str) -> bool | None:
    f = _CHECK.get(prefix)
    if f is None:
        return None
    try:
        return bool(f(body)) if f(body) is not None else None
    except (ValueError, IndexError):
        return False


def parse(s) -> dict | None:
    """One tax id from a string such as 'USt-IdNr.: DE 123 456 789' or 'CHE-123.456.789 MWST'.
    Returns {id, prefix, country, valid} or None."""
    if not s or is_noise(s):
        return None
    hits = find_tax_ids(str(s), need_label=False)
    return hits[0] if hits else None


def norm_tax_id(s) -> str | None:
    """Canonical comparable form: 'CHE-123.456.789 MWST' -> 'CHE123456789', 'GR 123456789' -> 'EL123456789'."""
    if not s:
        return None
    p = parse(s)
    if p:
        return p["id"]
    c = _compact(_fold(s))
    return c or None


def format_id(tid: str) -> str:
    """Display form: CHE-123.456.789 for Swiss UIDs, the compact form otherwise."""
    if tid and tid.startswith("CHE") and len(tid) == 12:
        return f"CHE-{tid[3:6]}.{tid[6:9]}.{tid[9:12]}"
    return tid


_PREFIX_RE = re.compile(r"(?<![A-Z0-9])(C\s?H\s?E|ATU|EL|GR|XI|[A-Z]{2})(?=[\s.\-:]{0,2}[0-9A-Z])")
_DOMAIN = re.compile(r"\b[a-z0-9-]+\.(ch|li|com|de|at|fr|it|es|pt|nl|be|lu|eu|net|org|info|biz|co|io|swiss)\b", re.I)


def find_tax_ids(text: str, need_label: bool = True) -> list[dict]:
    """All tax ids printed in `text`. A candidate must end where the printed token ends (so an IBAN such as
    DE89 3704 0044 0532 0130 00 never yields DE893704004...), and prefixes that are also common words (ES, IT,
    SE, NO, ...) need a VAT label on the same line unless need_label is False."""
    if not text:
        return []
    out, seen = [], set()
    for line in str(text).splitlines():
        if is_url_or_mail(line) and not _VAT_LABEL.search(line):
            continue
        U = _fold(line)
        for m in _PREFIX_RE.finditer(U):
            raw_prefix = re.sub(r"\s", "", m[1])
            prefix = "EL" if raw_prefix == "GR" else raw_prefix
            if prefix not in _FMT_RE:
                continue
            # skip tokens that are part of a URL / e-mail
            tok_start = U.rfind(" ", 0, m.start()) + 1
            tok = U[tok_start:U.find(" ", m.end()) if U.find(" ", m.end()) > 0 else len(U)]
            if "@" in tok or "WWW" in tok or "HTTP" in tok:
                continue
            # walk the printed groups after the prefix; try every group boundary
            rest = U[m.end():m.end() + 30]
            body, best = "", None
            i = 0
            while i < len(rest):
                ch = rest[i]
                if ch.isalnum():
                    body += ch
                    nxt = rest[i + 1] if i + 1 < len(rest) else " "
                    if not nxt.isalnum() and nxt != "*" and nxt != "+":
                        cand = prefix + body
                        if _FMT_RE[prefix].fullmatch(cand):
                            best = cand
                    i += 1
                elif ch in " .-:/" and i + 1 < len(rest) and (rest[i + 1].isalnum() or rest[i + 1] in " .-:"):
                    if ch == " " and i + 1 < len(rest) and rest[i + 1] == " " and body:
                        break  # two spaces: end of the printed token
                    i += 1
                else:
                    break
            if not best:
                continue
            ctx = line[max(0, m.start() - 45):m.start()]
            labelled = bool(_VAT_LABEL.search(ctx)) or bool(re.search(r"(MWST|TVA|IVA|MVA|VAT)\b", U[m.end():m.end() + 30]))
            if need_label and prefix in _NEEDS_LABEL and not labelled:
                continue
            body_only = best[len(prefix):]
            tid = best if prefix != "NO" else best.replace("MVA", "")
            if tid in seen:
                continue
            seen.add(tid)
            iso = PREFIX_TO_ISO.get(prefix, prefix)
            out.append(dict(id=tid, prefix=prefix, country=iso, valid=check(prefix, body_only.replace("MVA", "")),
                            labelled=labelled, buyer=bool(_BUYER_LABEL.search(ctx)), printed_iso_prefix=raw_prefix == "GR"))
    return out


def is_url_or_mail(s) -> bool:
    t = str(s)
    return bool(re.search(r"https?://|www\.|@", t, re.I) or _DOMAIN.search(t))


def is_noise(s) -> bool:
    """Strings an extraction model sometimes returns as a 'UID' although they are something else."""
    if s is None:
        return True
    t = unicodedata.normalize("NFKC", str(s)).strip()
    if not t or not re.search(r"\d", t):
        return True  # a bare label such as 'MWST-Nr.:'
    if is_url_or_mail(t):
        return True
    c = _compact(t.upper())
    if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", c) and not re.fullmatch(r"(CHE|ATU)\d+", c):
        if len(c) >= 15 and not any(_FMT_RE[p].fullmatch(c) for p in _FMT_RE if c.startswith(p)):
            return True  # an IBAN
    if not re.search(r"[A-Za-z]", t):
        return True  # a phone number, a postcode or bare digits: every tax id carries a country prefix
    if re.fullmatch(r"(CH|D|A|F|I)-?\d{4,5}", c):
        return True  # postcode
    return False


# ------------------------------------------------------------------ VAT rates and jurisdiction
def vat_rates(country: str | None) -> tuple[float, ...]:
    """VAT rates as fractions (0 always allowed: exempt, reverse charge, export)."""
    r = COUNTRIES.get(country or "", (None, None, None))[2]
    return (0.0,) + tuple(x / 100 for x in r) if r is not None else ()


def jurisdiction(uid: str | None, vat_id: dict | None, address_country: str | None, iban: str | None) -> str | None:
    """Country whose VAT the invoice is most likely charged under. A Swiss UID wins (foreign companies registered
    for Swiss VAT charge Swiss VAT); then the vendor's own VAT id; then the address; then the IBAN country."""
    if uid and str(uid).upper().startswith("CHE"):
        return "CH"
    if vat_id and vat_id.get("country") in COUNTRIES:
        return vat_id["country"]
    if address_country in COUNTRIES:
        return address_country
    if iban and iban[:2] in COUNTRIES:
        return iban[:2]
    return None


REVERSE_CHARGE = re.compile(
    r"(reverse[\s-]?charge|steuerschuldnerschaft des leistungsempf|autoliquidation|inversione contabile|"
    r"inversi[oó]n del sujeto pasivo|btw verlegd|verlegd naar|omvendt betalingspligt|omv[aä]nd skattskyldighet|"
    r"käännetty verovelvollisuus|odwrotne obciążenie|art\.?\s*196|bezugsteuer|vat\s*0\s*%\s*-?\s*intra|"
    r"intra-?community supply|innergemeinschaftliche lieferung|livraison intracommunautaire|cessione intracomunitaria|"
    r"exempt|steuerfrei|exon[eé]r|esente|exento|isento|vrijgesteld|non soggett|nicht steuerbar|hors champ)", re.I)
