"""Turn stage-3 audit features into named checks and a status per field (green / amber / red).

Nothing here decides anything new: every check reads a feature that `elsinore.audit.audit` computed,
and hard checks are exactly the rules `audit.hard_flags` uses for the not_pay fast path.
"""
from __future__ import annotations

import json
import math

import pandas as pd

from elsinore import audit, config

FIELDS = [  # key, label, group
    ("number", "Invoice number", "invoice"),
    ("issued_on", "Issue date", "invoice"),
    ("due_on", "Due date", "invoice"),
    ("currency", "Currency", "invoice"),
    ("issuer.name", "Vendor name", "vendor"),
    ("issuer.uid", "Vendor UID", "vendor"),
    ("issuer.address.street", "Street", "vendor"),
    ("issuer.address.house_number", "House no.", "vendor"),
    ("issuer.address.zip", "ZIP", "vendor"),
    ("issuer.address.city", "City", "vendor"),
    ("issuer.address.country", "Country", "vendor"),
    ("subtotal", "Subtotal", "amounts"),
    ("vat", "VAT", "amounts"),
    ("total", "Total", "amounts"),
    ("payment.iban", "IBAN", "payment"),
    ("payment.reference", "Reference", "payment"),
    ("recipient", "Bill-to", "payment"),
]
SCHEMA_KEYS = {k for k, _, _ in FIELDS} - {"vat", "recipient"}
MISSING_TO_FIELD = {"number": "number", "issued_on": "issued_on", "due_on": "due_on", "currency": "currency",
                    "name": "issuer.name", "uid": "issuer.uid", "iban": "payment.iban", "subtotal": "subtotal",
                    "total": "total"}


def get(d: dict, key: str):
    for part in key.split("."):
        if not isinstance(d, dict):
            return None
        d = d.get(part)
    return d


def _nan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def _v(F, k):
    x = F.get(k)
    return None if _nan(x) else x


def field_values(ext: dict, aux: dict) -> list[dict]:
    src = aux.get("sources") or {}
    out = []
    for key, label, group in FIELDS:
        if key == "vat":
            val = aux.get("vat_sum")
            source = "apertus" if val is not None else None
        elif key == "recipient":
            val = aux.get("recipient_name_snapped") or aux.get("recipient_name")
            source = "apertus" if val else None
        else:
            val = get(ext, key)
            s = src.get(key.replace("address.", "")) or src.get(key)
            source = s or ("apertus" if val not in (None, "") else None)
        out.append(dict(key=key, label=label, group=group, value=val, source=_source_label(source)))
    return out


def _source_label(s) -> str | None:
    if not s:
        return None
    s = str(s)
    if s.startswith("qr"):
        return "QR-bill"
    if "layout" in s:
        return "layout"
    if "regex" in s or "label" in s:
        return "regex"
    if "terms" in s or "computed" in s:
        return "computed"
    if "rescue" in s or "tess" in s:
        return "rescue OCR"
    return "Apertus"


def vendor_context(ext: dict) -> dict:
    """Master-data rows the checks compared against (shown to the reviewer and to the explainer)."""
    V, B, P = audit.db()
    uid = get(ext, "issuer.uid")
    iban = (get(ext, "payment.iban") or "").replace(" ", "")
    ctx = {}
    v = V[V.uid == uid] if uid else V.iloc[0:0]
    if len(v):
        r = v.iloc[0]
        ctx["vendor_master"] = {k: (None if pd.isna(r[k]) else r[k]) for k in
                                ("name", "uid", "iban", "street", "house_number", "zip", "city", "country")}
        h = P[P.vendor_key == r.vendor_key]
        ctx["paid_history"] = {"n": int(len(h)), "last": h.sort_values("issued_on").tail(3)[
            ["invoice_number", "issued_on", "total"]].to_dict("records")}
    o = V[V.iban == iban] if iban else V.iloc[0:0]
    if len(o) and (not len(v) or o.iloc[0].vendor_key != v.iloc[0].vendor_key):
        ctx["iban_owner"] = {"name": o.iloc[0]["name"], "uid": o.iloc[0]["uid"]}
    bl = B[(B.uid == uid) | (B.iban == iban)] if (uid or iban) else B.iloc[0:0]
    if len(bl):
        ctx["blacklist"] = bl.head(2)[["name", "uid", "iban", "reason"]].to_dict("records")
    return json.loads(json.dumps(ctx, default=str))


