"""Run the full pipeline on the synthetic robustness invoices and compare with robustness/expected.json.

    python scripts/robustness_check.py            # uses caches if present
    python scripts/robustness_check.py --fresh    # re-run OCR + Apertus extraction from scratch
    python scripts/robustness_check.py robustness/stress   # another folder with its own expected.json

Stages: ingest (OCR) -> Apertus span extraction + fusion -> SQL audit + second-read confirmation -> TabPFN +
drift check -> routing (decide.combine; a review goes to the Apertus judge).

expected.json per document:
    decide       accepted dispositions before the judge (pay | not_pay | review)
    route        accepted route classes: veto, evidence, model, misread, ood, review, pay
    disposition  accepted final dispositions after the judge, or null when only `decide` and `route` count
(an older expected.json with a single `disposition` string is read as decide = disposition = that value.)
The feature table is rebuilt for TabPFN's context (outputs/features_pred.csv is rewritten with the same rows).
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import pandas as pd  # noqa: E402

from elsinore import audit, classify, confirm as CF, decide, extract, ingest, ood as OOD, orchestrator  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIR = next((ROOT / a for a in sys.argv[1:] if not a.startswith("--")), ROOT / "robustness")


def flat(d: dict, pre: str = "") -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flat(v, f"{pre}{k}."))
        else:
            out[f"{pre}{k}"] = v
    return out


def same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 0.005
    return a == b


def route_class(route: str) -> str:
    for key, cls in (("hard-rule+tabpfn", "evidence"), ("hard-rule[", "veto"), ("low-risk", "pay"),
                     ("high-risk", "model"), ("misread", "misread"), ("ood[", "ood")):
        if key in route:
            return cls
    return "review"


def as_list(v):
    return None if v is None else (v if isinstance(v, list) else [v])


def main() -> None:
    fresh = "--fresh" in sys.argv
    expected = json.loads((DIR / "expected.json").read_text(encoding="utf-8"))
    tools = orchestrator._Tools()
    summary, timing, results = [], {}, {}
    tools._table = classify.load_table("pred")         # the feature table, built once (TabPFN context + drift)
    tr = tools._table[tools._table.split == "train"]
    prof = OOD.profile(tr[classify.feature_columns(tr)])
    for doc_id, exp in expected.items():
        want_decide = as_list(exp.get("decide")) or as_list(exp["disposition"])
        want_route, want_final = as_list(exp.get("route")), as_list(exp["disposition"])
        print(f"\n=== {doc_id}   expected: {want_decide} via {want_route}  ({exp['reason']})")
        pdf = DIR / f"{doc_id}.pdf"
        if fresh or not ingest.cache_path(doc_id).exists():
            rec = ingest.ingest_pdf(pdf)
            timing.setdefault(doc_id, {})["ocr_s"] = rec["seconds"]
            ingest.cache_path(doc_id).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            print(f"[ingest] pages={rec['n_pages']} digital={rec['digital']} qr={bool(rec['qr'])} "
                  f"{rec['seconds']:.1f}s")
        t0 = time.perf_counter()
        res = extract.extract_doc(doc_id, overwrite=fresh)
        timing.setdefault(doc_id, {})["extract_s"] = round(time.perf_counter() - t0, 2)
        ext, aux = res["extraction"], res["aux"]
        if aux.get("llm_error"):
            print(f"[extract] LLM ERROR: {aux['llm_error']}")
        if aux.get("rescue"):
            print(f"[extract] rescue pass: {aux['rescue']}")

        got, want = flat(ext), flat(exp["extraction"])
        ok = 0
        print(f"{'field':28} {'ok':3} {'extracted':34} expected")
        for k, w in want.items():
            g = got.get(k)
            m = same(g, w)
            ok += m
            src = (aux.get("sources") or {}).get(k.replace("payment.", "payment.").replace("issuer.address.", "issuer."), "")
            print(f"{k:28} {'✓' if m else '✗':3} {str(g):34} {'' if m else w}  {src if not m else ''}")
        print(f"[extract] {ok}/{len(want)} fields correct")

        F, why = audit.audit(ext, aux)
        hard = audit.hard_flags(F)
        conf = CF.for_doc(doc_id, ext, aux)
        p = tools.predict_risk(doc_id)["p_not_pay"]
        rep = OOD.report(prof, F)
        dec = decide.combine(F, p, hard, confirm=conf, ood=rep)
        row = pd.Series({**F, "id": doc_id, "hard": ",".join(hard), "findings": " | ".join(why)})
        decision, route, judge = orchestrator.route(row, p, use_judge=True, dec=dec)
        cls = route_class(dec["route"])
        ok_d, ok_r = dec["disposition"] in want_decide, want_route is None or cls in want_route
        ok_f = want_final is None or decision in want_final
        second = {h: conf.get(h) for h in hard if h in conf}
        print(f"[audit] hard rules: {hard or 'none'}   second read: {second or '-'}  reads: {conf.get('reads')}")
        print(f"[audit] findings: {why or 'none'}")
        if dec["misread"]:
            print(f"[confirm] misread: {dec['misread_why']}  suggest {dec['suggest']}")
        drift = [d["feature"] for d in rep["drift"]]
        print(f"[tabpfn] P(not_pay)={p:.4f}  drift: {drift or 'none'}{'  -> OUT OF DISTRIBUTION' if rep['ood'] else ''}")
        print(f"[decide] {dec['disposition']} via {dec['route']} ({cls})  -> final {decision} via {route}   "
              f"{'CORRECT' if ok_d and ok_r and ok_f else 'WRONG'}")
        if judge:
            print(f"[judge] {judge}")
        summary.append((doc_id, want_decide, dec["disposition"], cls, decision, ok_d and ok_r and ok_f, ok, len(want)))
        results[doc_id] = dict(fields_ok=ok, n_fields=len(want), expected=want_decide, expected_route=want_route,
                               decide=dec["disposition"], route_class=cls, decision=decision, route=route,
                               p_not_pay=round(float(p), 4), hard=hard, findings=why, confirm=conf,
                               drift=rep["drift"], ood=rep["ood"], judge=judge, extraction=ext,
                               **timing.get(doc_id, {}))

    print("\n=== summary")
    for d, e, g, cls, fin, good, ok, n in summary:
        print(f"{d:26} fields {ok:2}/{n}  expected {'/'.join(e):12} got {g:8} {cls:9} final {fin:8} {'✓' if good else '✗'}")
    print(f"{sum(s[5] for s in summary)}/{len(summary)} as expected, "
          f"{sum(s[6] for s in summary)}/{sum(s[7] for s in summary)} fields")
    (DIR / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str),
                                      encoding="utf-8")


if __name__ == "__main__":
    main()
