"""Runs the Elsinore pipeline on one document and publishes every step as an event.

Two modes, same events:
  * live    - an uploaded PDF (or a dataset PDF with no cache): real OCR, real Apertus calls, page by page
  * replay  - a dataset document already in cache/: OCR and extraction come from the caches, paced so the
              scan is watchable; audit, TabPFN and routing are recomputed for real every time.

Every Apertus request made while a job runs is recorded (request, structured response, latency, cache)
by wrapping `elsinore.apertus.chat`; the pipeline code itself is untouched.
"""
from __future__ import annotations

import json
import re
import threading
import time
import traceback
from pathlib import Path

import pandas as pd

from elsinore import apertus, audit, config, confirm as CF, decide, extract, ingest, orchestrator

from . import checks as CK
from . import explain as EX
from . import pages as PG
from . import store
from . import vendors as VD
from .risk import MODEL

ROOT = Path(__file__).resolve().parent
UPLOAD_DIR = config.CACHE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DOC_RE = re.compile(r"^(doc|up)-[0-9a-f]{12}$")
PIPELINE_LOCK = threading.Lock()   # one document at a time: OCR engine + GPU are shared
PACE = {"batch": 0.0, "fast": 0.25, "normal": 1.0, "presenter": 1.8}
AMOUNT_KEYS = {"subtotal", "vat", "total"}
DATE_KEYS = {"issued_on", "due_on"}


def find_pdf(doc_id: str) -> Path:
    if not DOC_RE.match(doc_id):
        raise FileNotFoundError(doc_id)
    for d in (config.TRAIN_DIR, config.TEST_DIR, UPLOAD_DIR):
        p = d / f"{doc_id}.pdf"
        if p.exists():
            return p
    raise FileNotFoundError(doc_id)


def split_of(doc_id: str) -> str:
    if doc_id.startswith("up-"):
        return "upload"
    return "train" if (config.TRAIN_DIR / f"{doc_id}.pdf").exists() else "test"


# ------------------------------------------------------------------ job + event log
class Job:
    def __init__(self, jid: str, doc_id: str, filename: str, pace: str, kind: str = "run",
                 corrections: dict | None = None, actor: str = ""):
        self.id, self.doc_id, self.filename = jid, doc_id, filename
        self.pace = PACE.get(pace, 1.0)
        self.kind, self.corrections, self.actor = kind, corrections, actor
        self.ext, self.checks, self.features = {}, [], {}
        self.events: list[dict] = []
        self.finished = False
        self.t0 = time.perf_counter()
        self.n_llm = 0
        self.purpose = "apertus"
        self.purpose_n = 0
        self.paused = 0.0          # seconds slept on purpose so the animation can be watched
        self.marks: dict[str, tuple[float, float]] = {}

    def emit(self, type_: str, **data) -> None:
        data["type"] = type_
        data["t"] = round(time.perf_counter() - self.t0, 3)
        self.events.append(_clean(data))

    def wait(self, seconds: float) -> None:
        self.pause(seconds * self.pace)

    def pause(self, seconds: float) -> None:
        """Sleep for the viewer's sake; excluded from every reported timing."""
        seconds = max(0.0, seconds)
        time.sleep(seconds)
        self.paused += seconds


def _clean(o):
    """JSON-safe copy: numpy scalars -> Python, NaN/inf -> None (browsers reject NaN in JSON)."""
    import math

    import numpy as np
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if (math.isnan(o) or math.isinf(o)) else float(o)
    if o is None or isinstance(o, str):
        return o
    return str(o)


# ------------------------------------------------------------------ Apertus recorder
_tls = threading.local()
_orig_chat = apertus.chat


