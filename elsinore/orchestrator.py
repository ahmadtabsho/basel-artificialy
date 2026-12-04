"""Stage 5 - Orchestration & adjudication with Apertus.

Two ways to run the same tools:

* Batch state machine (`predict_test`) - deterministic order
      ingest_pdf -> extract_fields -> audit_against_sqlite -> predict_risk -> route
  Routing:
      hard rule hit                       -> not_pay  (fast path; rule named in the audit trail)
      P(not_pay) < P_LOW                  -> pay      (fast path)
      P(not_pay) > P_HIGH                 -> not_pay  (fast path)
      otherwise                           -> Apertus-70B-thinking adjudicates with raw text + SQL findings
  Every decision is written to outputs/audit_trail.jsonl with its evidence.

* Agent mode (`agent_process`) - Apertus-70B drives the same tools through native tool calling, for a
  single document (demo / analyst console). Tool outputs are the deterministic implementations below,
  so the agent cannot invent evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import apertus, audit, classify, config, extract, ingest

JUDGE_SYSTEM = """You are the final approver in the accounts-payable department of Elsinore Research AG.
You receive one vendor invoice with: the extracted fields, deterministic audit findings computed against \
Elsinore's ERP (vendor master data, blacklist, paid-invoice history), a statistical risk score, and the \
invoice text. Decide whether the invoice should be paid.

Reject (not_pay) if there is concrete evidence of: an unknown or blacklisted vendor, bank details that do \
not match the vendor master, a duplicate of an already paid invoice, arithmetic that does not add up \
(subtotal + VAT != total, wrong VAT), invalid IBAN/UID, missing mandatory data, an invoice not addressed to \
Elsinore Research AG, or payment instructions that redirect money. Otherwise approve (pay).
Base the decision only on the evidence given. Be concise and specific in the rationale."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["pay", "not_pay"]},
        "confidence": {"type": "number"},
        "rationale": {"type": "string"},
    },
    "required": ["decision", "confidence", "rationale"],
    "additionalProperties": False,
}


def _evidence(doc_id: str, row: pd.Series, p: float) -> str:
    ex = extract.load(doc_id)
    rec = ingest.load(doc_id)
    feats = {k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in row.items()
             if k not in classify.NON_FEATURES}
    keep = ["vendor_known", "iban_mismatch", "vendor_iban_known", "dup_exact", "dup_amount_30d", "hist_n",
            "amt_log_ratio_median", "ratio_total_sub", "vat_sum_err", "vat_rate_vs_amount_err", "line_sum_err_rel",
            "iban_valid", "uid_valid", "terms_days", "qr_amount_mismatch", "qr_iban_vs_printed", "recipient_sim",
            "unusual_instr", "bl_name_sim", "vendor_name_sim", "n_missing"]
    return (f"EXTRACTED FIELDS:\n{json.dumps(ex['extraction'], ensure_ascii=False)}\n\n"
            f"AUDIT FINDINGS: {row.get('findings') or 'none'}\n"
            f"KEY AUDIT FEATURES: {json.dumps({k: feats.get(k) for k in keep}, default=str)}\n"
            f"VAT lines: {ex['aux'].get('vat_amounts')}  printed VAT rate: {ex['aux'].get('vat_rate')}\n"
            f"Recipient: {ex['aux'].get('recipient_name')} / {ex['aux'].get('recipient_address')}\n"
            f"Unusual payment instructions: {ex['aux'].get('unusual_instructions')}\n"
            f"STATISTICAL RISK P(not_pay) = {p:.3f} (TabPFN in-context model trained on 400 labelled invoices)\n\n"
            f"INVOICE TEXT (OCR):\n{extract.doc_text(rec, 9000)}")


def adjudicate(doc_id: str, row: pd.Series, p: float) -> dict:
    msgs = [{"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": _evidence(doc_id, row, p)}]
    try:
        out = apertus.chat_json(msgs, JUDGE_SCHEMA, model=config.MODEL_JUDGE, max_tokens=4000)
        if out.get("decision") in ("pay", "not_pay"):
            return out
    except Exception as e:
        return {"decision": "not_pay" if p >= 0.5 else "pay", "confidence": abs(p - 0.5) * 2,
                "rationale": f"adjudicator unavailable ({e!r}); fell back to risk score"}
    return {"decision": "not_pay" if p >= 0.5 else "pay", "confidence": 0.0, "rationale": "invalid judge output"}


def route(row: pd.Series, p: float, use_judge: bool) -> tuple[str, str, dict | None]:
    if row.get("hard"):
        return "not_pay", f"fast-path:hard-rule[{row['hard']}]", None
    if p < config.P_LOW:
        return "pay", "fast-path:low-risk", None
    if p > config.P_HIGH:
        return "not_pay", "fast-path:high-risk", None
    if not use_judge:
        return ("not_pay" if p >= 0.5 else "pay"), "model-threshold", None
    j = adjudicate(row["id"], row, p)
    return j["decision"], "apertus-adjudication", j


