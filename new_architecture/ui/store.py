"""The desk's own records: what was processed, what the machine decided, what people did about it.

One SQLite file, ui/data/desk.sqlite, separate from the dataset's elsinore.sqlite (never written).
Single workspace for now; `workspace_id` and `actor` columns are there so accounts and tenants can be
added later without a migration.

Statuses
    queued        in the intake queue, not processed yet
    needs_review  the machine was unsure, a soft flag was raised, or the amount is above the approval limit
    approved      cleared for payment (by the machine: straight-through, or by a reviewer)
    rejected      not to be paid (a hard rule or high risk, or a reviewer)
    paid          payment executed; enters the paid history the duplicate check reads
    error         the pipeline failed on this document
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "desk.sqlite"
_lock = threading.RLock()

SCHEMA = """
create table if not exists invoices(
  id text primary key, workspace_id text, filename text, split text,
  vendor text, uid text, number text, amount real, currency text, issued_on text, due_on text,
  iban text, reference text,
  machine_decision text, route text, p real, hard text, failed text, flags text,
  status text not null default 'queued', status_by text, status_reason text,
  compute_ms integer, mode text, last_job text,
  extraction text, features text, corrections text,
  created_at text, updated_at text, decided_at text);
create table if not exists runs(job_id text primary key, doc_id text, created_at text, kind text, events text);
create index if not exists runs_doc on runs(doc_id, created_at);
create table if not exists actions(
  id integer primary key autoincrement, workspace_id text, doc_id text, actor text, action text,
  reason text, detail text, at text);
create index if not exists actions_doc on actions(doc_id, at);
create table if not exists settings(key text primary key, value text);
create table if not exists intake(
  id integer primary key autoincrement, batch text, filename text, doc_id text, state text,
  job_id text, error text, created_at text, updated_at text);
create table if not exists vendor_overlay(
  vendor_key integer primary key, uid text, name text, iban text, street text, house_number text,
  zip text, city text, country text, added_by text, added_at text, note text);
create table if not exists iban_requests(
  id integer primary key autoincrement, vendor_key integer, uid text, vendor text, old_iban text, new_iban text,
  reason text, requested_by text, requested_at text, status text, decided_by text, decided_at text, note text);
create table if not exists blacklist_overlay(
  id integer primary key autoincrement, name text, uid text, iban text, reason text,
  added_by text, added_at text, active integer default 1);
create table if not exists paid_overlay(
  doc_id text primary key, vendor_key integer, invoice_number text, issued_on text, total real,
  currency text, paid_on text);
