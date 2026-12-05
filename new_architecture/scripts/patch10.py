"""Round of generalised fixes from the last 12 train errors."""
import pathlib

root = pathlib.Path(__file__).resolve().parent.parent / "elsinore"


def patch(fname, pairs):
    f = root / fname
    s = f.read_text(encoding="utf-8")
    for old, new in pairs:
        assert old in s, (fname, old[:90])
        s = s.replace(old, new, 1)
    f.write_text(s, encoding="utf-8")


# ---------------------------------------------------------------- normalize.py
patch("normalize.py", [
    # "136,190,10" -> 136190.10 ; "1.234.567,89" handled already
    ('''    elif "," in t:
        head, _, tail = t.rpartition(",")
        t = t.replace(",", ".") if len(tail) in (1, 2) and t.count(",") == 1 else t.replace(",", "")''',
     '''    elif "," in t:
        head, _, tail = t.rpartition(",")
        if len(tail) in (1, 2):
            t = head.replace(",", "") + "." + tail
        else:
            t = t.replace(",", "")'''),
    # accent/OCR-tolerant month names ("aoüt", "0ktober" already handled)
    ('''    m = re.search(r"(\\d{1,2})(?:er|º|°)?\\.?\\s*(?:de\\s+)?([a-zäéèûôìòàç]+)\\.?\\s*(?:de\\s+)?(\\d{4})", s)
    if m:
        mon = _MONTHS.get(m[2]) or _MON_ABBR.get(m[2][:3])''',
     '''    m = re.search(r"(\\d{1,2})(?:er|º|°)?\\.?\\s*(?:de\\s+)?([a-zäöüéèêûôîìòàçãõ]+)\\.?\\s*(?:de\\s+)?(\\d{4})", s)
    if m:
        mon = _month(m[2])'''),
    ('''    m = re.search(r"([a-z]+)\\.?\\s+(\\d{1,2}),?\\s+(\\d{4})", s)  # January 21, 2026
    if m:
        mon = _MONTHS.get(m[1]) or _MON_ABBR.get(m[1][:3])''',
     '''    m = re.search(r"([a-z]+)\\.?\\s+(\\d{1,2}),?\\s+(\\d{4})", s)  # January 21, 2026
    if m:
        mon = _month(m[1])'''),
    ('''def _mk(y: int, m: int, d: int) -> dt.date | None:''',
     '''def _fold(s: str) -> str:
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


def _mk(y: int, m: int, d: int) -> dt.date | None:'''),
    # country from vehicle registration codes / postcode prefixes
    ('''def country_code(s) -> str | None:
    if not s:
        return None
    t = unicodedata.normalize("NFKC", str(s)).strip().lower().strip(".")
    return _COUNTRY_LOOKUP.get(t) or (t.upper() if t.upper() in _COUNTRY else None)''',
     '''_VEHICLE = {"I": "IT", "D": "DE", "F": "FR", "A": "AT", "B": "BE", "L": "LU", "P": "PT", "E": "ES", "FL": "LI",
            "IRL": "IE", "GR": "GR", "M": "MT", "FIN": "FI", "SF": "FI", "RSM": "SM", "MC": "MC", "NL": "NL", "CH": "CH"}


def country_code(s) -> str | None:
    if not s:
        return None
    t = unicodedata.normalize("NFKC", str(s)).strip().lower().strip(".")
    return (_COUNTRY_LOOKUP.get(t) or (t.upper() if t.upper() in _COUNTRY else None)
            or _VEHICLE.get(t.upper()))'''),
])

# ---------------------------------------------------------------- ingest.py : zoomed header/footer OCR
patch("ingest.py", [
    ('''TESSERACT = os.environ.get(''',
     '''def add_zoom_ocr(rec: dict, scale: float = 5.0) -> dict:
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
        p["text3"] = "\\n".join(out)
    raw = json.loads(cache_path(rec["id"]).read_text(encoding="utf-8"))
    for rp, p in zip(raw["pages"], rec["pages"]):
        rp["text3"] = p.get("text3")
    cache_path(rec["id"]).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return rec


TESSERACT = os.environ.get('''),
])