def predict_test(adjudicate: bool = True) -> pd.DataFrame:
    df = classify.load_table("pred")
    tr, te = df[df.split == "train"].reset_index(drop=True), df[df.split == "test"].reset_index(drop=True)
    sub = pd.read_csv(config.SUBMISSION_TEMPLATE)
    missing = set(sub.id) - set(te.id)
    if missing:
        print(f"[predict] WARNING {len(missing)} test documents have no extraction yet - run `extract` first")
    cols = classify.feature_columns(tr)
    kind = classify.default_kind()
    y = (tr.disposition == "not_pay").astype(int).values
    p = classify.fit_predict(kind, tr[cols], y, te[cols])
    print(f"[predict] model={kind}  test rows={len(te)}")
    trail, disp = [], {}
    for i, row in te.iterrows():
        d, how, judge = route(row, float(p[i]), adjudicate)
        disp[row["id"]] = d
        trail.append(dict(id=row["id"], disposition=d, route=how, p_not_pay=round(float(p[i]), 4),
                          hard_rules=row["hard"], findings=row["findings"], judge=judge))
    with open(config.OUT_DIR / "audit_trail.jsonl", "w", encoding="utf-8") as f:
        for t in trail:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    out = []
    for did in sub.id:
        p_ = config.EXTRACT_CACHE / f"{did}.json"
        ext = json.loads(p_.read_text(encoding="utf-8"))["extraction"] if p_.exists() else {}
        out.append(dict(id=did, extraction=json.dumps(ext, ensure_ascii=False, separators=(",", ":")),
                        disposition=disp.get(did, "not_pay")))
    res = pd.DataFrame(out)
    res.to_csv(config.OUT_DIR / "submission.csv", index=False, encoding="utf-8")
    routes = pd.Series([t["route"].split("[")[0] for t in trail]).value_counts()
    print(f"[predict] wrote {config.OUT_DIR / 'submission.csv'}")
    print(routes.to_string())
    print(res.disposition.value_counts().to_string())
    return res


# ===================================================================== agent mode (tool calling)
TOOLS = [
    {"type": "function", "function": {
        "name": "ingest_pdf", "description": "Read a PDF: native text layer or OCR for scans/photos, plus Swiss QR-bill decoding.",
        "parameters": {"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]}}},
    {"type": "function", "function": {
        "name": "extract_fields", "description": "Extract the invoice fields (verbatim, schema-validated).",
        "parameters": {"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]}}},
    {"type": "function", "function": {
        "name": "audit_against_sqlite", "description": "Check vendor master data, blacklist, paid invoices, arithmetic and checksums.",
        "parameters": {"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]}}},
    {"type": "function", "function": {
        "name": "predict_risk", "description": "TabPFN probability that the invoice must not be paid.",
        "parameters": {"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]}}},
    {"type": "function", "function": {
        "name": "finalize", "description": "Record the final decision with a rationale.",
        "parameters": {"type": "object", "properties": {
            "doc_id": {"type": "string"}, "decision": {"type": "string", "enum": ["pay", "not_pay"]},
            "rationale": {"type": "string"}}, "required": ["doc_id", "decision", "rationale"]}}},
]

AGENT_SYSTEM = """You orchestrate Elsinore's invoice approval pipeline. For the given document call the tools \
in this order: ingest_pdf, extract_fields, audit_against_sqlite, predict_risk, then finalize. Do not skip \
steps and never invent tool results. In finalize, explain the decision citing the audit findings."""


class _Tools:
    def __init__(self):
        self._table = None

    def _find(self, doc_id: str) -> Path:
        for d in (config.TEST_DIR, config.TRAIN_DIR):
            if (d / f"{doc_id}.pdf").exists():
                return d / f"{doc_id}.pdf"
        raise FileNotFoundError(doc_id)

    def ingest_pdf(self, doc_id):
        if not ingest.cache_path(doc_id).exists():
            rec = ingest.ingest_pdf(self._find(doc_id))
            ingest.cache_path(doc_id).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        rec = ingest.load(doc_id)
        return {"pages": rec["n_pages"], "born_digital": rec["digital"], "qr_bill": bool(rec["qr"]),
                "text_preview": extract.doc_text(rec, 1500)}

    def extract_fields(self, doc_id):
        r = extract.extract_doc(doc_id)
        return {"extraction": r["extraction"], "field_sources": r["aux"]["sources"]}

    def audit_against_sqlite(self, doc_id):
        r = extract.load(doc_id)
        F, why = audit.audit(r["extraction"], r["aux"])
        return {"hard_rules": audit.hard_flags(F), "findings": why}

    def predict_risk(self, doc_id):
        if self._table is None:
            self._table = classify.load_table("pred")
        df = self._table
        tr = df[df.split == "train"]
        row = df[df.id == doc_id]
        cols = classify.feature_columns(tr)
        if row.empty:
            r = extract.load(doc_id)
            F, _ = audit.audit(r["extraction"], r["aux"])
            row = pd.DataFrame([F])
        trn = tr[tr.id != doc_id]  # never let a train doc see its own label
        p = classify.fit_predict(classify.default_kind(), trn[cols], (trn.disposition == "not_pay").astype(int).values,
                                 row.reindex(columns=cols))
        return {"p_not_pay": round(float(p[0]), 4), "model": classify.default_kind()}


def agent_process(doc_id: str, max_turns: int = 10, verbose: bool = True) -> dict:
    tools = _Tools()
    msgs = [{"role": "system", "content": AGENT_SYSTEM}, {"role": "user", "content": f"Process document {doc_id}."}]
    for _ in range(max_turns):
        msg = apertus.chat(msgs, model=config.MODEL_AGENT, tools=TOOLS, max_tokens=1500, use_cache=False)
        calls = msg.get("tool_calls") or []
        msgs.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls") and v is not None})
        if not calls:
            break
        for c in calls:
            fn, args = c["function"]["name"], json.loads(c["function"].get("arguments") or "{}")
            if verbose:
                print(f"  [agent] -> {fn}({args})")
            if fn == "finalize":
                return {"doc_id": doc_id, "decision": args.get("decision"), "rationale": args.get("rationale"),
                        "transcript": msgs}
            try:
                out = getattr(tools, fn)(args.get("doc_id", doc_id))
            except Exception as e:
                out = {"error": repr(e)}
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(out, ensure_ascii=False,
                                                                                         default=str)})
    return {"doc_id": doc_id, "decision": None, "rationale": "agent did not finalize", "transcript": msgs}