def _excerpt(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + f"\n… [{len(s) - n:,} more characters]"


def _recording_chat(messages, model=None, **kw):
    job: Job | None = getattr(_tls, "job", None)
    if job is None:
        return _orig_chat(messages, model, **kw)
    job.n_llm += 1
    job.purpose_n += 1
    cid = job.n_llm
    purpose = job.purpose if job.purpose_n == 1 else f"{job.purpose} · pass {job.purpose_n}"
    schema = kw.get("schema")
    req = dict(model=model or config.MODEL_EXTRACT, temperature=kw.get("temperature", 0.0),
               max_tokens=kw.get("max_tokens", 2048),
               decoding="json_schema (guided)" if schema else ("tool calling" if kw.get("tools") else "free text"),
               schema_fields=list((schema or {}).get("properties", {}).keys()),
               messages=[dict(role=m["role"], chars=len(str(m.get("content") or "")),
                              content=_excerpt(str(m.get("content") or ""), 2600 if m["role"] == "system" else 1800))
                         for m in messages])
    job.emit("llm", id=cid, state="start", purpose=purpose, request=req)
    t = time.perf_counter()
    try:
        msg = _orig_chat(messages, model, **kw)
    except Exception as e:
        job.emit("llm", id=cid, state="error", purpose=purpose, error=str(e)[:400])
        raise
    ms = round((time.perf_counter() - t) * 1000)
    content = msg.get("content") or ""
    try:
        parsed = json.loads(content)
    except Exception:
        parsed = None
    job.emit("llm", id=cid, state="done", purpose=purpose, ms=ms, cached=ms < 60,
             response=parsed if parsed is not None else content, tool_calls=msg.get("tool_calls"))
    return msg


apertus.chat = _recording_chat


class _purpose:
    def __init__(self, job: Job, name: str):
        self.job, self.name = job, name

    def __enter__(self):
        self.job.purpose, self.job.purpose_n = self.name, 0
        _tls.job = self.job

    def __exit__(self, *a):
        _tls.job = None


# ------------------------------------------------------------------ the run
def run(job: Job) -> None:
    try:
        if PIPELINE_LOCK.locked():
            job.emit("queued", message="waiting for the document ahead of this one")
        with PIPELINE_LOCK:
            _run(job)
    except Exception as e:
        job.emit("error", message=str(e), trace=traceback.format_exc()[-1800:])
    finally:
        try:
            store.record_job(job, job.kind)
            inv = store.invoice(job.doc_id)
            if inv and any(e["type"] == "decision" for e in job.events):
                job.emit("workflow", status=inv["status"], status_by=inv["status_by"], reason=inv["status_reason"],
                         machine_decision=inv["machine_decision"], corrections=inv["corrections"],
                         approval_limit=store.settings().get("approval_limit"))
        except Exception:
            traceback.print_exc()
        job.finished = True


def parse_correction(key: str, value):
    """A reviewer's typed value, normalised the way the pipeline normalises extracted values."""
    from elsinore.normalize import clean_iban, clean_uid, parse_amount, parse_date
    if value is None or str(value).strip() == "":
        return None
    v = str(value).strip()
    if key in AMOUNT_KEYS:
        a = parse_amount(v)
        if a is None:
            raise ValueError(f"{key}: not an amount")
        return a
    if key in DATE_KEYS:
        d = parse_date(v)
        if d is None:
            raise ValueError(f"{key}: not a date (use YYYY-MM-DD)")
        return d.isoformat()
    if key == "payment.iban":
        return clean_iban(v)
    if key == "issuer.uid":
        return clean_uid(v) or v
    if key == "currency":
        return v.upper()[:3]
    return v


def _apply_corrections(ext: dict, aux: dict, corr: dict) -> None:
    for key, val in corr.items():
        if key == "vat":
            aux["vat_sum"] = val
        elif key == "recipient":
            aux["recipient_name"] = val
            aux.pop("recipient_name_snapped", None)
        else:
            d = ext
            parts = key.split(".")
            for k in parts[:-1]:
                d = d.setdefault(k, {}) if isinstance(d.get(k), dict) or d.get(k) is None else d[k]
            d[parts[-1]] = val


def _stage(job: Job, name: str, state: str, t0: float | None = None, **kw):
    """ms = time the stage actually computed; wall_ms also includes the pacing pauses."""
    now = time.perf_counter()
    if state == "start":
        job.marks[name] = (now, job.paused)
    elif name in job.marks:
        t_start, p_start = job.marks[name]
        wall = now - t_start
        kw["wall_ms"] = round(wall * 1000)
        kw["ms"] = round(max(0.0, wall - (job.paused - p_start)) * 1000)
    job.emit("stage", stage=name, state=state, **kw)


def _run(job: Job) -> None:
    doc_id = job.doc_id
    pdf = find_pdf(doc_id)
    split = split_of(doc_id)
    cached_ocr = ingest.cache_path(doc_id).exists()
    cached_ext = (config.EXTRACT_CACHE / f"{doc_id}.json").exists()
    mode = "replay" if (cached_ocr and cached_ext) else "live"
    job.emit("job", doc_id=doc_id, filename=job.filename, split=split, mode=mode,
             models=dict(extract=config.MODEL_EXTRACT, judge=config.MODEL_JUDGE, explain=config.MODEL_AGENT),
             model_ready=MODEL.ready.is_set())

    # ---------------------------------------------------------------- 1 ingest
    t = time.perf_counter()
    _stage(job, "ingest", "start")
    sweep = 1.5
    if cached_ocr:
        rec = ingest.load(doc_id)
        for p in rec["pages"]:
            meta = PG.render(pdf, p["page"], p.get("rotation", 0))
            _emit_page(job, doc_id, p, meta, rec["n_pages"])
            job.emit("scan", page=p["page"], state="start", engine=_engine(p))
            job.wait(0.45)
            lines = PG.page_lines(pdf, p, meta)
            job.emit("words", page=p["page"], words=PG.compact_words(lines), engine=_engine(p),
                     mean_score=round(p.get("mean_score", 1.0), 4), sweep_ms=round(sweep * 1000 * job.pace),
                     cached=True, original_seconds=rec.get("seconds"))
            job.wait(sweep)
    else:
        rec = _live_ingest(job, pdf, sweep)
    qr = rec.get("qr") or []
    job.emit("qr", found=bool(qr), count=len(qr))
    _stage(job, "ingest", "done", t, pages=rec["n_pages"], digital=rec["digital"], qr=bool(qr),
           cached=cached_ocr)

    # ---------------------------------------------------------------- 2 extract
    t = time.perf_counter()
    _stage(job, "extract", "start")
    if cached_ext:
        res = extract.load(doc_id)
        _replay_llm(job, rec, res)
    else:
        with _purpose(job, "span extraction"):
            res = extract.extract_doc(doc_id)
    ext, aux, spans = res["extraction"], res["aux"], res.get("spans") or {}
    corr = job.corrections if job.corrections is not None else store.corrections(doc_id)
    if corr:
        import copy
        ext, aux = copy.deepcopy(ext), copy.deepcopy(aux)
        _apply_corrections(ext, aux, corr)
    fields = CK.field_values(ext, aux)
    for f in fields:
        if f["key"] in corr:
            f["source"] = "reviewer"
    job.ext = ext
    job.emit("extraction", fields=fields, extraction=ext, spans=spans,
             qr=_qr_summary(aux.get("qr")), rescue=aux.get("rescue"), llm_error=aux.get("llm_error"))
    page_lines = []
    for p in rec["pages"]:
        meta = PG.render(pdf, p["page"], p.get("rotation", 0))
        page_lines.append(PG.page_lines(pdf, p, meta))
    boxes = PG.locate(page_lines, PG.targets(ext, spans, aux))
    job.emit("boxes", boxes=boxes)
    _stage(job, "extract", "done", t, fields=sum(f["value"] not in (None, "") for f in fields), cached=cached_ext)
    job.wait(0.6)

    # ---------------------------------------------------------------- 3 audit
    t = time.perf_counter()
    _stage(job, "audit", "start")
    if not MODEL.ready.is_set():
        job.emit("info", message="loading the ERP feature table and TabPFN weights (first run only)")
    MODEL.ready.wait()
    with VD.current_doc(doc_id):
        F, why = audit.audit(ext, aux, MODEL.corpus_for(doc_id, ext))
        ctx = CK.vendor_context(ext)
    hard = audit.hard_flags(F)
    job.features = F
    with VD.current_doc(doc_id):
        conf = CF.confirm(ext, aux, rec)          # second reads of the page: confirmed / contradicted rules
    checks = CK.build_checks(F, ext, aux, ctx, conf)
    status = CK.field_status(fields, checks)
    job.checks = checks
    job.emit("audit", checks=checks, findings=why, hard=hard, context=ctx,
             second_read={h: conf.get(h) for h in hard if conf.get(h)}, reads=conf.get("reads"))
    job.wait(0.12 * len(checks))
    job.emit("verdicts", status=status)
    _stage(job, "audit", "done", t, hard=len(hard), failed=sum(c["status"] == "fail" for c in checks),
           warned=sum(c["status"] == "warn" for c in checks))

    # ---------------------------------------------------------------- 4 classify
    t = time.perf_counter()
    _stage(job, "classify", "start")
    job.emit("tabpfn", state="start", device=MODEL.device())
    try:
        r = MODEL.predict(doc_id, F)
        p = p_model = r["p"]
        dec = decide.combine(F, p, hard, confirm=conf, ood=r.get("ood"))
        if dec["veto"]:
            r["status"], r["note"] = "overridden", f"a veto rule ({', '.join(dec['veto'])}) decides not_pay; P shown for comparison"
        elif dec["misread"]:
            r["status"], r["note"] = "uncertain", f"a second read contradicts {', '.join(dec['misread'])} (possible misread): a person checks the value"
        elif dec["drift"]:
            r["status"], r["note"] = "uncertain", f"this invoice is unlike the training rows ({', '.join(dec['drift'])}): the score is not evidence, Apertus and a person decide"
        elif dec["evidence"] and dec["agree"]:
            r["status"], r["note"] = "decisive", f"rule ({', '.join(dec['evidence'])}) and TabPFN agree: not pay"
        elif dec["evidence"]:
            r["status"], r["note"] = "uncertain", f"rule ({', '.join(dec['evidence'])}) fired but TabPFN says {dec['model_says']}: Apertus and a person decide"
        elif dec["disposition"] != "review":
            r["status"], r["note"] = "decisive", "no rule fired, outside the uncertainty band: TabPFN decides"
        elif dec["watch"]:
            r["status"], r["note"] = "uncertain", f"warning sign(s) no rule or training example covers ({', '.join(dec['watch'])}): Apertus and a person decide"
        else:
            r["status"], r["note"] = "uncertain", "inside the uncertainty band: Apertus adjudicates"
        r.update(rules_say=dec["rules_say"], model_says=dec["model_says"], agree=dec["agree"], watch=dec["watch"],
                 misread=dec["misread"])
        job.emit("tabpfn", state="done", **r)
    except Exception as e:
        p, p_model = (1.0 if hard else 0.5), None   # no score: decide.combine reads None as unsure, nothing paid unseen
        r = {}
        job.emit("tabpfn", state="error", error=str(e)[:300])
    _stage(job, "classify", "done", t, p=p)

    # ---------------------------------------------------------------- 5 decide
    t = time.perf_counter()
    _stage(job, "decide", "start")
    row = pd.Series({**F, "id": doc_id, "hard": ",".join(hard), "findings": " | ".join(why)})
    dec = decide.combine(F, p_model, hard, confirm=conf, ood=r.get("ood"))
    with _purpose(job, "adjudication"):
        decision, route, judge = orchestrator.route(row, p, use_judge=True, dec=dec)
    job.emit("decision", disposition=decision, route=route, p=p, hard=hard, judge=judge,
             rules_say=dec["rules_say"], model_says=dec["model_says"], agree=dec["agree"], watch=dec["watch"],
             misread=dec["misread"], misread_why=dec["misread_why"], suggest=dec["suggest"], drift=dec["drift"])
    doc = dict(extraction=ext, checks=checks, field_status=status, decision=decision, route=route, p=p, context=ctx)
    try:
        with _purpose(job, "explanation"):
            exp, source = EX.explain(doc), "apertus"
    except Exception as e:
        exp, source = EX.fallback(doc), f"fallback ({type(e).__name__})"
    job.emit("explanation", source=source, **exp)
    gt = CK.ground_truth(doc_id)
    if gt:
        cmp = CK.compare_gt(ext, gt)
        job.emit("truth", fields=cmp, disposition=gt["disposition"], decision_match=gt["disposition"] == decision,
                 n_fields=len(cmp), n_match=sum(v["match"] for v in cmp.values()))
    _stage(job, "decide", "done", t, decision=decision)
    wall = time.perf_counter() - job.t0
    stage_ms = sum(e["ms"] for e in job.events if e["type"] == "stage" and e.get("ms") is not None)
    first = job.marks.get("ingest", (job.t0, 0.0))[0]
    job.emit("done", total_ms=stage_ms, wall_ms=round(wall * 1000), paused_ms=round(job.paused * 1000),
             startup_ms=round((first - job.t0) * 1000), llm_calls=job.n_llm, mode=mode)


def _engine(p: dict) -> str:
    return "PDF text layer" if p["source"] == "native" else "PP-OCRv6 · RapidOCR / ONNX"


def _emit_page(job: Job, doc_id: str, p: dict, meta: dict, n_pages: int) -> None:
    rot = p.get("rotation", 0)
    job.emit("page", page=p["page"], n_pages=n_pages, w=meta["w"], h=meta["h"], source=p["source"],
             rotation=rot, qr=meta["qr"], url=f"/api/page/{doc_id}/{p['page']}.jpg?r={rot}")


def _live_ingest(job: Job, pdf: Path, sweep: float) -> dict:
    doc_id = job.doc_id
    starts: dict[int, float] = {}

    def on_start(pno, n, digital):
        starts[pno] = time.perf_counter()
        meta = PG.render(pdf, pno, 0)
        job.emit("page", page=pno, n_pages=n, w=meta["w"], h=meta["h"], source="native" if digital else "ocr",
                 rotation=0, qr=meta["qr"], url=f"/api/page/{doc_id}/{pno}.jpg?r=0")
        job.emit("scan", page=pno, state="start", live=True,
                 engine="PDF text layer" if digital else "PP-OCRv6 · RapidOCR / ONNX")

    def on_page(pno, prec):
        ms = round((time.perf_counter() - starts.get(pno, time.perf_counter())) * 1000)
        meta = PG.render(pdf, pno, prec.get("rotation", 0))
        if prec.get("rotation"):
            _emit_page(job, doc_id, prec, meta, 0)
        lines = PG.page_lines(pdf, prec, meta)
        job.emit("words", page=pno, words=PG.compact_words(lines), engine=_engine(prec), ms=ms,
                 mean_score=round(prec.get("mean_score", 1.0), 4), sweep_ms=round(sweep * 1000 * 0.7),
                 cached=False)
        job.pause(sweep * 0.7)

    rec = ingest.ingest_pdf(pdf, on_page_start=on_start, on_page=on_page)
    ingest.cache_path(doc_id).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return ingest.load(doc_id)


def _replay_llm(job: Job, rec: dict, res: dict) -> None:
    """Show the extraction call as it was made: same system prompt, same document text, cached answer."""
    job.n_llm += 1
    user = "Invoice text:\n\n" + extract.doc_text(rec) + "\n\nReturn the fields as JSON (verbatim spans)."
    req = dict(model=config.MODEL_EXTRACT, temperature=0.0, max_tokens=1200, decoding="json_schema (guided)",
               schema_fields=list(extract.SPAN_SCHEMA["properties"].keys()),
               messages=[dict(role="system", chars=len(extract.SYSTEM), content=_excerpt(extract.SYSTEM, 2600)),
                         dict(role="user", chars=len(user), content=_excerpt(user, 1800))])
    rescue = (res["aux"] or {}).get("rescue")
    purpose = "span extraction" + (" + rescue pass" if rescue else "")
    job.emit("llm", id=job.n_llm, state="start", purpose=purpose, request=req)
    job.wait(0.9)
    job.emit("llm", id=job.n_llm, state="done", purpose=purpose, ms=None, cached=True, replay=True,
             response={k: v for k, v in (res.get("spans") or {}).items() if not k.startswith("_")},
             note="replayed from cache/extract (the batch run's answer, byte for byte)")


def _qr_summary(qr: dict | None) -> dict | None:
    if not qr:
        return None
    c = qr.get("creditor") or {}
    return dict(iban=qr.get("iban"), amount=qr.get("amount"), currency=qr.get("currency"),
                creditor=c.get("name"), reference=qr.get("reference"), message=qr.get("message"))
