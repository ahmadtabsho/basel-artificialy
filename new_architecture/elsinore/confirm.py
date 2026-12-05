"""Second-read confirmation: did the paper really print the value a hard rule fired on?

A hard rule trusts the extraction. On a scan one misread digit (or an unread field) trips a rule as if it
were fraud. "Close to a real value" proves nothing: the dataset contains deliberate one-digit-off UIDs and
IBANs. The fair test is a second, independent read of the page:

    the extracted value is in a second read                         -> confirmed     (the paper prints it)
    the alternative is in a second read and the extracted one is not -> contradicted  (a misread)
    neither                                                         -> inconclusive  (the rule stands)

Independent reads:
    native   the PDF text layer of a born-digital page (exact, so it confirms on its own)
    ocr2     Tesseract on the scanned page (ingest.add_secondary_ocr, text2)
    zoom     RapidOCR on the zoomed header and footer bands (ingest.add_zoom_ocr, text3)
    qr       the Swiss QR-bill payload (IBAN and amount, machine-encoded)

Alternatives per check:
    iban     the vendor's master IBAN; any valid IBAN in a second read within 2 edits of the extracted one
    uid      known vendor UIDs one digit away; any valid UID in a second read one digit away
    amounts  the value that makes subtotal + VAT = total (or matches the printed VAT rate)
    missing  an unread IBAN: the master IBAN in a second read, or a read cut off at a prefix of it

Output (rule -> status), plus `suggest` (field -> value to check), `why` (rule -> one line for people and
the judge) and `seen` (check -> reads that show the extracted value). Never a TabPFN feature.
"""
from __future__ import annotations

import re

from rapidfuzz.distance import Levenshtein

from .audit import RULES, db
from .normalize import amounts_in, clean_iban, iban_length_ok, iban_valid, uid_valid

CONFIRMED, CONTRADICTED, INCONCLUSIVE = "confirmed", "contradicted", "inconclusive"
IBAN_TOKEN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{1,4}){3,8}\b")
UID_TOKEN = re.compile(r"CHE[\s\-–.]*(\d{3})[\s.,]*(\d{3})[\s.,]*(\d{3})")
SWISS_RATES = (0.081, 0.077, 0.026, 0.025, 0.038, 0.037)
MIN_PREFIX = 12                         # a cut-off IBAN read must keep the country, check digits and 8 more

LABEL = {"iban": "IBAN", "uid": "UID", "subtotal": "subtotal", "total": "total", "vat": "VAT amount"}


# ------------------------------------------------------------------ the reads
def reads(rec: dict | None) -> dict[str, str]:
    """Independent reads of the document, as text. The primary OCR is not one: it is what is being checked."""
    out: dict[str, str] = {}
    if rec:
        nat = [p["text"] for p in rec["pages"] if p["source"] == "native"]
        if nat:
            out["native"] = "\n".join(nat)
        t2 = [p["text2"] for p in rec["pages"] if p["source"] == "ocr" and p.get("text2")]
        if t2:
            out["ocr2"] = "\n".join(t2)
        t3 = [p["text3"] for p in rec["pages"] if p["source"] == "ocr" and p.get("text3")]
        if t3:
            out["zoom"] = "\n".join(t3)
    return out


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def _ibans(text: str) -> set[str]:
    return {t for t in (clean_iban(m.group(0)) for m in IBAN_TOKEN.finditer(text.upper())) if t}


def _uids(text: str) -> set[str]:
    t = text.upper().replace("O", "0")
    return {f"CHE-{m[1]}.{m[2]}.{m[3]}" for m in UID_TOKEN.finditer(t)}


def _has_amount(v: float, text: str) -> bool:
    return any(abs(a - v) < 0.005 for a in amounts_in(text))


# ------------------------------------------------------------------ one check each
def _verdict(seen_value: list[str], seen_alt: dict) -> str:
    if seen_value:
        return CONFIRMED
    if seen_alt:
        return CONTRADICTED
    return INCONCLUSIVE