"""

DEFAULTS = {"approval_limit": 10000.0, "review_soft_flags": True, "learn_from_reviews": True}


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def con() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    with _lock, con() as c:
        c.executescript(SCHEMA)


def q(sql: str, args=(), one=False):
    with _lock, con() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    return (rows[0] if rows else None) if one else rows


def x(sql: str, args=()) -> int:
    with _lock, con() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


# ------------------------------------------------------------------ settings
def settings() -> dict:
    out = dict(DEFAULTS)
    for r in q("select key, value from settings"):
        out[r["key"]] = json.loads(r["value"])
    return out


def set_setting(key: str, value) -> None:
    x("insert into settings(key, value) values(?, ?) on conflict(key) do update set value=excluded.value",
      (key, json.dumps(value)))


# ------------------------------------------------------------------ actions
def log_action(doc_id: str | None, actor: str, action: str, reason: str = "", detail: dict | None = None) -> None:
    x("insert into actions(doc_id, actor, action, reason, detail, at) values(?,?,?,?,?,?)",
      (doc_id, actor or "system", action, reason or "", json.dumps(detail or {}, default=str), now()))


def actions(doc_id: str | None = None, limit: int = 200) -> list[dict]:
    rows = q("select * from actions where (? is null or doc_id = ?) order by id desc limit ?", (doc_id, doc_id, limit))
    for r in rows:
        r["detail"] = json.loads(r["detail"] or "{}")
    return rows


# ------------------------------------------------------------------ invoices
INV_JSON = ("failed", "flags", "extraction", "features", "corrections")


def _inv(r: dict | None) -> dict | None:
    if r is None:
        return None
    for k in INV_JSON:
        r[k] = json.loads(r[k]) if r.get(k) else ({} if k in ("extraction", "features", "corrections") else [])
    return r


def invoice(doc_id: str) -> dict | None:
    return _inv(q("select * from invoices where id = ?", (doc_id,), one=True))


def invoices(status: str | None = None, query: str = "", limit: int = 500) -> list[dict]:
    like = f"%{query.lower()}%"
    rows = q("""select id, filename, split, vendor, uid, number, amount, currency, issued_on, due_on, iban, reference,
                machine_decision, route, p, hard, failed, flags, status, status_by, status_reason, compute_ms, mode,
                created_at, updated_at, decided_at from invoices
                where (? is null or status = ?)
                  and (? = '%%' or lower(coalesce(vendor,'') || ' ' || id || ' ' || coalesce(number,'') || ' ' || coalesce(filename,'')) like ?)
                order by updated_at desc limit ?""", (status, status, like, like, limit))
    for r in rows:
        r["failed"] = json.loads(r["failed"] or "[]")
        r["flags"] = json.loads(r["flags"] or "[]")
    return rows


def ensure_invoice(doc_id: str, filename: str, split: str, status: str = "queued") -> None:
    t = now()
    x("""insert into invoices(id, filename, split, status, created_at, updated_at) values(?,?,?,?,?,?)
         on conflict(id) do update set filename=coalesce(invoices.filename, excluded.filename)""",
      (doc_id, filename, split, status, t, t))


def set_status(doc_id: str, status: str, actor: str | None = None, reason: str = "") -> None:
    x("update invoices set status=?, status_by=?, status_reason=?, updated_at=? where id=?",
      (status, actor, reason, now(), doc_id))


def corrections(doc_id: str) -> dict:
    r = q("select corrections from invoices where id = ?", (doc_id,), one=True)
    return json.loads(r["corrections"]) if r and r["corrections"] else {}


def set_corrections(doc_id: str, corr: dict) -> None:
    x("update invoices set corrections=?, updated_at=? where id=?", (json.dumps(corr), now(), doc_id))


def machine_status(decision: str, route: str, amount: float | None, currency: str | None, flags: list,
                   cfg: dict) -> tuple[str, str]:
    """Where the machine's decision leaves the invoice, and why."""
    if decision == "not_pay":
        return "rejected", ("hard rule and TabPFN agree" if route.startswith("fast-path:hard-rule+tabpfn") else
                            "hard rule" if route.startswith("fast-path:hard") else
                            "high risk" if "high-risk" in route else "Apertus judged not pay")
    if "adjudication" in route or route.startswith("model-threshold:"):
        why = ("a rule fired but TabPFN disagrees" if "rule-vs-tabpfn" in route else
               "a warning sign no rule covers" if "watch" in route else "TabPFN was unsure")
        return "needs_review", f"{why}; Apertus judged pay, a person confirms"
    if cfg.get("review_soft_flags") and flags:
        return "needs_review", "paid-ready, but flagged: " + ", ".join(flags)
    lim = float(cfg.get("approval_limit") or 0)
    if lim and amount is not None and amount > lim:
        return "needs_review", f"amount above the approval limit of {lim:,.0f}".replace(",", "'")
    return "approved", "straight-through: every check passed, low risk"


