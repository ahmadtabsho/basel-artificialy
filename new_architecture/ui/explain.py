"""Apertus explains the decision field by field (schema-constrained JSON).

The decision is already made by the deterministic rules / TabPFN / adjudicator; this call only turns
the evidence into plain words for the reviewer. It sees the same evidence the checks used and is told
not to add facts. Responses are cached by request hash like every other Apertus call.
"""
from __future__ import annotations

import json

from elsinore import apertus, config

SYSTEM = """You are the audit explainer in the accounts-payable department of Elsinore Research AG (Basel).
An invoice has been processed by an automated pipeline: fields were extracted, checked against the ERP \
(vendor master data, blacklist, paid invoices) and by accounting arithmetic, and a decision was taken.
Explain the result to a human reviewer.

Rules:
- Use ONLY the evidence given. Never invent amounts, names, IBANs or reasons.
- For each flagged field, say in one or two short sentences why it is not correct or suspicious, quoting \
the conflicting values (e.g. printed IBAN vs the IBAN in the vendor master).
- Do not change or question the decision; explain it.
- Plain English, no markdown."""


def _schema(flagged: list[str]) -> dict:
    props = {
        "headline": {"type": "string", "description": "One sentence, at most 16 words: the decision and its main reason"},
        "decision_reason": {"type": "string", "description": "Two or three sentences explaining the decision"},
        "recommended_action": {"type": "string", "description": "What the reviewer should do next, one sentence"},
    }
    if flagged:
        props["fields"] = {"type": "array", "minItems": len(flagged), "maxItems": len(flagged), "items": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "enum": flagged},
                "verdict": {"type": "string", "enum": ["incorrect", "suspicious"]},
                "reason": {"type": "string"},
                "evidence": {"type": "string", "description": "The conflicting values, quoted"},
            },
            "required": ["field", "verdict", "reason", "evidence"], "additionalProperties": False}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def explain(doc: dict) -> dict:
    """doc: extraction, checks, field_status, decision, route, p, context. Returns the parsed JSON."""
    flagged = [k for k, s in doc["field_status"].items() if s["status"] in ("fail", "warn")]
    failing = [dict(check=c["label"], result=c["status"], fields=c["fields"], detail=c["detail"],
                    decisive=c["hard"]) for c in doc["checks"] if c["status"] in ("fail", "warn")]
    evidence = {
        "decision": doc["decision"], "route": doc["route"], "p_not_pay_tabpfn": round(doc["p"], 4),
        "extracted_fields": doc["extraction"],
        "flagged_fields": {k: doc["field_status"][k]["status"] for k in flagged},
        "failed_or_warning_checks": failing,
        "erp_context": doc["context"],
    }
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "EVIDENCE (JSON):\n" + json.dumps(evidence, ensure_ascii=False, default=str)
             + "\n\nReturn the explanation as JSON."}]
    out = apertus.chat_json(msgs, _schema(flagged), model=config.MODEL_AGENT, max_tokens=900)
    # a reply cut short (token limit, runaway whitespace) can lose keys: keep what Apertus wrote, fill the rest
    fb = fallback(doc)
    for k in ("headline", "decision_reason", "recommended_action"):
        if not (out.get(k) or "").strip():
            out[k] = fb[k]
    if not isinstance(out.get("fields"), list):
        out["fields"] = fb["fields"]
    return out


def fallback(doc: dict) -> dict:
    """Deterministic explanation if the gateway is unreachable (marked as such in the UI)."""
    fields = []
    for c in doc["checks"]:
        if c["status"] in ("fail", "warn"):
            for k in c["fields"]:
                fields.append(dict(field=k, verdict="incorrect" if c["status"] == "fail" else "suspicious",
                                   reason=c["label"] + " failed", evidence=c["detail"]))
    head = "Pay: every decisive check passed." if doc["decision"] == "pay" else "Do not pay: a decisive check failed."
    return dict(headline=head, decision_reason="; ".join(f["reason"] for f in fields) or head,
                recommended_action="Review the flagged fields.", fields=fields)