SHORT = {  # what a failing check means for the field, for the tag drawn on the page
    "mandatory": "missing", "vendor_known": "unknown vendor", "uid_checksum": "bad check digit",
    "iban_checksum": "bad check digits", "blacklist": "blacklisted", "iban_master": "not the master IBAN",
    "iban_owner": "another vendor's IBAN", "duplicate": "already paid", "vat_sum": "sum ≠ total",
    "vat_rate": "VAT rate not Swiss", "decimal_shift": "decimal shift", "dates": "due before issue",
    "qr_amount": "≠ QR-bill amount", "qr_iban": "≠ QR-bill IBAN", "recipient": "wrong addressee",
    "vat_vs_rate": "≠ printed rate", "batch_dup": "duplicate in batch", "address_master": "≠ master address",
    "instructions": "unusual instructions", "vat_id": "VAT number fails check", "reverse_charge": "VAT despite reverse charge",
}


FAIL = {  # the finding in plain words, for the verdict, the ledger and the checklist
    "mandatory": "A mandatory field is not printed", "vendor_known": "This vendor is not in the company register",
    "uid_checksum": "The vendor UID fails its check digit", "iban_checksum": "The IBAN fails its check digits",
    "blacklist": "The vendor is on the blacklist", "iban_master": "The IBAN is not the one registered for this vendor",
    "iban_owner": "The IBAN belongs to a different vendor", "duplicate": "This invoice number was already paid",
    "vat_sum": "Subtotal plus VAT does not equal the total", "vat_rate": "The implied VAT rate is not a Swiss rate",
    "decimal_shift": "The total is decimal-shifted against the subtotal", "dates": "The due date is before the issue date",
    "qr_amount": "The QR-bill amount differs from the printed total", "qr_iban": "The QR-bill IBAN differs from the printed IBAN",
    "recipient": "The invoice is not addressed to Elsinore Research AG", "vat_vs_rate": "The VAT amount does not match the printed rate",
    "batch_dup": "The same vendor and number appear in another document", "address_master": "The vendor address differs from master data",
    "instructions": "The invoice asks for unusual payment instructions",
    "vat_id": "The vendor's VAT number fails its check digit",
    "reverse_charge": "The invoice mentions reverse charge or an exemption but still charges VAT",
}