def record_job(job, kind: str = "run") -> None:
    """Persist a finished job: its event log, and the invoice's summary and status."""
    x("insert or replace into runs(job_id, doc_id, created_at, kind, events) values(?,?,?,?,?)",
      (job.id, job.doc_id, now(), kind, json.dumps(job.events, ensure_ascii=False)))
    ev = {}
    for e in job.events:
        ev.setdefault(e["type"], e)  # first of each type
    dec = next((e for e in job.events if e["type"] == "decision"), None)
    err = next((e for e in job.events if e["type"] == "error"), None)
    done = next((e for e in job.events if e["type"] == "done"), None)
    t = now()
    if dec is None:
        x("update invoices set status=?, status_reason=?, last_job=?, updated_at=? where id=?",
          ("error", (err or {}).get("message", "stopped")[:300], job.id, t, job.doc_id))
        return
    ext = getattr(job, "ext", {}) or {}
    iss, pay = ext.get("issuer") or {}, ext.get("payment") or {}
    checks = getattr(job, "checks", []) or []
    failed = [c["id"] for c in checks if c["status"] == "fail"]
    flags = [c["id"] for c in checks if c["status"] == "warn"]
    cfg = settings()
    status, why = machine_status(dec["disposition"], dec["route"], ext.get("total"), ext.get("currency"), flags, cfg)
    cur = invoice(job.doc_id) or {}
    human = cur.get("status_by") not in (None, "", "system") and cur.get("status") in ("approved", "rejected", "paid")
    if human and kind != "reaudit":
        status, by, why = cur["status"], cur["status_by"], cur["status_reason"]   # a person already decided
    else:
        by = "system"
    x("""update invoices set vendor=?, uid=?, number=?, amount=?, currency=?, issued_on=?, due_on=?, iban=?, reference=?,
         machine_decision=?, route=?, p=?, hard=?, failed=?, flags=?, status=?, status_by=?, status_reason=?,
         compute_ms=?, mode=?, last_job=?, extraction=?, features=?, updated_at=?, decided_at=? where id=?""",
      (iss.get("name"), iss.get("uid"), ext.get("number"), ext.get("total"), ext.get("currency"),
       ext.get("issued_on"), ext.get("due_on"), pay.get("iban"), pay.get("reference"),
       dec["disposition"], dec["route"], dec.get("p"), ",".join(dec.get("hard") or []), json.dumps(failed),
       json.dumps(flags), status, by, why, (done or {}).get("total_ms"), (ev.get("job") or {}).get("mode"),
       job.id, json.dumps(ext, default=str), json.dumps(getattr(job, "features", {}) or {}, default=_num),
       t, t, job.doc_id))
    if by == "system":
        log_action(job.doc_id, "system", "decided" if kind != "reaudit" else "re-checked",
                   why, dict(decision=dec["disposition"], route=dec["route"], p=dec.get("p"), status=status))


def _num(o):
    try:
        return float(o)
    except Exception:
        return None


def last_run(doc_id: str) -> dict | None:
    r = q("select * from runs where doc_id=? order by created_at desc, rowid desc limit 1", (doc_id,), one=True)
    if r:
        r["events"] = json.loads(r["events"])
    return r


def reviewed_rows() -> list[dict]:
    """Invoices a person approved, rejected or paid: labelled rows for TabPFN's context."""
    rows = q("""select id, status, features from invoices where status in ('approved','rejected','paid')
                and status_by is not null and status_by != 'system' and features is not null""")
    out = []
    for r in rows:
        F = json.loads(r["features"] or "{}")
        if F:
            out.append(dict(id=r["id"], disposition="not_pay" if r["status"] == "rejected" else "pay", F=F))
    return out


# ------------------------------------------------------------------ intake queue
def intake_add(batch: str, filename: str, doc_id: str) -> int:
    t = now()
    return x("insert into intake(batch, filename, doc_id, state, created_at, updated_at) values(?,?,?,?,?,?)",
             (batch, filename, doc_id, "queued", t, t))


def intake_set(iid: int, **kw) -> None:
    kw["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in kw)
    x(f"update intake set {cols} where id=?", (*kw.values(), iid))


def intake_next() -> dict | None:
    return q("select * from intake where state='queued' order by id limit 1", one=True)


def intake_list(limit: int = 100) -> list[dict]:
    return q("select * from intake order by id desc limit ?", (limit,))


init()
x("update intake set state='queued' where state='running'")   # a restart re-queues what was interrupted