def check_iban(iban: str | None, master: str | None, R: dict[str, str], qr_iban: str | None,
               primary: str = "") -> dict:
    iban = clean_iban(iban)
    if not iban:
        return dict(status=INCONCLUSIVE, seen=[])
    if master and Levenshtein.distance(iban, master) <= 2:
        dmg = _damage_verdict(iban, master, R, primary)   # two engines agreeing on a smeared digit prove nothing
        if dmg:
            return dmg
    seen = [k for k, t in R.items() if iban in _alnum(t)]
    if qr_iban and clean_iban(qr_iban) == iban:
        seen.append("qr")
    alts = {master} if master and master != iban else set()
    for t in R.values():
        alts |= {a for a in _ibans(t) if a != iban and a[:2] == iban[:2] and iban_valid(a)
                 and Levenshtein.distance(a, iban) <= 2}
    alts.discard(None)
    seen_alt = {a: [k for k, t in R.items() if a in _alnum(t)] for a in alts}
    seen_alt = {a: v for a, v in seen_alt.items() if v}
    if qr_iban and clean_iban(qr_iban) in alts:
        seen_alt.setdefault(clean_iban(qr_iban), []).append("qr")
    st = _verdict(seen, seen_alt)
    out = dict(status=st, seen=seen)
    if st == CONTRADICTED:
        alt = master if master in seen_alt else sorted(seen_alt)[0]
        out.update(suggest={"iban": alt}, why=f"OCR engines disagree on the IBAN: {iban} (first read) vs {alt} "
                                             f"({', '.join(seen_alt[alt])}{', vendor master' if alt == master else ''})")
    return out


def cut_off(master: str, texts: list[str]) -> str | None:
    """A line that ends in the first MIN_PREFIX+ characters of the master IBAN, but not all of it: the IBAN runs
    off the page (photo crop, torn corner). A fragment followed by other characters is a misread, not a cut."""
    best = None
    for text in texts:
        for line in text.splitlines():
            a = _alnum(line)
            i = a.find(master[:MIN_PREFIX])
            while i >= 0:
                n = MIN_PREFIX
                while i + n < len(a) and n < len(master) and a[i + n] == master[n]:
                    n += 1
                if n < len(master) and i + n == len(a) and (best is None or n > len(best)):
                    best = master[:n]
                i = a.find(master[:MIN_PREFIX], i + 1)
    return best


def damaged(master: str, reads: dict[str, str]) -> tuple[int, list[str]] | None:
    """A read that shows the master IBAN with exactly one character gone ('4861' read as '48 1' or '48@1'): that
    glyph is smeared or broken on the paper, and every other character is the master's. A printed fraud shows a
    full-length different digit instead, so this never excuses one."""
    hits: dict[int, list[str]] = {}
    for name, text in reads.items():
        for line in text.splitlines():
            a = _alnum(line)
            if len(a) < len(master) - 1 or master in a:
                continue
            for k in range(2, len(master)):
                if master[:k] + master[k + 1:] in a:
                    hits.setdefault(k, []).append(name)
                    break
    if not hits:
        return None
    k = max(hits, key=lambda i: len(hits[i]))
    return k, sorted(set(hits[k]))


def _damage_verdict(iban: str | None, master: str | None, R: dict[str, str], primary: str) -> dict | None:
    if not master or iban == master:
        return None
    d = damaged(master, {"first read": primary, **R})
    if not d:
        return None
    k, where = d
    return dict(status=CONTRADICTED, seen=[], suggest={"iban": master},
                why=f"IBAN character {k + 1} is smeared or broken on the page ({', '.join(where)} lose it); "
                    f"every other character matches the master IBAN {master}"
                    + (f", the first read gave {iban}" if iban else ""))


