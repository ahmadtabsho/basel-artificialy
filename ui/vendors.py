"""Vendor master, blacklist and paid history as the desk sees them: the dataset's elsinore.sqlite plus
the changes made on the desk (store.py overlay tables).

`audit.db()` is where the pipeline reads master data. It is replaced here, from ui/ only, by a version
that merges the overlay, so every check (vendor known, IBAN = master, blacklist, already paid) sees what
the finance team maintains on the desk. The dataset file is never written.

Two guards keep the evaluation honest:
  * base_only(): the TabPFN feature table of the labelled invoices is built from the dataset alone
  * current_doc(id): an invoice's own payment never counts as "already paid" when it is re-checked
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

import pandas as pd

from elsinore import audit
from elsinore.normalize import clean_iban, clean_uid, iban_valid, uid_valid

from . import store

_base_db = audit.db          # the original (lru-cached) reader of elsinore.sqlite
_tl = threading.local()
_cache: dict = {"v": -1, "frames": None}
_version = [0]
_lock = threading.Lock()


def bump() -> None:
    with _lock:
        _version[0] += 1


@contextmanager
def base_only():
    _tl.base = True
    try:
        yield
    finally:
        _tl.base = False


@contextmanager
def current_doc(doc_id: str):
    _tl.doc = doc_id
    try:
        yield
    finally:
        _tl.doc = None


def _none(df: pd.DataFrame) -> pd.DataFrame:
    return df.astype(object).where(pd.notna(df), None)


def _merged():
    with _lock:
        if _cache["v"] == _version[0]:
            return _cache["frames"]
        V, B, P = _base_db()
        V, B, P = V.copy(), B.copy(), P.copy()
        for r in store.q("select * from vendor_overlay order by vendor_key"):
            row = {k: r[k] for k in ("vendor_key", "uid", "name", "iban", "street", "house_number", "zip", "city", "country")}
            if (V.vendor_key == r["vendor_key"]).any():
                for k, v in row.items():
                    if v not in (None, "") and k != "vendor_key":
                        V.loc[V.vendor_key == r["vendor_key"], k] = v
            else:
                V = pd.concat([V, pd.DataFrame([row])], ignore_index=True)
        for r in store.q("select * from iban_requests where status='approved' order by id"):
            V.loc[V.vendor_key == r["vendor_key"], "iban"] = r["new_iban"]
        bl = store.q("select name, uid, iban, reason from blacklist_overlay where active=1")
        if bl:
            B = pd.concat([B, pd.DataFrame(bl)], ignore_index=True)
        paid = store.q("select * from paid_overlay")
        if paid:
            Pn = pd.DataFrame(paid)
            Pn["issued_dt"] = pd.to_datetime(Pn.issued_on, errors="coerce")
            Pn["num_norm"] = Pn.invoice_number.map(audit.norm_number)
            P = pd.concat([P.assign(doc_id=None), Pn], ignore_index=True)
        else:
            P = P.assign(doc_id=None)
        V["vendor_key"] = V.vendor_key.astype(int)
        P["vendor_key"] = pd.to_numeric(P.vendor_key, errors="coerce")
        P["total"] = pd.to_numeric(P.total, errors="coerce")
        frames = (_none(V).assign(vendor_key=V.vendor_key.astype(int)), _none(B), P)
        _cache.update(v=_version[0], frames=frames)
        return frames


def merged_db():
    if getattr(_tl, "base", False):
        return _base_db()
    V, B, P = _merged()
    doc = getattr(_tl, "doc", None)
    if doc:
        P = P[P.doc_id != doc]
    return V, B, P


merged_db.cache_clear = _base_db.cache_clear   # keep the lru_cache interface
audit.db = merged_db


# ------------------------------------------------------------------ queries for the vendors page
def vendor_list(query: str = "") -> list[dict]:
    V, B, P = _merged()
    base_keys = set(_base_db()[0].vendor_key.astype(int))
    added = {r["vendor_key"] for r in store.q("select vendor_key from vendor_overlay")}
    changed = {r["vendor_key"] for r in store.q("select vendor_key from iban_requests where status='approved'")}
    pending = {r["vendor_key"] for r in store.q("select vendor_key from iban_requests where status='pending'")}
    counts = P.groupby("vendor_key").size().to_dict()
    blu = set(B.uid) - {"", None}
    out = []
    ql = query.strip().lower()
    for _, r in V.sort_values("vendor_key").iterrows():
        d = {k: r[k] for k in ("vendor_key", "uid", "name", "iban", "street", "house_number", "zip", "city", "country")}
        d["vendor_key"] = int(d["vendor_key"])
        if ql and ql not in " ".join(str(v or "") for v in d.values()).lower():
            continue
        d.update(paid=int(counts.get(d["vendor_key"], 0)), added=d["vendor_key"] not in base_keys and d["vendor_key"] in added,
                 edited=d["vendor_key"] in base_keys and d["vendor_key"] in added,
                 iban_changed=d["vendor_key"] in changed, iban_pending=d["vendor_key"] in pending,
                 blacklisted=bool(d["uid"]) and d["uid"] in blu)
        out.append(d)
    return out


def add_vendor(data: dict, actor: str) -> dict:
    uid = clean_uid(data.get("uid"))
    if not uid or not uid_valid(uid):
        raise ValueError("UID must be a valid CHE-xxx.xxx.xxx number (check digit mod 11)")
    iban = clean_iban(data.get("iban")) if data.get("iban") else None
    if iban and not iban_valid(iban):
        raise ValueError("IBAN check digits are wrong (ISO 7064 mod 97)")
    V, _, _ = _merged()
    if (V.uid == uid).any():
        raise ValueError("a vendor with this UID is already in the master data")
    key = int(max(V.vendor_key.max(), (store.q("select max(vendor_key) m from vendor_overlay", one=True) or {}).get("m") or 0) + 1)
    name = (data.get("name") or "").strip() or None
    store.x("""insert into vendor_overlay(vendor_key, uid, name, iban, street, house_number, zip, city, country, added_by, added_at, note)
               values(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, uid, name, iban, *(((data.get(k) or "").strip() or None) for k in ("street", "house_number", "zip", "city")),
             (data.get("country") or "CH").strip().upper()[:2], actor, store.now(), data.get("note") or ""))
    store.log_action(None, actor, "vendor added", data.get("note") or "", dict(vendor_key=key, uid=uid, name=name, iban=iban))
    bump()
    return dict(vendor_key=key, uid=uid)