def build_checks(F: dict, ext: dict, aux: dict, ctx: dict, conf: dict | None = None) -> list[dict]:
    """Ordered checklist. status: pass | fail | warn | na. hard=True means a not_pay fast-path rule."""
    C = []

    def add(cid, label, status, fields, detail="", hard=False, rule=None):
        C.append(dict(id=cid, label=label, short=SHORT.get(cid, label), fail=FAIL.get(cid, label), status=status, fields=fields,
                      detail=detail, hard=hard, rule=rule))

    miss = [k for k in MISSING_TO_FIELD if F.get(f"missing_{k}") == 1]
    add("mandatory", "Mandatory fields present", "fail" if miss else "pass",
        [MISSING_TO_FIELD[k] for k in miss], ("missing: " + ", ".join(miss)) if miss else "9 of 9 present",
        hard=True, rule="missing_field")

    uid = get(ext, "issuer.uid")
    vk = _v(F, "vendor_known")
    add("vendor_known", "Vendor UID in master data",
        "na" if not uid else ("pass" if vk == 1 else "fail"), ["issuer.uid"],
        (f"{ctx['vendor_master']['name']}" if ctx.get("vendor_master") else
         ("UID not registered" if uid else "no UID printed")), hard=True, rule="unknown_vendor")

    uv = _v(F, "uid_valid")
    add("uid_checksum", "UID check digit (mod 11)", "na" if uv is None else ("pass" if uv == 1 else "fail"),
        ["issuer.uid"], uid or "", hard=True, rule="uid_invalid")
    iv = _v(F, "iban_valid")
    add("iban_checksum", "IBAN check digits (ISO 7064)", "na" if iv is None else ("pass" if iv == 1 else "fail"),
        ["payment.iban"], get(ext, "payment.iban") or "", hard=True, rule="iban_invalid")

    bl = [(k, f) for k, f in (("bl_uid", "issuer.uid"), ("bl_iban", "payment.iban"), ("bl_name", "issuer.name"))
          if F.get(k) == 1]
    reason = (ctx.get("blacklist") or [{}])[0].get("reason") if bl else ""
    add("blacklist", "Not on the blacklist", "fail" if bl else "pass", [f for _, f in bl],
        (f"matched on {', '.join(k[3:] for k, _ in bl)}" + (f": {reason}" if reason else "")) if bl
        else f"closest name similarity {F.get('bl_name_sim', 0):.2f}", hard=True, rule="bl_*")

    im = _v(F, "iban_mismatch")
    master_iban = (ctx.get("vendor_master") or {}).get("iban")
    add("iban_master", "IBAN matches vendor master", "na" if im is None else ("fail" if im == 1 else "pass"),
        ["payment.iban"], f"master: {master_iban}" if master_iban else "no IBAN on file", hard=True,
        rule="iban_mismatch")
    io = F.get("iban_of_other_vendor") == 1
    owner = ctx.get("iban_owner") or {}
    add("iban_owner", "IBAN not registered to another vendor", "fail" if io else "pass", ["payment.iban"],
        f"registered to {owner.get('name')}" if io and owner else "", hard=True, rule="iban_of_other_vendor")

    dup = F.get("dup_exact") == 1 or F.get("dup_norm") == 1
    add("duplicate", "Not already paid", "fail" if dup else "pass", ["number"],
        f"invoice {get(ext, 'number')} is in paid_invoices" if dup else
        f"{int(F.get('hist_n') or 0)} earlier invoices from this vendor", hard=True, rule="dup_exact/dup_norm")

    err = _v(F, "vat_sum_err")
    add("vat_sum", "Subtotal + VAT = total", "na" if err is None else ("fail" if F.get("vat_arith_bad") == 1 else "pass"),
        ["subtotal", "vat", "total"], "" if err is None else f"difference {err:.2f}", hard=True, rule="vat_arith_bad")
    vi = _v(F, "vat_implied")
    juris = F.get("x_jurisdiction") or ""
    local = juris not in ("", "CH", "LI") and _v(F, "x_vat_rate_dist_local") is not None
    add("vat_rate", f"Implied VAT rate is a {juris} rate" if local else "Implied VAT rate is a Swiss rate", "na" if vi is None else ("fail" if F.get("vat_rate_bad") == 1 else "pass"),
        ["subtotal", "total"], "" if vi is None else f"implied {vi:.2%}", hard=True, rule="vat_rate_bad")
    add("decimal_shift", "No decimal shift in the total", "na" if vi is None else
        ("fail" if F.get("decimal_shift") == 1 else "pass"), ["total", "subtotal"],
        "" if vi is None else f"total / subtotal = {F.get('ratio_total_sub'):.3f}", hard=True, rule="decimal_shift")
    td = _v(F, "terms_days")
    add("dates", "Due date on or after issue date", "na" if td is None else
        ("fail" if F.get("due_before_issue") == 1 else "pass"), ["due_on", "issued_on"],
        "" if td is None else f"payment term {int(td)} days", hard=True, rule="due_before_issue")

    # ---- soft signals: shown amber, they feed TabPFN but do not force a decision
    qa = _v(F, "qr_amount_mismatch")
    qr_amt = ((aux.get("qr") or {}).get("amount"))
    add("qr_amount", "QR-bill amount = printed total", "na" if qa is None else ("warn" if qa == 1 else "pass"),
        ["total"], f"QR amount {qr_amt}" if qa is not None else "no QR-bill")
    qi = _v(F, "qr_iban_vs_printed")
    add("qr_iban", "QR-bill IBAN = printed IBAN", "na" if qi is None else ("warn" if qi == 1 else "pass"),
        ["payment.iban"], "")
    rs = _v(F, "recipient_sim")
    add("recipient", f"Addressed to {config.BUYER_NAME}", "na" if rs is None else ("warn" if rs < 0.85 else "pass"),
        ["recipient"], "" if rs is None else f"name similarity {rs:.2f}")
    vr = _v(F, "vat_rate_vs_amount_err")
    add("vat_vs_rate", "VAT amount matches printed rate", "na" if vr is None else ("warn" if vr > 0.002 else "pass"),
        ["vat"], "" if vr is None else f"relative error {vr:.4f}")
    cd = F.get("corpus_dup", 0) or 0
    add("batch_dup", "Unique in this batch", "warn" if cd > 0 else "pass", ["number"],
        f"{int(cd)} other document(s) with the same vendor + number" if cd > 0 else "")
    am = [f for f in ("street", "house_number", "zip", "city", "country") if F.get(f"vendor_{f}_mismatch") == 1]
    add("address_master", "Vendor address matches master data",
        "na" if F.get("vendor_known") != 1 else ("warn" if am else "pass"),
        [f"issuer.address.{f}" for f in am], ("differs: " + ", ".join(am)) if am else "")
    vid = F.get("x_vat_id") or ""
    if vid:  # a foreign VAT number printed for the vendor (Swiss UIDs are checked above)
        ok = _v(F, "x_vat_id_valid")
        add("vat_id", "Vendor VAT number has a valid check digit", "na" if ok is None else ("pass" if ok == 1 else "warn"),
            [], vid + ("" if ok is not None else " (no check digit for this country)"))
    if F.get("x_reverse_charge") == 1:
        add("reverse_charge", "No VAT charged under reverse charge or exemption",
            "warn" if (vi or 0) > 0.005 else "pass", ["vat"], "the invoice mentions reverse charge or an exemption")
    ui = F.get("unusual_instr") == 1
    add("instructions", "No unusual payment instructions", "warn" if ui else "pass", [],
        (aux.get("unusual_instructions") or "")[:140])
    if conf:
        second_read(C, conf)
    return C