def check_unread_iban(printed_raw: str | None, master: str | None, R: dict[str, str], primary: str = "") -> dict:
    """The IBAN came out empty. Unread (the paper prints the vendor's IBAN) or really not printed?"""
    if not master:
        return dict(status=INCONCLUSIVE, seen=[])
    where = [k for k, t in R.items() if master in _alnum(t)]
    if where:
        return dict(status=CONTRADICTED, seen=[], suggest={"iban": master},
                    why=f"IBAN not read by the first OCR, but {', '.join(where)} shows the master IBAN {master}")
    dmg = _damage_verdict(None, master, R, primary)
    if dmg:
        return dmg
    raw = clean_iban(printed_raw)
    frag = raw if (raw and len(raw) >= MIN_PREFIX and iban_length_ok(raw) is False and master.startswith(raw)) \
        else cut_off(master, [primary, *R.values()])
    if frag:
        return dict(status=CONTRADICTED, seen=[], suggest={"iban": master},
                    why=f"IBAN cut off at {frag} ({len(frag)} of {len(master)} characters), "
                        f"the start of the master IBAN {master}")
    return dict(status=INCONCLUSIVE, seen=[])


def _uid_digits(u: str | None) -> str:
    return "".join(c for c in str(u or "") if c.isdigit())


def check_uid(uid: str | None, known: list[str], R: dict[str, str]) -> dict:
    if not uid:
        return dict(status=INCONCLUSIVE, seen=[])
    d = _uid_digits(uid)
    seen = [k for k, t in R.items() if uid in _uids(t)]
    if not seen:  # a born-digital text layer may print it without the CHE prefix pattern
        seen = [k for k, t in R.items() if k == "native" and d and d in re.sub(r"\D", "", t)]
    near = {u for u in known if u and u != uid and Levenshtein.distance(_uid_digits(u), d) <= 1}
    for t in R.values():
        near |= {u for u in _uids(t) if u != uid and uid_valid(u) and Levenshtein.distance(_uid_digits(u), d) <= 1}
    seen_alt = {u: [k for k, t in R.items() if u in _uids(t)] for u in near}
    seen_alt = {u: v for u, v in seen_alt.items() if v}
    st = _verdict(seen, seen_alt)
    out = dict(status=st, seen=seen)
    if st == CONTRADICTED:
        alt = sorted(seen_alt, key=lambda u: (u not in known, u))[0]
        out.update(suggest={"uid": alt}, why=f"OCR engines disagree on the UID: {uid} (first read) vs {alt} "
                                           f"({', '.join(seen_alt[alt])}{', known vendor' if alt in known else ''})")
    return out


def check_amounts(sub, vat, total, R: dict[str, str], qr_amount, vat_rate=None, adj=0.0, rnd=0.0) -> dict:
    """adj, rnd: discount/shipping applied to the VAT base and CHF rounding (extract.adjustments)."""
    vals = {k: v for k, v in (("subtotal", sub), ("vat", vat), ("total", total)) if v is not None}
    if not vals:
        return dict(status=INCONCLUSIVE, seen=[])
    seen_by = {k: [r for r, t in R.items() if _has_amount(v, t)] for k, v in vals.items()}
    if qr_amount is not None and total is not None and abs(qr_amount - total) < 0.005:
        seen_by["total"].append("qr")
    alts: dict[str, set[float]] = {"subtotal": set(), "vat": set(), "total": set()}
    if sub is not None and vat is not None:
        alts["total"].add(round(sub + adj + vat + rnd, 2))
    if total is not None and vat is not None:
        alts["subtotal"].add(round(total - rnd - vat - adj, 2))
    if total is not None and sub is not None:
        alts["vat"].add(round(total - rnd - sub - adj, 2))
    rates = [vat_rate / 100] if vat_rate and vat_rate < 30 else list(SWISS_RATES)
    for r in rates:
        if sub is not None:
            alts["total"].add(round(sub * (1 + r), 2))
        if total is not None:
            alts["subtotal"].add(round(total / (1 + r), 2))
    fixes = {}
    for k, cands in alts.items():
        if k not in vals or seen_by.get(k):
            continue                                       # the extracted value is printed: no misread here
        for c in sorted(cands):
            if abs(c - vals[k]) < 0.005 or c <= 0:
                continue
            where = [r for r, t in R.items() if _has_amount(c, t)]
            if k == "total" and qr_amount is not None and abs(qr_amount - c) < 0.005:
                where.append("qr")
            if where:
                fixes[k] = (c, where)
                break
    if fixes:
        sug = {k: v for k, (v, _) in fixes.items()}
        why = "; ".join(f"{LABEL[k]} read as {vals[k]:.2f}, but {', '.join(w)} shows {v:.2f}"
                        for k, (v, w) in fixes.items())
        return dict(status=CONTRADICTED, seen=sorted({r for v in seen_by.values() for r in v}), suggest=sug,
                    why=why + " (that makes the amounts add up)")
    if all(seen_by[k] for k in vals):
        return dict(status=CONFIRMED, seen=sorted({r for v in seen_by.values() for r in v}))
    return dict(status=INCONCLUSIVE, seen=sorted({r for v in seen_by.values() for r in v}))


