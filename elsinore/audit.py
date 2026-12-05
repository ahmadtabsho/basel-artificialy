"""Stage 3 - Deterministic SQL + accounting audit.

Turns (extraction, aux evidence, elsinore.sqlite) into
  * a numeric feature vector for TabPFN (stage 4), and
  * a list of human-readable findings ("violations") for the audit trail (stage 5).

Nothing here is learned; every feature is reproducible from the database and the document.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sqlite3
from collections import Counter
from functools import lru_cache

import numpy as np
import pandas as pd
from rapidfuzz import fuzz

from . import config, taxid
from .normalize import clean_iban, iban_length_ok, iban_valid, squash, uid_valid

VAT_RATES = (0.0, 0.026, 0.025, 0.038, 0.037, 0.077, 0.081)  # CH rates (2018-2023 and 2024+)


@lru_cache(maxsize=1)
def db():
    con = sqlite3.connect(config.SQLITE_PATH)
    V = pd.read_sql("select * from vendors", con)
    B = pd.read_sql("select * from blacklist", con)
    P = pd.read_sql("select * from paid_invoices", con)
    P["issued_dt"] = pd.to_datetime(P.issued_on)
    P["num_norm"] = P.invoice_number.map(norm_number)
    return V, B, P


@lru_cache(maxsize=8)
def _norm_ids(ids: tuple) -> frozenset:
    return frozenset(t for t in (taxid.norm_tax_id(x) for x in ids if x) if t)


def norm_number(s) -> str:
    """'0002/2024' == '2/2024', '00015' == '15' - catches re-formatted duplicates."""
    if not s:
        return ""
    parts = re.findall(r"[A-Za-z]+|\d+", str(s))
    return "-".join(p.lstrip("0") or "0" if p.isdigit() else p.upper() for p in parts)


def _sim(a, b) -> float:
    if not a or not b:
        return np.nan
    return fuzz.ratio(squash(a), squash(b)) / 100.0


def _d(s):
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _f(x):
    return np.nan if x is None else float(x)


def audit(ext: dict, aux: dict | None = None, corpus_keys: Counter | None = None) -> tuple[dict, list[str]]:
    V, B, P = db()
    aux = aux or {}
    F: dict[str, float] = {}
    why: list[str] = []
    iss = ext.get("issuer") or {}
    adr = iss.get("address") or {}
    pay = ext.get("payment") or {}
    name, uid, iban = iss.get("name"), iss.get("uid"), clean_iban(pay.get("iban"))
    number, total, sub = ext.get("number"), ext.get("total"), ext.get("subtotal")
    cur = ext.get("currency")
    vid = aux.get("issuer_vat_id") or None          # vendor's own VAT number when it is not a Swiss UID

    # ---------------- completeness
    req = {"number": number, "issued_on": ext.get("issued_on"), "due_on": ext.get("due_on"), "currency": cur,
           "name": name, "uid": uid, "iban": iban, "subtotal": sub, "total": total}
    if config.ACCEPT_FOREIGN_VAT_ID and not uid and vid and vid.get("valid"):
        req["uid"] = vid["id"]                       # policy: a valid foreign VAT number counts as the tax id
    for k, v in req.items():
        F[f"missing_{k}"] = float(v in (None, ""))
    F["n_missing"] = sum(F[f"missing_{k}"] for k in req)
    if F["n_missing"]:
        why.append("missing mandatory field(s): " + ", ".join(k for k in req if F[f"missing_{k}"]))

    # ---------------- blacklist
    tid = taxid.norm_tax_id(uid) if uid else None
    F["bl_uid"] = float(bool(uid) and (uid in set(B.uid) or (tid is not None and tid in _norm_ids(tuple(B.uid)))))
    F["bl_iban"] = float(bool(iban) and iban in set(B.iban))
    F["bl_name_sim"] = max((_sim(name, n) for n in B.name), default=0.0) if name else 0.0
    F["bl_name"] = float(F["bl_name_sim"] >= 0.92)
    for k in ("bl_uid", "bl_iban", "bl_name"):
        if F[k]:
            row = B[(B.uid == uid) | (B.iban == iban) | (B.name.map(lambda n: _sim(n, name) >= 0.92))].head(1)
            why.append(f"blacklisted ({k[3:]}): {row.reason.iloc[0] if len(row) else '?'}")

    # ---------------- vendor master data
    v = V[V.uid == uid] if uid else V.iloc[0:0]
    if uid and not len(v) and tid:
        v = V[V.uid.map(lambda u: taxid.norm_tax_id(u) if u else None) == tid]
    F["vendor_known"] = float(len(v) > 0)
    by_iban = V[V.iban == iban] if iban else V.iloc[0:0]
    F["iban_registered_any"] = float(len(by_iban) > 0)
    F["iban_of_other_vendor"] = float(len(by_iban) > 0 and (len(v) == 0 or by_iban.vendor_key.iloc[0] != v.vendor_key.iloc[0]))
    if F["iban_of_other_vendor"]:
        why.append("IBAN belongs to a different vendor in master data")
    name_sims = V.name.map(lambda n: _sim(n, name) if n else 0.0) if name else pd.Series([0.0])
    F["best_vendor_name_sim"] = float(np.nanmax(name_sims.values)) if len(name_sims) else 0.0
    if len(v):
        r = v.iloc[0]
        vk = int(r.vendor_key)
        F["vendor_name_known"] = float(r["name"] is not None)
        F["vendor_name_sim"] = _sim(name, r["name"]) if r["name"] else np.nan
        F["vendor_name_exact"] = float(r["name"] == name) if r["name"] else np.nan
        F["vendor_iban_known"] = float(r.iban is not None)
        F["iban_mismatch"] = float(r.iban is not None and r.iban != iban)
        if F["iban_mismatch"] == 1:
            why.append(f"IBAN differs from vendor master ({r.iban})")
        for fld in ("street", "house_number", "zip", "city", "country"):
            known = r[fld] is not None
            F[f"vendor_{fld}_mismatch"] = float(known and squash(r[fld]) != squash(adr.get(fld))) if known else np.nan
        F["n_master_fields_known"] = float(sum(r[f] is not None for f in ("name", "iban", "street", "house_number", "zip", "city", "country")))
    else:
        vk = None
        if uid:
            why.append("issuer UID not in vendor master data (unknown vendor)")
        # name-only match: a known vendor's name under an unknown UID is a classic impersonation
        F["name_matches_known_vendor_other_uid"] = float(F["best_vendor_name_sim"] >= 0.92)
        for k in ("vendor_name_known", "vendor_name_sim", "vendor_name_exact", "vendor_iban_known", "iban_mismatch",
                  "vendor_street_mismatch", "vendor_house_number_mismatch", "vendor_zip_mismatch",
                  "vendor_city_mismatch", "vendor_country_mismatch", "n_master_fields_known"):
            F[k] = np.nan
    F.setdefault("name_matches_known_vendor_other_uid", 0.0)

    # ---------------- payment history / duplicates
    issued, due = _d(ext.get("issued_on")), _d(ext.get("due_on"))
    h = P[P.vendor_key == vk] if vk is not None else P.iloc[0:0]
    F["hist_n"] = float(len(h))
    F["dup_exact"] = float(bool(number) and (h.invoice_number == number).any())
    F["dup_norm"] = float(bool(number) and (h.num_norm == norm_number(number)).any())
    if F["dup_exact"] or F["dup_norm"]:
        why.append(f"invoice {number} already paid to this vendor")
    same_amt = h[(total is not None) & (np.abs(h.total - (total or 0)) < 0.01)] if total is not None else h.iloc[0:0]
    F["dup_amount"] = float(len(same_amt) > 0)
    F["dup_amount_30d"] = float(bool(issued) and len(same_amt) > 0 and
                                (np.abs((same_amt.issued_dt - pd.Timestamp(issued)).dt.days) <= 30).any())
    F["dup_same_date"] = float(bool(issued) and (h.issued_on == str(issued)).any())
    if len(h) and total:
        med = h.total.median()
        F["amt_log_ratio_median"] = math.log10(max(total, 0.01) / max(med, 0.01))
        F["amt_ratio_max"] = total / max(h.total.max(), 0.01)
        F["cur_not_in_history"] = float(cur is not None and cur not in set(h.currency))
        if issued:
            dd = (pd.Timestamp(issued) - h.issued_dt).dt.days
            F["days_since_last_paid"] = float(dd[dd >= 0].min()) if (dd >= 0).any() else np.nan
            F["days_before_first_paid"] = float(max(0, (h.issued_dt.min() - pd.Timestamp(issued)).days))
            F["n_paid_same_month"] = float(((h.issued_dt.dt.year == issued.year) & (h.issued_dt.dt.month == issued.month)).sum())
        nums = [int(m) for m in (re.findall(r"\d+", n)[0] for n in h.invoice_number if re.findall(r"\d+", n))]
    else:
        for k in ("amt_log_ratio_median", "amt_ratio_max", "cur_not_in_history", "days_since_last_paid",
                  "days_before_first_paid", "n_paid_same_month"):
            F[k] = np.nan
    F["corpus_dup"] = float(corpus_keys[(uid, norm_number(number))] - 1) if corpus_keys is not None and uid and number else 0.0
    if F["corpus_dup"] > 0:
        why.append("same vendor+invoice number appears in another submitted document")

    # ---------------- accounting integrity
    F["total"] = _f(total)
    F["log_total"] = math.log10(total) if total and total > 0 else np.nan
    # Real invoices: discount / shipping lines change the VAT base, a CHF rounding line changes the total
    # (extract.adjustments). Absent on every training invoice, where net = subtotal and gross = total exactly.
    adj, rnd = aux.get("adj_applied") or 0.0, aux.get("rounding") or 0.0
    base_all = sum(a["amount"] for a in aux.get("adjustments") or [] if a["kind"] in ("discount", "charge", "other"))
    net = (sub + adj) if sub else sub
    gross = (total - rnd) if total else total
    F["ratio_total_sub"] = (gross / net) if gross and net else np.nan
    rt = F["ratio_total_sub"]
    F["vat_implied"] = rt - 1 if not np.isnan(rt) else np.nan
    F["vat_rate_dist"] = min(abs((rt - 1) - r) for r in VAT_RATES) if not np.isnan(rt) else np.nan
    F["decimal_shift"] = float(not np.isnan(rt) and (rt > 5 or rt < 0.2))
    F["total_lt_sub"] = float(not np.isnan(rt) and rt < 0.999)
    if F["decimal_shift"]:
        why.append(f"total/subtotal ratio {rt:.2f} (decimal shift)")
    vat_sum = aux.get("vat_sum")
    F["vat_sum_err"] = abs((net or 0) + vat_sum - gross) if (vat_sum is not None and total and sub) else np.nan
    F["vat_sum_err_rel"] = F["vat_sum_err"] / total if total and not np.isnan(F["vat_sum_err"]) else np.nan
    vr = aux.get("vat_rate")
    F["vat_rate_printed"] = _f(vr) if vr is not None and vr < 30 else np.nan
    F["vat_rate_vs_amount_err"] = (abs(net * vr / 100 - vat_sum) / max(total or sub, 1) if (vr and sub and vat_sum is not None
                                   and len(aux.get("vat_amounts") or []) <= 1) else np.nan)
    ls = aux.get("line_sum")
    F["line_sum_err_rel"] = (min(abs(ls - sub), abs(ls - (sub - base_all)) if base_all else abs(ls - sub)) / max(sub, 1)
                             if (ls and sub) else np.nan)
    if not np.isnan(F["vat_rate_vs_amount_err"]) and F["vat_rate_vs_amount_err"] > 0.002:
        why.append("VAT amount inconsistent with printed rate")
    # Swiss cash rounding: a CHF total rounded to 5 Rappen without a printed rounding line is off by up to 2.5 Rp.
    # (No training invoice has an error between 1 and 3 Rappen, so this changes nothing there.)
    F["x_rounding_implicit"] = float(cur == "CHF" and not rnd and not np.isnan(F["vat_sum_err"])
                                     and 0.011 < F["vat_sum_err"] <= 0.0251 and abs(total * 20 - round(total * 20)) < 1e-6)
    F["vat_arith_bad"] = float(not np.isnan(F["vat_sum_err"]) and F["vat_sum_err"] > 0.011
                               and not F["x_rounding_implicit"])  # > 1 cent
    if adj or rnd:
        why.append("amounts add up with " + ", ".join(f"{a['label']}" for a in aux["adjustments"]
                                                      if a["kind"] != "deposit"))
    if F["x_rounding_implicit"]:
        why.append(f"total rounded to 5 Rappen (difference {F['vat_sum_err']:.2f})")
    if F["vat_arith_bad"]:
        why.append(f"subtotal + VAT != total (off by {F['vat_sum_err']:.2f})")
    F["vat_rate_bad"] = float(not np.isnan(F["vat_rate_dist"]) and F["vat_rate_dist"] > 0.019)
    if F["vat_rate_bad"]:
        why.append(f"implied VAT rate {F['vat_implied']:.3%} is not a Swiss VAT rate (or mix)")

    # ---------------- VAT outside Switzerland. Facts named x_* go to people and the audit trail, not to the model.
    juris = taxid.jurisdiction(uid, vid, adr.get("country"), iban)
    F["x_jurisdiction"] = juris or ""
    F["x_vat_id"] = taxid.format_id(vid["id"]) if vid else ""
    F["x_vat_id_valid"] = float(vid["valid"]) if vid and vid.get("valid") is not None else np.nan
    rc = bool(aux.get("reverse_charge"))
    F["x_reverse_charge"] = float(rc)
    F["x_vat_rate_dist_local"] = np.nan
    if juris and juris not in ("CH", "LI") and not np.isnan(rt):
        rates = taxid.vat_rates(juris)
        pos = [r for r in rates if r > 0]
        d = min(abs((rt - 1) - r) for r in rates) if rates else np.nan
        if pos and len(aux.get("vat_amounts") or []) > 1 and min(pos) - 0.005 <= rt - 1 <= max(pos) + 0.005:
            d = 0.0                                   # several rates on one invoice: the blend lies between them
        F["x_vat_rate_dist_local"] = d
        if F["vat_rate_bad"] and not np.isnan(d) and d <= 0.019:
            F["vat_rate_bad"] = 0.0                   # a German 19 % or Italian 22 % is right for that vendor
            why[:] = [w for w in why if not w.startswith("implied VAT rate")]
            why.append(f"VAT {F['vat_implied']:.1%} matches {juris} rates (vendor has no Swiss UID)")
        elif not F["vat_rate_bad"] and not np.isnan(d) and d > 0.019:
            why.append(f"VAT {F['vat_implied']:.1%} is a Swiss rate, but the vendor shows no Swiss UID and looks {juris}-based")
    if rc and not np.isnan(rt) and rt - 1 > 0.005:
        why.append("invoice mentions reverse charge or VAT exemption but still charges VAT")
    if juris and juris not in ("CH", "LI") and not rc and not np.isnan(rt) and abs(rt - 1) < 0.001:
        why.append(f"{juris} vendor charges no VAT and gives no reason (reverse charge, export, exemption)")
    if vid and vid.get("valid") is False:
        why.append(f"vendor VAT number {F['x_vat_id']} fails its check digit")

    # ---------------- identifiers
    F["iban_valid"] = _f(iban_valid(iban))
    F["iban_len_ok"] = _f(iban_length_ok(iban))
    F["uid_valid"] = _f(uid_valid(uid))
    if F["iban_valid"] == 0:
        why.append("IBAN checksum invalid")
    if F["uid_valid"] == 0:
        why.append("UID checksum invalid")
    ctry = adr.get("country")
    F["iban_country_ne_issuer"] = float(bool(iban) and bool(ctry) and iban[:2] != ctry)
    F["foreign_issuer"] = float(bool(ctry) and ctry not in ("CH", "LI"))
    F["eur"] = float(cur == "EUR")

    # ---------------- dates
    F["terms_days"] = float((due - issued).days) if issued and due else np.nan
    F["due_before_issue"] = float(bool(issued and due) and due < issued)
    F["issue_year"] = float(issued.year + (issued.timetuple().tm_yday / 366)) if issued else np.nan
    F["issue_weekday"] = float(issued.weekday()) if issued else np.nan
    if F["due_before_issue"]:
        why.append("due date before issue date")

    # ---------------- document-level evidence (QR-bill, recipient, OCR quality)
    qr = aux.get("qr")
    F["qr_present"] = float(bool(qr))
    due = aux.get("amount_due")                       # after a deposit already paid, the QR-bill asks for the rest
    if qr:
        F["qr_amount_mismatch"] = float(qr.get("amount") is not None and total is not None and abs(qr["amount"] - total) > 0.01
                                        and not (due is not None and abs(qr["amount"] - due) <= 0.01))
        F["qr_iban_vs_printed"] = float(bool(aux.get("printed_iban")) and clean_iban(qr.get("iban")) != aux.get("printed_iban"))
        dname = (qr.get("debtor") or {}).get("name")
        F["qr_debtor_sim"] = _sim(dname, config.BUYER_NAME) if dname else np.nan
        F["qr_number_mismatch"] = float(bool(aux.get("qr_number") and number) and norm_number(aux["qr_number"]) != norm_number(number))
        if F["qr_amount_mismatch"]:
            why.append(f"QR-bill amount {qr.get('amount')} != printed total {total}")
        if F["qr_iban_vs_printed"]:
            why.append("QR-bill IBAN differs from IBAN printed on the invoice")
    else:
        F["qr_amount_mismatch"] = F["qr_iban_vs_printed"] = F["qr_debtor_sim"] = F["qr_number_mismatch"] = np.nan
    rn = aux.get("recipient_name")
    F["recipient_sim"] = _sim(rn, config.BUYER_NAME) if rn else np.nan
    ra = squash(aux.get("recipient_address"))
    F["recipient_addr_ok"] = float(squash(config.BUYER_STREET + config.BUYER_HOUSE) in ra and config.BUYER_ZIP in ra) if ra else np.nan
    if not np.isnan(F["recipient_sim"]) and F["recipient_sim"] < 0.85:
        why.append(f"invoice addressed to '{rn}', not {config.BUYER_NAME}")
    F["unusual_instr"] = float(bool(aux.get("unusual_instructions")))
    F["x_credit_note"] = float(bool(aux.get("credit_note")))     # a credit note is booked, never paid out
    if F["x_credit_note"]:
        why.append("document is a credit note (Gutschrift / note de credit), not an invoice to pay")
    F["unusual_kw"] = float(len(aux.get("unusual_keywords") or []))
    F["ocr_score"] = _f(aux.get("ocr_mean_score"))
    F["digital"] = float(bool(aux.get("digital")))
    F["n_pages"] = _f(aux.get("n_pages"))
    src = aux.get("sources") or {}
    F["n_unverified_spans"] = float(sum("unverified" in str(s) for s in src.values()))
    return F, why


# Rule registry. One row per hard rule:
#   tier     veto: policy, no score overrules it (pay a blacklisted vendor, pay twice, pay to a bank account
#                  that is not the vendor's). evidence: as reliable on the training data, but a misread or a
#                  real new vendor can trip it, so it stops an invoice only when TabPFN agrees (decide.py).
#   fields   the extracted values the rule reads. A veto stands only on fields that were really read: present
#            and, for an IBAN or UID that fails its check digits, confirmed by a second read. Otherwise the
#            rule is evidence (an unread IBAN is not a changed bank account).
#   confirm  the second-read check that can confirm or contradict it (elsinore/confirm.py), or None.
# The first eleven are feature flags (F[rule] == 1); the last four are derived in hard_flags. Order = report order.
RULES = {
    "bl_uid": dict(tier="veto", fields=("uid",), confirm="uid"),
    "bl_iban": dict(tier="veto", fields=("iban",), confirm="iban"),
    "bl_name": dict(tier="veto", fields=("name",), confirm=None),
    "iban_mismatch": dict(tier="veto", fields=("iban",), confirm="iban"),
    "dup_exact": dict(tier="veto", fields=("number", "uid"), confirm=None),
    "dup_norm": dict(tier="veto", fields=("number", "uid"), confirm=None),
    "decimal_shift": dict(tier="evidence", fields=("subtotal", "total"), confirm="amounts"),
    "iban_of_other_vendor": dict(tier="veto", fields=("iban",), confirm="iban"),
    "due_before_issue": dict(tier="evidence", fields=("issued_on", "due_on"), confirm=None),
    "vat_arith_bad": dict(tier="evidence", fields=("subtotal", "total"), confirm="amounts"),
    "vat_rate_bad": dict(tier="evidence", fields=("subtotal", "total"), confirm="amounts"),
    "missing_field": dict(tier="evidence", fields=(), confirm="missing"),
    "unknown_vendor": dict(tier="evidence", fields=("uid",), confirm="uid"),
    "iban_invalid": dict(tier="evidence", fields=("iban",), confirm="iban"),
    "uid_invalid": dict(tier="evidence", fields=("uid",), confirm="uid"),
}
HARD_RULES = tuple(list(RULES)[:11])
VETO_RULES = frozenset(k for k, r in RULES.items() if r["tier"] == "veto")
_CHECKSUM = {"iban": "iban_valid", "uid": "uid_valid"}


def hard_flags(F: dict) -> list[str]:
    """Deterministic red flags with zero exceptions in the training data (see EDA in README)."""
    out = [k for k in HARD_RULES if F.get(k) == 1]
    if F.get("n_missing", 0) > 0:
        out.append("missing_field")
    if F.get("vendor_known") == 0 and F.get("missing_uid") == 0:
        out.append("unknown_vendor")
    if F.get("iban_valid") == 0:
        out.append("iban_invalid")
    if F.get("uid_valid") == 0:
        out.append("uid_invalid")
    return out


def read_ok(rule: str, F: dict | None, confirm: dict | None = None) -> bool:
    """Were the fields behind this rule really read? Without the features, assume yes (old behaviour)."""
    if F is None:
        return True
    for f in RULES.get(rule, {}).get("fields", ()):
        if _num(F, f"missing_{f}") == 1:
            return False
        if f in _CHECKSUM and _num(F, _CHECKSUM[f]) == 0 and (confirm or {}).get(rule) != "confirmed":
            return False
    return True


def parse_flags(flags) -> list[str]:
    """A list of hard_flags, or the comma-joined `hard` column (None or NaN for an empty csv cell)."""
    if isinstance(flags, str):
        return [f for f in flags.split(",") if f]
    if not isinstance(flags, (list, tuple, set)):
        return []
    return list(flags)


def split_rules(flags, F: dict | None = None, confirm: dict | None = None) -> tuple[list[str], list[str]]:
    """(veto, evidence) from a list of hard_flags or the comma-joined `hard` column. With the features, a veto
    rule whose fields were not really read (read_ok) counts as evidence."""
    flags = parse_flags(flags)
    veto = [f for f in flags if f in VETO_RULES and read_ok(f, F, confirm)]
    return veto, [f for f in flags if f not in veto]


def _num(F: dict, k: str) -> float:
    v = F.get(k)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return float("nan")
    return v


def watch_flags(F: dict) -> list[str]:
    """Warning signs no hard rule covers and TabPFN cannot learn: none of them occurs once in the 400
    labelled invoices, so the model drops these columns (constant) and would score them as safe.
    A watch flag never stops an invoice by itself; it stops it from being paid without a person."""
    out = []
    for k in ("qr_amount_mismatch", "qr_iban_vs_printed", "qr_number_mismatch", "unusual_instr", "due_before_issue",
              "cur_not_in_history", "x_credit_note"):
        if _num(F, k) == 1:
            out.append(k)
    for k, lo in (("qr_debtor_sim", 0.85), ("recipient_sim", 0.85), ("ocr_score", config.WATCH_MIN_OCR)):
        if _num(F, k) < lo:
            out.append(f"low_{k}")
    if _num(F, "amt_log_ratio_median") > config.WATCH_AMOUNT_LOG10:
        out.append("amount_spike")
    return out


def corpus_counter(rows: list[dict]) -> Counter:
    return Counter(((r.get("issuer") or {}).get("uid"), norm_number(r.get("number"))) for r in rows)


def build_feature_table(verbose: bool = False, source: str = "pred") -> pd.DataFrame:
    """Feature table for train+test. source='pred' uses pipeline extractions, 'gt' uses train.csv truth."""
    gt = pd.read_csv(config.TRAIN_CSV)
    test_ids = pd.read_csv(config.SUBMISSION_TEMPLATE).id.tolist()
    recs = []
    for split, ids in (("train", gt.id.tolist()), ("test", test_ids)):
        for i in ids:
            p = config.EXTRACT_CACHE / f"{i}.json"
            if source == "gt" and split == "train":
                e = json.loads(gt.set_index("id").extraction[i])
                aux = json.loads(p.read_text(encoding="utf-8"))["aux"] if p.exists() else {}
            elif p.exists():
                r = json.loads(p.read_text(encoding="utf-8"))
                e, aux = r["extraction"], r["aux"]
            else:
                continue
            recs.append((i, split, e, aux))
    cc = corpus_counter([e for _, _, e, _ in recs])
    rows = []
    for i, split, e, aux in recs:
        F, why = audit(e, aux, cc)
        F.update(id=i, split=split, findings=" | ".join(why), hard=",".join(hard_flags(F)))
        rows.append(F)
    df = pd.DataFrame(rows)
    df = df.merge(gt[["id", "disposition"]], on="id", how="left")
    df.to_csv(config.OUT_DIR / f"features_{source}.csv", index=False)
    if verbose:
        tr = df[df.split == "train"]
        print(f"[audit] {len(df)} rows ({len(tr)} train); hard-flag precision on train:")
        for k in sorted({h for x in tr.hard for h in x.split(",") if h}):
            m = tr.hard.str.contains(k)
            print(f"   {k:24s} n={m.sum():4d}  not_pay={(tr[m].disposition == 'not_pay').mean():.3f}")
    return df