def request_iban(vendor_key: int, new_iban: str, reason: str, actor: str) -> dict:
    iban = clean_iban(new_iban)
    if not iban or not iban_valid(iban):
        raise ValueError("IBAN check digits are wrong (ISO 7064 mod 97)")
    if not (reason or "").strip():
        raise ValueError("give the reason for the change (e.g. the vendor's signed letter)")
    if not (actor or "").strip():
        raise ValueError("enter your name: the change needs a requester and a different approver")
    V, B, _ = _merged()
    v = V[V.vendor_key == vendor_key]
    if not len(v):
        raise ValueError("unknown vendor")
    if iban in set(B.iban):
        raise ValueError("this IBAN is on the blacklist")
    other = V[(V.iban == iban) & (V.vendor_key != vendor_key)]
    if len(other):
        raise ValueError(f"this IBAN is registered to another vendor ({other.iloc[0]['name'] or other.iloc[0]['uid']})")
    if store.q("select 1 from iban_requests where vendor_key=? and status='pending'", (vendor_key,), one=True):
        raise ValueError("a change for this vendor is already waiting for approval")
    r = v.iloc[0]
    rid = store.x("""insert into iban_requests(vendor_key, uid, vendor, old_iban, new_iban, reason, requested_by, requested_at, status)
                     values(?,?,?,?,?,?,?,?, 'pending')""",
                  (vendor_key, r["uid"], r["name"], r["iban"], iban, reason.strip(), actor.strip(), store.now()))
    store.log_action(None, actor, "IBAN change requested", reason, dict(request=rid, vendor_key=vendor_key, old=r["iban"], new=iban))
    return dict(id=rid)