# ------------------------------------------------------------------ the document
MANDATORY = ("number", "issued_on", "due_on", "currency", "name", "uid", "iban", "subtotal", "total")


def missing_fields(ext: dict) -> list[str]:
    iss = ext.get("issuer") or {}
    vals = dict(number=ext.get("number"), issued_on=ext.get("issued_on"), due_on=ext.get("due_on"),
                currency=ext.get("currency"), name=iss.get("name"), uid=iss.get("uid"),
                iban=(ext.get("payment") or {}).get("iban"), subtotal=ext.get("subtotal"), total=ext.get("total"))
    return [k for k in MANDATORY if vals[k] in (None, "")]


def confirm(ext: dict, aux: dict | None, rec: dict | None) -> dict:
    aux = aux or {}
    V, _, _ = db()
    R = reads(rec)
    primary = "\n".join(p["text"] for p in (rec or {}).get("pages", []))
    iss = ext.get("issuer") or {}
    uid, iban = iss.get("uid"), clean_iban((ext.get("payment") or {}).get("iban"))
    v = V[V.uid == uid] if uid else V.iloc[0:0]
    master = v.iban.iloc[0] if len(v) and v.iban.iloc[0] else None
    qr = aux.get("qr") or {}
    checks = {
        "iban": check_iban(iban, master, R, qr.get("iban"), primary) if iban else check_unread_iban(aux.get("printed_iban"),
                                                                                            master, R, primary),
        "uid": check_uid(uid, [u for u in V.uid if u], R),
        "amounts": check_amounts(ext.get("subtotal"), aux.get("vat_sum"), ext.get("total"), R, qr.get("amount"),
                                 aux.get("vat_rate"), aux.get("adj_applied") or 0.0, aux.get("rounding") or 0.0),
    }
    miss = missing_fields(ext)
    # a missing field is a misread only when every missing field is one a second read shows (today: the IBAN)
    checks["missing"] = (checks["iban"] if miss == ["iban"] and checks["iban"]["status"] == CONTRADICTED
                         else dict(status=INCONCLUSIVE, seen=[]))
    out: dict = {"reads": sorted(R) + (["qr"] if qr else []), "suggest": {}, "why": {}, "seen": {}}
    for rule, spec in RULES.items():
        if not spec["confirm"]:
            continue
        c = checks[spec["confirm"]]
        out[rule] = c["status"]
        if c["status"] == CONTRADICTED:
            out["why"][rule] = c["why"]
            out["suggest"].update(c["suggest"])
    for ck, c in checks.items():
        out["seen"][ck] = c.get("seen", [])
    return out


def for_doc(doc_id: str, ext: dict, aux: dict | None) -> dict:
    """Confirmation from the OCR cache when it exists (always current), else what extract_doc cached."""
    from . import ingest
    p = ingest.cache_path(doc_id)
    if p.exists():
        return confirm(ext, aux, ingest.load(doc_id))
    return (aux or {}).get("confirm") or {}