# ---------------------------------------------------------------- extract.py
patch("extract.py", [
    # text accessors include zoomed bands
    ('''    for p in rec["pages"]:
        if p.get("text2"):
            parts.append(f"=== Page {p['page'] + 1} (second OCR engine - use it where the first OCR is garbled) ===\\n"
                         f"{p['text2']}")''',
     '''    for p in rec["pages"]:
        if p.get("text2"):
            parts.append(f"=== Page {p['page'] + 1} (second OCR engine - use it where the first OCR is garbled) ===\\n"
                         f"{p['text2']}")
    for p in rec["pages"]:
        if p.get("text3"):
            parts.append(f"=== Page {p['page'] + 1} (zoomed header/footer re-read - small print) ===\\n{p['text3']}")'''),
    ('''def all_text(rec: dict) -> str:
    return "\\n".join([p["text"] for p in rec["pages"]] + [p["text2"] for p in rec["pages"] if p.get("text2")])''',
     '''def all_text(rec: dict) -> str:
    return "\\n".join([p["text"] for p in rec["pages"]] + [p["text2"] for p in rec["pages"] if p.get("text2")]
                     + [p["text3"] for p in rec["pages"] if p.get("text3")])


def primary_text(rec: dict) -> str:
    return "\\n".join(p["text"] for p in rec["pages"])'''),
    # rescue also runs the zoomed header/footer OCR (also for born-digital pages: harmless, text layer wins)
    ('''        ingest.add_secondary_ocr(rec)
        spans2 = llm_spans(rec)''',
     '''        ingest.add_secondary_ocr(rec)
        ingest.add_zoom_ocr(rec)
        spans2 = llm_spans(rec)'''),
    # subtotal / total label vocabularies
    ('''_SUBTOTAL_LBL = (r"zwischentotal|zwischensumme|total netto|nettobetrag|total ht|total hors|sous-total|imponibile|"
                 r"subtotale|totale netto|subtotal|total before vat|net total|netto|total excl")''',
     '''_SUBTOTAL_LBL = (r"zwischentotal|zwischensumme|total netto|nettobetrag|nettosumme|summe netto|total ht|total hors|"
                 r"sous-total|montant net|montant ht|imponibile|totale imponibile|subtotale|totale netto|importo netto|"
                 r"totale escl|subtotal|total before vat|net total|net amount|total net|netto|total excl|"
                 r"total exkl|totaal excl|subtotaal")'''),
    ('''_SUBTOTAL_RE = re.compile(r"(?i)zwischen|netto|net\\b|imponibile|subtot|sous-total|\\bht\\b|hors|excl|before|exkl|"
                          r"ohne mwst|senza iva")''',
     '''_SUBTOTAL_RE = re.compile(r"(?i)zwischen|netto|net\\b|imponibile|subtot|sous-total|\\bht\\b|hors|excl|escl|before|"
                          r"exkl|ohne mwst|o\\. mwst|senza iva|esclusa")'''),
    # legal-form canonicalisation (OCR confusions only) + house number recovery helper
    ('''def strip_logo_prefix(name: str | None, text: str) -> str | None:''',
     '''_CANON_LEGAL = ["S.à r.l.", "S.r.l.s.", "S.r.l.", "S.p.A.", "S.n.c.", "S.a.s.", "S.A.", "Sàrl", "Sagl", "GmbH",
                "AG", "SA", "e.K.", "B.V.", "N.V.", "Lda.", "Unipessoal Lda.", "Ltd", "DAC", "Oy", "SASU", "SAS",
                "SNC", "KG", "& Co. KG", "BV", "NV"]


def _legal_key(s: str) -> str:
    return re.sub(r"[\\s.]", "", s).replace("1", "l").replace("I", "l").replace("|", "l").lower()


def canon_legal(name: str | None) -> str | None:
    """'Placement Schiltz S.à rl.' / 'S.à r.1l.' -> 'S.à r.l.' when the suffix differs only by OCR noise."""
    if not name:
        return name
    toks = name.split()
    for k in (3, 2, 1):
        if len(toks) <= k:
            continue
        tail = " ".join(toks[-k:])
        key = _legal_key(tail)
        for c in _CANON_LEGAL:
            if key == _legal_key(c) and tail != c:
                return " ".join(toks[:-k] + [c])
            if key == _legal_key(c):
                return name
    return name


def house_after_street(street: str | None, text: str) -> str | None:
    if not street:
        return None
    c = Counter(m.group(1) for m in re.finditer(rf"{re.escape(street)}\\s*,?\\s+(\\d{{1,4}}[a-zA-Z]?)\\b", text))
    return c.most_common(1)[0][0] if c else None


def prefer_accented(v: str | None, rec_primary: str) -> str | None:
    """LLMs and Tesseract drop diacritics ('Guimaraes'); prefer the accented spelling the primary OCR shows."""
    if not v or not v.isascii():
        return v
    pat = re.compile(r"\\b" + r"".join(f"[{re.escape(ch)}\\u00C0-\\u017F]" if ch.isalpha() else re.escape(ch)
                                       for ch in v) + r"\\b", re.I)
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


def strip_logo_prefix(name: str | None, text: str) -> str | None:'''),
    ('''        name = _extend_legal_form(strip_logo_prefix(fix_l_I(name), text), text)''',
     '''        name = canon_legal(_extend_legal_form(strip_logo_prefix(fix_l_I(name), text), text))
        name = prefer_accented(name, primary_text(rec))'''),
    ('''    if street and not structured:
        street = fix_l_I(street)''',
     '''    if street and not structured:
        street = prefer_accented(fix_l_I(street), primary_text(rec))
        if not house:
            house = house_after_street(street, text)
            if house:
                src["issuer.house_number"] = "regex"'''),
    ('''    if city and not c:
        city = extend_canton(city, zip_, text)''',
     '''    if city and not c:
        city = prefer_accented(extend_canton(city, zip_, text), primary_text(rec))'''),
    # layout override is blocked when an inline label confirms the LLM's date
    ('''    if lay["issue"] and issued and lay["issue"] != issued and (issued in lay["service"] or issued == lay["due"]):''',
     '''    inline_issue = _labelled_date(text, _ISSUE_LBL)
    if lay["issue"] and issued and lay["issue"] != issued and issued != inline_issue \\
            and (issued in lay["service"] or issued == lay["due"]):'''),
    ('''    if lay["due"] and due and due in lay["service"] and lay["due"] != due:''',
     '''    if lay["due"] and due and due in lay["service"] and lay["due"] != due and due != _labelled_date(text, _DUE_LBL):'''),
])
print("patched")