def decide_iban(rid: int, decision: str, actor: str, note: str = "") -> None:
    r = store.q("select * from iban_requests where id=?", (rid,), one=True)
    if not r or r["status"] != "pending":
        raise ValueError("no pending request with this id")
    if not (actor or "").strip():
        raise ValueError("enter your name to approve or reject")
    if decision == "approved" and actor.strip().lower() == (r["requested_by"] or "").strip().lower():
        raise ValueError("four-eyes rule: the approver must be a different person than the requester")
    store.x("update iban_requests set status=?, decided_by=?, decided_at=?, note=? where id=?",
            (decision, actor.strip(), store.now(), note, rid))
    store.log_action(None, actor, f"IBAN change {decision}", note,
                     dict(request=rid, vendor_key=r["vendor_key"], old=r["old_iban"], new=r["new_iban"]))
    bump()


def revert_iban(rid: int, actor: str) -> None:
    r = store.q("select * from iban_requests where id=? and status='approved'", (rid,), one=True)
    if not r:
        raise ValueError("no approved change with this id")
    store.x("update iban_requests set status='reverted', note=coalesce(note,'') || ? where id=?",
            (f" · reverted by {actor} {store.now()}", rid))
    store.log_action(None, actor, "IBAN change reverted", "", dict(request=rid, vendor_key=r["vendor_key"]))
    bump()


def iban_requests() -> list[dict]:
    return store.q("select * from iban_requests order by case status when 'pending' then 0 else 1 end, id desc limit 200")


def blacklist() -> list[dict]:
    _, B, _ = _base_db()
    base = [dict(id=None, source="dataset", active=1, **{k: (None if pd.isna(r[k]) else r[k]) for k in ("name", "uid", "iban", "reason")})
            for _, r in B.iterrows()]
    over = [dict(r, source="desk") for r in store.q("select * from blacklist_overlay order by id desc")]
    return over + base


def add_blacklist(data: dict, actor: str) -> None:
    name, uid = (data.get("name") or "").strip() or None, clean_uid(data.get("uid")) if data.get("uid") else None
    iban = clean_iban(data.get("iban")) if data.get("iban") else None
    if not (name or uid or iban):
        raise ValueError("give at least a name, a UID or an IBAN")
    if not (data.get("reason") or "").strip():
        raise ValueError("give the reason")
    store.x("insert into blacklist_overlay(name, uid, iban, reason, added_by, added_at) values(?,?,?,?,?,?)",
            (name, uid, iban, data["reason"].strip(), actor, store.now()))
    store.log_action(None, actor, "blacklist entry added", data["reason"], dict(name=name, uid=uid, iban=iban))
    bump()


def remove_blacklist(bid: int, actor: str) -> None:
    store.x("update blacklist_overlay set active=0 where id=?", (bid,))
    store.log_action(None, actor, "blacklist entry deactivated", "", dict(id=bid))
    bump()


def record_payment(inv: dict) -> None:
    """A paid invoice joins the paid history: paying it twice is then caught as 'already paid'."""
    V, _, _ = _merged()
    v = V[V.uid == inv.get("uid")] if inv.get("uid") else V.iloc[0:0]
    if not len(v):
        return
    store.x("""insert or replace into paid_overlay(doc_id, vendor_key, invoice_number, issued_on, total, currency, paid_on)
               values(?,?,?,?,?,?,?)""",
            (inv["id"], int(v.iloc[0].vendor_key), inv.get("number") or "", inv.get("issued_on"), inv.get("amount"),
             inv.get("currency"), store.now()[:10]))
    bump()


def unrecord_payment(doc_id: str) -> None:
    store.x("delete from paid_overlay where doc_id=?", (doc_id,))
    bump()
