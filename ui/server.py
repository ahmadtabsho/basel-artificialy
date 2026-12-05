"""Elsinore accounts payable desk - web server.

    python -m ui.server                 # from the repository root, then open http://127.0.0.1:8765
    python -m ui.server --port 9000 --host 0.0.0.0

Endpoints
    GET  /                          the desk (static/index.html)
    GET  /report                    results page (static/report.html)
    GET  /api/stats                 figures shown on the page (from README results + outputs/)
    GET  /api/samples               one labelled invoice per story (clean, blacklisted, changed IBAN, ...)
    GET  /api/library?q=            dataset documents with their label / hard rules
    POST /api/jobs                  form: doc_id=... or file=<pdf>, pace=fast|normal|presenter -> {job_id}
    GET  /api/jobs/{id}/events      Server-Sent Events: the run, step by step (resumable via Last-Event-ID)
    GET  /api/page/{doc}/{n}.jpg    page image exactly as OCR saw it

Workspace (ui/data/desk.sqlite; the dataset files are never written)
    GET  /api/invoices?status=&q=           processed invoices with their workflow status
    GET  /api/invoices/{id}                 one invoice: summary, last run's events, actions
    POST /api/invoices/{id}/action          approve | reject | pay | reopen   (actor, reason)
    POST /api/invoices/{id}/reaudit         corrected field values -> re-check without OCR / extraction
    POST /api/intake                        several PDFs or a ZIP -> server-side queue
    GET  /api/intake                        the queue
    GET  /api/export/ledger.{csv,json}      the ledger
    GET  /api/dashboard                     figures for /dashboard
    GET|POST /api/vendors, /api/iban-requests, /api/blacklist, /api/settings
    GET  /dashboard  /vendors  /audit/{id}  pages
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import hashlib
import io
import json
import statistics
import sys
import threading
import uuid
import warnings
import zipfile
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import pandas as pd  # noqa: E402
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from elsinore import config  # noqa: E402

from . import vendors as VD  # noqa: E402  (first: installs the master-data overlay)
from . import live  # noqa: E402
from .checks import FIELDS  # noqa: E402
from . import pages as PG  # noqa: E402
from . import store  # noqa: E402
from .risk import MODEL  # noqa: E402

app = FastAPI(title="Elsinore accounts payable desk", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
JOBS: dict[str, live.Job] = {}
MAX_UPLOAD = 25 * 1024 * 1024


@app.on_event("startup")
def _warm() -> None:
    threading.Thread(target=MODEL.warm, daemon=True, name="warm").start()
    threading.Thread(target=_intake_worker, daemon=True, name="intake").start()


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})


def _page(name: str):
    return FileResponse(ROOT / "static" / name, headers={"Cache-Control": "no-cache"})


@app.get("/report")
def report():
    return _page("report.html")


@app.get("/dashboard")
def dashboard_page():
    return _page("dashboard.html")


@app.get("/vendors")
def vendors_page():
    return _page("vendors.html")


@app.get("/audit/{doc_id}")
def audit_page(doc_id: str):
    return _page("audit.html")


# ------------------------------------------------------------------ figures
# Results reported in README.md (public leaderboard, train evaluation). Counts that can be read from
# outputs/ are read from there, so the page and the files cannot disagree.
README_RESULTS = {
    "public_score": "1.00000", "public_history": [["v1", "0.98426"], ["v2", "0.99884"], ["v3", "1.00000"]],
    "train_docs": 400, "train_docs_correct": 400, "field_accuracy": "100 %", "image_only_train": 358,
    "lgbm_acc": "99.75 %", "lgbm_logloss": "0.0063",
}


@app.get("/api/stats")
def stats():
    out = dict(README_RESULTS)
    try:
        sub = pd.read_csv(config.OUT_DIR / "submission.csv")
        vc = sub.disposition.value_counts()
        out.update(test_docs=int(len(sub)), test_pay=int(vc.get("pay", 0)), test_not_pay=int(vc.get("not_pay", 0)))
    except Exception:
        pass
    try:
        cv = pd.read_csv(config.OUT_DIR / "cv_results.csv").set_index("model")
        a = cv.loc["rules + tabpfn"]
        g = cv.loc["rules + tabpfn (GroupKFold vendor)"]
        out.update(cv_acc=f"{a.acc * 100:.0f} %", cv_logloss=f"{a.logloss:.4f}", group_acc=f"{g.acc * 100:.0f} %",
                   group_logloss=f"{g.logloss:.4f}")
    except Exception:
        pass
    if MODEL.table is not None:
        tr = MODEL.table[MODEL.table.split == "train"]
        from elsinore import classify
        out["n_features"] = len(classify.feature_columns(tr))
        h = tr.hard.fillna("")
        hit = tr[h != ""]
        out["hard_hits_train"] = int(len(hit))
        out["hard_precision_train"] = f"{(hit.disposition == 'not_pay').mean() * 100:.0f} %" if len(hit) else None
        out["train_pay"] = int((tr.disposition == "pay").sum())
        out["train_not_pay"] = int((tr.disposition == "not_pay").sum())
        counts = h.str.split(",").explode()
        counts = counts[counts != ""].value_counts()
        out["hard_rule_counts"] = [[k, int(v)] for k, v in counts.items()]
    out.update(models=dict(extract=config.MODEL_EXTRACT, judge=config.MODEL_JUDGE),
               thresholds=dict(low=config.P_LOW, high=config.P_HIGH), ready=MODEL.ready.is_set())
    return out


@app.get("/api/samples")
def samples():
    return MODEL.samples()


@app.get("/api/library")
def library(q: str = "", limit: int = 60):
    rows = MODEL.library()
    q = q.strip().lower()
    if q:
        rows = [r for r in rows if q in r["id"] or q in (r["hard"] or "") or q == (r["label"] or "")]
    return rows[: max(1, min(limit, 600))]


# ------------------------------------------------------------------ jobs
@app.post("/api/jobs")
async def create_job(doc_id: str = Form(""), pace: str = Form("normal"), file: UploadFile | None = File(None)):
    filename = ""
    if file is not None and file.filename:
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "PDF larger than 25 MB")
        if not data.startswith(b"%PDF"):
            raise HTTPException(415, "not a PDF file")
        doc_id = "up-" + hashlib.sha256(data).hexdigest()[:12]
        dest = live.UPLOAD_DIR / f"{doc_id}.pdf"
        if not dest.exists():
            dest.write_bytes(data)
        filename = Path(file.filename).name[:120]
    try:
        live.find_pdf(doc_id)
    except FileNotFoundError:
        raise HTTPException(404, "unknown document")
    store.ensure_invoice(doc_id, filename or f"{doc_id}.pdf", live.split_of(doc_id))
    job = _start(doc_id, filename or f"{doc_id}.pdf", pace)
    return {"job_id": job.id, "doc_id": doc_id}


def _register(job: live.Job) -> None:
    JOBS[job.id] = job
    if len(JOBS) > 64:
        for k in [k for k, j in JOBS.items() if j.finished][: len(JOBS) - 64]:
            JOBS.pop(k, None)


def _start(doc_id: str, filename: str, pace: str, **kw) -> live.Job:
    job = live.Job(uuid.uuid4().hex[:12], doc_id, filename, pace, **kw)
    _register(job)
    threading.Thread(target=live.run, args=(job,), daemon=True, name=f"job-{job.id}").start()
    return job


@app.get("/api/jobs/{jid}/events")
async def job_events(jid: str, request: Request):
    job = JOBS.get(jid)
    if job is None:
        raise HTTPException(404, "unknown job")
    start = request.headers.get("last-event-id")
    i = int(start) + 1 if start and start.isdigit() else 0

    async def gen():
        nonlocal i
        yield "retry: 1500\n\n"
        while True:
            if await request.is_disconnected():
                return
            n = len(job.events)
            while i < n:
                yield f"id: {i}\ndata: {json.dumps(job.events[i], ensure_ascii=False)}\n\n"
                i += 1
            if job.finished and i >= len(job.events):
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.04)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ================================================================== workspace
def _body_actor(b: dict) -> str:
    a = (b.get("actor") or "").strip()[:60]
    if not a:
        raise HTTPException(400, "enter your name (top right) so the action is attributed")
    return a


FIELD_KEYS = {f[0] for f in FIELDS}
STATUS_ORDER = ["needs_review", "approved", "rejected", "paid", "queued", "error"]


@app.get("/api/invoices")
def list_invoices(status: str | None = None, q: str = "", limit: int = 500):
    rows = store.invoices(status or None, q, max(1, min(limit, 2000)))
    counts = {r["status"]: r["n"] for r in store.q("select status, count(*) n from invoices group by status")}
    return {"invoices": rows, "counts": {k: counts.get(k, 0) for k in STATUS_ORDER}, "total": sum(counts.values())}


@app.get("/api/invoices/{doc_id}")
def get_invoice(doc_id: str):
    inv = store.invoice(doc_id)
    if not inv:
        raise HTTPException(404, "not in the workspace yet")
    run = store.last_run(doc_id)
    inv.pop("features", None)
    return {"invoice": inv, "events": (run or {}).get("events", []), "run": {k: v for k, v in (run or {}).items() if k != "events"},
            "actions": store.actions(doc_id), "settings": store.settings()}


@app.post("/api/invoices/{doc_id}/action")
async def invoice_action(doc_id: str, request: Request):
    b = await request.json()
    actor, action, reason = _body_actor(b), b.get("action"), (b.get("reason") or "").strip()[:600]
    inv = store.invoice(doc_id)
    if not inv:
        raise HTTPException(404, "unknown invoice")
    st, machine = inv["status"], inv["machine_decision"]
    if action in ("approve", "reject"):
        if st in ("queued", "error") or not machine:
            raise HTTPException(409, "the invoice has not been decided yet")
        if st == "paid":
            raise HTTPException(409, "already paid: reopen it first")
        against = (action == "approve" and machine == "not_pay") or (action == "reject" and machine == "pay")
        if against and len(reason) < 8:
            raise HTTPException(400, "overriding the machine needs a reason (at least a short sentence)")
        if action == "approve" and inv["hard"] and len(reason) < 8:
            raise HTTPException(400, "a hard rule failed: approving needs a reason")
        new = "approved" if action == "approve" else "rejected"
        store.set_status(doc_id, new, actor, reason or ("confirmed the machine's decision" if not against else ""))
        store.log_action(doc_id, actor, ("override: " if against else "") + new, reason,
                         dict(machine=machine, route=inv["route"], p=inv["p"], before=st))
        MODEL.load_reviews()
    elif action == "pay":
        if st != "approved":
            raise HTTPException(409, "only approved invoices can be marked paid")
        store.set_status(doc_id, "paid", actor, reason or "payment executed")
        VD.record_payment(inv)
        store.log_action(doc_id, actor, "paid", reason, dict(amount=inv["amount"], currency=inv["currency"], iban=inv["iban"]))
        MODEL.load_reviews()
    elif action == "reopen":
        if st == "paid":
            VD.unrecord_payment(doc_id)
        store.set_status(doc_id, "needs_review", actor, reason or "reopened")
        store.log_action(doc_id, actor, "reopened", reason, dict(before=st))
        MODEL.load_reviews()
    else:
        raise HTTPException(400, "unknown action")
    return {"invoice": {k: v for k, v in store.invoice(doc_id).items() if k != "features"}, "actions": store.actions(doc_id)}


@app.post("/api/invoices/{doc_id}/reaudit")
async def reaudit(doc_id: str, request: Request):
    b = await request.json()
    actor = _body_actor(b)
    inv = store.invoice(doc_id)
    if not inv or not inv["machine_decision"]:
        raise HTTPException(409, "run the invoice once before correcting it")
    corr = dict(inv["corrections"] or {})
    changes = {}
    for key, val in (b.get("corrections") or {}).items():
        if key not in FIELD_KEYS:
            raise HTTPException(400, f"unknown field {key}")
        if val == "__revert__":
            changes[key] = (corr.pop(key, None), "original")
            continue
        try:
            v = live.parse_correction(key, val)
        except ValueError as e:
            raise HTTPException(400, str(e))
        changes[key] = (corr.get(key, "extracted"), v)
        corr[key] = v
    if not changes:
        raise HTTPException(400, "nothing to change")
    store.set_corrections(doc_id, corr)
    store.log_action(doc_id, actor, "fields corrected", (b.get("reason") or "").strip(),
                     {k: dict(before=o, after=n) for k, (o, n) in changes.items()})
    job = _start(doc_id, inv["filename"] or doc_id, b.get("pace") or "fast", kind="reaudit", corrections=corr, actor=actor)
    return {"job_id": job.id, "doc_id": doc_id, "corrections": corr}


# ------------------------------------------------------------------ intake queue (server-side)
_WAKE = threading.Event()


def _save_pdf(data: bytes, filename: str) -> str:
    if not data.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    doc_id = "up-" + hashlib.sha256(data).hexdigest()[:12]
    dest = live.UPLOAD_DIR / f"{doc_id}.pdf"
    if not dest.exists():
        dest.write_bytes(data)
    return doc_id


@app.post("/api/intake")
async def intake(files: list[UploadFile] = File(...)):
    batch = uuid.uuid4().hex[:8]
    added, skipped = [], []
    for f in files:
        data = await f.read(MAX_UPLOAD * 4 + 1)
        name = Path(f.filename or "file").name[:120]
        items = []
        if name.lower().endswith(".zip") or data[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for zi in z.infolist()[:500]:
                        if zi.filename.lower().endswith(".pdf") and not zi.is_dir() and zi.file_size <= MAX_UPLOAD:
                            items.append((Path(zi.filename).name[:120], z.read(zi)))
            except zipfile.BadZipFile:
                skipped.append(dict(file=name, why="not a valid ZIP"))
                continue
        else:
            items.append((name, data))
        for fn, blob in items:
            if len(blob) > MAX_UPLOAD:
                skipped.append(dict(file=fn, why="larger than 25 MB"))
                continue
            try:
                doc_id = _save_pdf(blob, fn)
            except ValueError as e:
                skipped.append(dict(file=fn, why=str(e)))
                continue
            store.ensure_invoice(doc_id, fn, "upload", "queued")
            store.x("update invoices set status='queued', updated_at=? where id=? and status in ('error')", (store.now(), doc_id))
            store.intake_add(batch, fn, doc_id)
            added.append(dict(file=fn, doc_id=doc_id))
    _WAKE.set()
    return {"batch": batch, "added": added, "skipped": skipped}


@app.get("/api/intake")
def intake_list():
    rows = store.intake_list(60)
    return {"items": rows, "pending": sum(r["state"] in ("queued", "running") for r in rows)}


def _intake_worker() -> None:
    while True:
        it = store.intake_next()
        if not it:
            _WAKE.wait(5)
            _WAKE.clear()
            continue
        job = live.Job(uuid.uuid4().hex[:12], it["doc_id"], it["filename"], "batch")
        _register(job)
        store.intake_set(it["id"], state="running", job_id=job.id)
        store.x("update invoices set status='queued', updated_at=? where id=? and status='queued'", (store.now(), it["doc_id"]))
        live.run(job)
        err = next((e["message"] for e in job.events if e["type"] == "error"), None)
        store.intake_set(it["id"], state="error" if err else "done", error=err)


# ------------------------------------------------------------------ exports
LEDGER_COLS = ["id", "filename", "vendor", "uid", "number", "issued_on", "due_on", "currency", "amount", "iban", "reference",
               "machine_decision", "route", "p", "hard", "failed", "flags", "status", "status_by", "status_reason",
               "compute_ms", "updated_at"]


@app.get("/api/export/ledger.csv")
def export_csv(status: str | None = None):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(LEDGER_COLS)
    for r in store.invoices(status or None, "", 100000):
        w.writerow([";".join(r[c]) if isinstance(r[c], list) else ("" if r[c] is None else r[c]) for c in LEDGER_COLS])
    name = f"elsinore-ledger-{dt.date.today().isoformat()}.csv"
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export/ledger.json")
def export_json(status: str | None = None):
    rows = [{c: r[c] for c in LEDGER_COLS} for r in store.invoices(status or None, "", 100000)]
    name = f"elsinore-ledger-{dt.date.today().isoformat()}.json"
    return Response(json.dumps(rows, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ dashboard
@app.get("/api/dashboard")
def dashboard():
    rows = store.invoices(None, "", 100000)
    done = [r for r in rows if r["status"] not in ("queued", "error") and r["machine_decision"]]
    touched = {a["doc_id"] for a in store.q("select distinct doc_id from actions where actor != 'system' and doc_id is not null")}
    today = dt.date.today()

    def money(sel):
        out = {}
        for r in sel:
            if r["amount"] is not None:
                c = r["currency"] or "CHF"
                out[c] = round(out.get(c, 0) + float(r["amount"]), 2)
        return out

    by = {k: [r for r in rows if r["status"] == k] for k in STATUS_ORDER}
    auto = [r for r in done if r["id"] not in touched and r["status"] in ("approved", "rejected")]
    rules: dict[str, dict] = {}
    for r in by["rejected"]:
        for h in [x for x in (r["hard"] or "").split(",") if x]:
            d = rules.setdefault(h, {"rule": h, "n": 0, "amount": {}})
            d["n"] += 1
            if r["amount"] is not None:
                c = r["currency"] or "CHF"
                d["amount"][c] = round(d["amount"].get(c, 0) + float(r["amount"]), 2)
    buckets = [("overdue", None, -1), ("0–7 days", 0, 7), ("8–14 days", 8, 14), ("15–30 days", 15, 30), ("later", 31, None)]
    due = []
    open_ = by["approved"] + by["needs_review"]
    for label, lo, hi in buckets:
        sel = []
        for r in open_:
            try:
                d = (dt.date.fromisoformat(str(r["due_on"])[:10]) - today).days
            except Exception:
                continue
            if (lo is None and d < 0) or (lo is not None and d >= lo and (hi is None or d <= hi)):
                sel.append(r)
        due.append(dict(label=label, n=len(sel), amount=money(sel)))
    days = []
    for i in range(13, -1, -1):
        d = (today - dt.timedelta(days=i)).isoformat()
        sel = [r for r in done if (r["updated_at"] or "")[:10] == d]
        days.append(dict(day=d, n=len(sel), stopped=sum(r["machine_decision"] == "not_pay" for r in sel)))
    ms = [r["compute_ms"] for r in done if r["compute_ms"]]
    return dict(
        total=len(rows), processed=len(done), counts={k: len(v) for k, v in by.items()},
        amount_processed=money(done), amount_paid=money(by["paid"]), amount_to_pay=money(by["approved"]),
        amount_stopped=money(by["rejected"]), amount_review=money(by["needs_review"]),
        straight_through=round(len(auto) / len(done), 4) if done else None, n_auto=len(auto), n_touched=len(touched & {r["id"] for r in done}),
        median_ms=round(statistics.median(ms)) if ms else None, rules=sorted(rules.values(), key=lambda d: -d["n"]),
        due=due, days=days, reviewed_in_context=0 if MODEL.extra is None else int(len(MODEL.extra)),
        recent=store.actions(None, 15), settings=store.settings(), today=today.isoformat())


# ------------------------------------------------------------------ vendors, blacklist, settings
def _vd(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/vendors")
def vendor_list(q: str = ""):
    return {"vendors": VD.vendor_list(q), "requests": VD.iban_requests()}


@app.post("/api/vendors")
async def vendor_add(request: Request):
    b = await request.json()
    return _vd(VD.add_vendor, b, _body_actor(b))


@app.post("/api/vendors/{key}/iban-request")
async def vendor_iban(key: int, request: Request):
    b = await request.json()
    return _vd(VD.request_iban, key, b.get("iban") or "", b.get("reason") or "", _body_actor(b))


@app.post("/api/iban-requests/{rid}")
async def iban_decide(rid: int, request: Request):
    b = await request.json()
    actor = _body_actor(b)
    if b.get("decision") == "revert":
        _vd(VD.revert_iban, rid, actor)
    elif b.get("decision") in ("approved", "rejected"):
        _vd(VD.decide_iban, rid, b["decision"], actor, (b.get("note") or "")[:300])
    else:
        raise HTTPException(400, "decision must be approved, rejected or revert")
    return {"requests": VD.iban_requests()}


@app.get("/api/blacklist")
def blacklist_list():
    return {"entries": VD.blacklist()}


@app.post("/api/blacklist")
async def blacklist_add(request: Request):
    b = await request.json()
    _vd(VD.add_blacklist, b, _body_actor(b))
    return {"entries": VD.blacklist()}


@app.post("/api/blacklist/{bid}/remove")
async def blacklist_remove(bid: int, request: Request):
    b = await request.json()
    VD.remove_blacklist(bid, _body_actor(b))
    return {"entries": VD.blacklist()}


@app.get("/api/settings")
def get_settings():
    return store.settings()


@app.post("/api/settings")
async def set_settings(request: Request):
    b = await request.json()
    actor = _body_actor(b)
    changed = {}
    if "approval_limit" in b:
        try:
            v = max(0.0, float(b["approval_limit"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "approval limit must be a number")
        changed["approval_limit"] = v
    for k in ("review_soft_flags", "learn_from_reviews"):
        if k in b:
            changed[k] = bool(b[k])
    for k, v in changed.items():
        store.set_setting(k, v)
    if changed:
        store.log_action(None, actor, "settings changed", "", changed)
        MODEL.load_reviews()
    return store.settings()


@app.get("/api/page/{doc_id}/{n}.jpg")
def page_image(doc_id: str, n: int, r: int = 0):
    try:
        pdf = live.find_pdf(doc_id)
    except FileNotFoundError:
        raise HTTPException(404, "unknown document")
    if r not in (0, 90, 180, 270) or n < 0 or n > 200:
        raise HTTPException(400, "bad page")
    try:
        meta = PG.render(pdf, n, r)
    except (IndexError, ValueError):
        raise HTTPException(404, "no such page")
    return Response(meta["jpeg"], media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.exception_handler(Exception)
async def _err(_, exc: Exception):
    return JSONResponse({"error": str(exc)}, status_code=500)


def main() -> None:
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    print(f"Elsinore accounts payable desk -> http://{a.host}:{a.port}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
