"""Fixes found by the dual-OCR cross-check on test."""
import pathlib

root = pathlib.Path(__file__).resolve().parent.parent / "elsinore"
f = root / "extract.py"
s = f.read_text(encoding="utf-8")
pairs = [
    # 1. 'l' followed by a consonant at word start is an OCR'd capital I ("l'lndustrie" -> "l'Industrie")
    ('''    s = re.sub(r"S\\.àr\\.l\\.", "S.à r.l.", s)
    return s''',
     '''    s = re.sub(r"S\\.àr\\.l\\.", "S.à r.l.", s)
    s = re.sub(r"(?<=['’])l(?=[bcdfghjkmnpqrstvwxz])", "I", s)  # l'lndustrie
    return s'''),
    # 2. RF reference continuation: contiguous runs right after the base first (skipping a group is a last resort)
    ('''            trials = [base] + [base + "".join(cont[i:j]) for i in range(len(cont)) for j in range(i + 1, len(cont) + 1)]
            ok = [t for t in trials if 5 <= len(t) <= 25 and _rf_ok(t)]
            if ok:''',
     '''            prefix = [base] + [base + "".join(cont[:j]) for j in range(1, len(cont) + 1)]
            ok = [t for t in prefix if 5 <= len(t) <= 25 and _rf_ok(t)]
            if not ok:
                trials = [base + "".join(cont[i:j]) for i in range(1, len(cont)) for j in range(i + 1, len(cont) + 1)]
                ok = [t for t in trials if 5 <= len(t) <= 25 and _rf_ok(t)]
            if ok:'''),
    # 3. zip glued to the city ("1100 Wien"), and the zip-recovery regex must not run across lines/tokens
    ('''    if city and not c:
        city = prefer_accented(extend_canton(city, zip_, text), primary_text(rec))
    if not zip_ and city:
        zc = Counter(m.group(1) for m in re.finditer(rf"(?:[A-Z]{{1,2}}-)?(\\d{{4,5}})\\s+{re.escape(city)}\\b", text)''',
     '''    if city and not c:
        mz = re.fullmatch(r"(?:[A-Z]{1,2}-)?(\\d{4,5}(?:-\\d{3})?)\\s+(\\D.+)", city.strip())
        if mz:
            city = mz.group(2)
            if not zip_:
                zip_, src["issuer.zip"] = mz.group(1), "split-city"
        city = prefer_accented(extend_canton(city, zip_, text), primary_text(rec))
    if not zip_ and city:
        zc = Counter(m.group(1) for m in re.finditer(rf"(?<![\\w.-])(?:[A-Z]{{1,2}}-)?(\\d{{4,5}})[ \\t]+{re.escape(city)}\\b", text)'''),
    # 4. table/stacked labels
    ('''_L_ISSUE = re.compile(r"(?i)émission|emission|emissione|facturation|rechnungsdatum|issue|invoice date|fattura|"''',
     '''_L_ISSUE = re.compile(r"(?i)émission|emission|emissione|facturation|rechnungsdatum|issue|invoice date|fattura|"
                      r"data (?:del )?documento|belegdatum|document date|date du document|dokumentdatum|"'''),
    ('''_L_DUE = re.compile(r"(?i)échéance|echeance|scadenza|fällig|due|zahlbar bis|vervaldatum|vencimento|eräpäivä")''',
     '''_L_DUE = re.compile(r"(?i)échéance|echeance|scadenza|fällig|due|zahlbar bis|vervaldatum|vencimento|eräpäivä|"
                    r"pagabile entro|payable (?:by|until)|payable jusqu|à payer|zahlbar innert")'''),
    # 5. QR message number is exact; prefer it when it has the invoice-number format
    ('''    if not (number and _NUM_FMT.fullmatch(number)):
        cand = qr_number''',
     '''    if qr_number and _NUM_FMT.fullmatch(qr_number) and number != qr_number:
        number, src["number"] = qr_number, "qr"
    if not (number and _NUM_FMT.fullmatch(number)):
        cand = qr_number'''),
    # 6. terms consistency: issue + N days must equal the printed due date
    ('''    if due is None and lab_due:
        due, src["due_on"] = lab_due, "regex-label"''',
     '''    if due is None and lab_due:
        due, src["due_on"] = lab_due, "regex-label"
    n_terms = terms_days(sp.get("payment_terms")) or terms_days(text)
    if issued and due and n_terms and (due - issued).days != n_terms:
        import datetime as _dt
        printed = {d for d in (parse_date(m.group(0)) for m in re.finditer(_DATE_PAT, text)) if d}
        want = due - _dt.timedelta(days=n_terms)
        if want in printed and want not in lay["service"]:
            issued, src["issued_on"] = want, f"terms-consistency({n_terms}d)"'''),
]
for old, new in pairs:
    assert old in s, old[:100]
    s = s.replace(old, new, 1)
f.write_text(s, encoding="utf-8")
print("patched")