READ_NAMES = {"native": "text layer", "ocr2": "Tesseract", "zoom": "zoomed re-read", "qr": "QR-bill"}


def second_read(C: list[dict], conf: dict) -> None:
    """Mark each failed hard-rule check with what a second read of the page says (elsinore/confirm.py):
    confirmed (the paper prints the value) or contradicted (a misread: amber, a person checks the suggestion)."""
    from elsinore.audit import RULES
    for c in C:
        if c["status"] != "fail" or not c.get("rule"):
            continue
        rules = [r for r in RULES if r == c["rule"] or (c["rule"] == "bl_*" and r.startswith("bl_"))
                 or r in c["rule"].split("/")]
        st = [conf.get(r) for r in rules if conf.get(r)]
        if "contradicted" in st:
            r = next(r for r in rules if conf.get(r) == "contradicted")
            sug = ", ".join(f"{k} {v}" for k, v in (conf.get("suggest") or {}).items())
            c.update(status="warn", second_read="contradicted", fail="Possible misread: " + c["fail"],
                     detail=(conf.get("why") or {}).get(r, "") + (f" · suggested: {sug}" if sug else ""))
        elif st and all(s == "confirmed" for s in st):
            kind = RULES[rules[0]]["confirm"]
            seen = [READ_NAMES.get(s, s) for s in (conf.get("seen") or {}).get(kind, [])]
            how = (f"confirmed by {len(seen) + 1} reads ({', '.join(['first read'] + seen)})" if seen
                   else "confirmed by a second read")
            c.update(second_read="confirmed", detail=(c["detail"] + " · " if c["detail"] else "") + how)
        elif st:
            c["second_read"] = "inconclusive"


def field_status(fields: list[dict], checks: list[dict]) -> dict:
    st = {f["key"]: dict(status="ok" if f["value"] not in (None, "") else "empty", checks=[]) for f in fields}
    rank = {"empty": 0, "ok": 1, "warn": 2, "fail": 3}
    for c in checks:
        if c["status"] not in ("fail", "warn"):
            continue
        for k in c["fields"]:
            if k not in st:
                continue
            st[k]["checks"].append(c["id"])
            if rank[c["status"]] > rank[st[k]["status"]]:
                st[k]["status"] = c["status"]
    for c in checks:  # passing checks also attach, so the reviewer sees why a field is green
        if c["status"] == "pass":
            for k in c["fields"]:
                if k in st and c["id"] not in st[k]["checks"]:
                    st[k].setdefault("passed", []).append(c["id"])
    return st


# ------------------------------------------------------------------ ground truth (train split only)
_GT = None


def ground_truth(doc_id: str) -> dict | None:
    global _GT
    if _GT is None:
        try:
            df = pd.read_csv(config.TRAIN_CSV)
            _GT = {r.id: (json.loads(r.extraction), r.disposition) for r in df.itertuples()}
        except Exception:
            _GT = {}
    if doc_id not in _GT:
        return None
    ext, disp = _GT[doc_id]
    return dict(extraction=ext, disposition=disp)


def compare_gt(ext: dict, gt: dict) -> dict:
    out = {}
    for k in SCHEMA_KEYS:
        a, b = get(ext, k), get(gt["extraction"], k)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            ok = abs(float(a) - float(b)) < 0.005
        else:
            ok = (a or None) == (b or None)
        out[k] = dict(match=bool(ok), truth=b)
    return out
