"""Replay the stage-5 decision on the cached dataset, with second-read confirmation and the drift check,
without the Apertus judge. Nothing in outputs/ is written except outputs/replay_decisions.csv.

    python scripts/replay_decisions.py

train: TabPFN out-of-fold (5-fold, seed 0), drift profile fitted on the same training folds.
       Goal: 0 wrong automatic decisions.
test : TabPFN scores of the 1.00 submission run (outputs/audit_trail.jsonl), drift profile on all 400 train
       rows. Every decision is compared with outputs/submission.csv and the route that run took; each
       difference is listed with its reason. A review is settled by decide.fallback (no judge), so a
       difference marked `review` is one the judge (or a person) would see.
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.model_selection import StratifiedKFold  # noqa: E402

from elsinore import audit, classify, config, confirm as CF, decide, extract, ood as OOD  # noqa: E402


def legacy(F, p, hard):
    """The decision before this change: no confirmation, no drift check, every veto on any field."""
    keep = audit.read_ok
    audit.read_ok = lambda *a, **k: True
    try:
        return decide.combine(F, p, hard)
    finally:
        audit.read_ok = keep


def decide_rows(rows: pd.DataFrame, p: np.ndarray, prof: dict) -> list[dict]:
    out = []
    for (_, r), pi in zip(rows.iterrows(), p):
        ex = extract.load(r["id"])
        conf = CF.for_doc(r["id"], ex["extraction"], ex["aux"])
        rep = OOD.report(prof, r)
        F = r.to_dict()
        new = decide.combine(F, float(pi), r["hard"], confirm=conf, ood=rep)
        old = legacy(F, float(pi), r["hard"])
        out.append(dict(id=r["id"], label=r.get("disposition"), p=round(float(pi), 4), hard=r["hard"] if isinstance(r["hard"], str) else "",
                        new=new["disposition"], new_route=new["route"], new_final=new["disposition"] if new["disposition"] != "review" else decide.fallback(new),
                        old=old["disposition"], old_route=old["route"],
                        misread=",".join(new["misread"]), suggest=json.dumps(new["suggest"]) if new["suggest"] else "",
                        why=" | ".join(new["misread_why"]), drift=",".join(d["feature"] for d in rep["drift"]), ood=rep["ood"],
                        second_read=",".join(f"{h}:{conf.get(h, '-')[:4]}" for h in audit.parse_flags(r["hard"]) if h in conf),
                        reads=",".join(conf.get("reads", []))))
    return out


def main() -> None:
    df = pd.read_csv(config.OUT_DIR / "features_pred.csv")
    tr = df[df.split == "train"].reset_index(drop=True)
    te = df[df.split == "test"].reset_index(drop=True)
    cols = classify.feature_columns(tr)
    y = (tr.disposition == "not_pay").astype(int).values
    kind = classify.default_kind()

    rows = []
    for k, (trn, val) in enumerate(StratifiedKFold(5, shuffle=True, random_state=0).split(tr[cols], y)):
        p = classify.fit_predict(kind, tr[cols].iloc[trn], y[trn], tr[cols].iloc[val])
        rows += decide_rows(tr.iloc[val], p, OOD.profile(tr[cols].iloc[trn]))
        print(f"[replay] train fold {k + 1}/5", flush=True)
    A = pd.DataFrame(rows)
    auto = A[A.new != "review"]
    print(f"\n=== train (out-of-fold, {kind})")
    print(f"automatic decisions {len(auto)}, wrong {int((auto.new != auto.label).sum())}; "
          f"review {int((A.new == 'review').sum())} (before: {int((A.old == 'review').sum())})")
    print("routes now   :", A.new_route.str.split("[").str[0].value_counts().to_dict())
    print("routes before:", A.old_route.str.split("[").str[0].value_counts().to_dict())
    print(f"misread {int((A.misread != '').sum())}, out of distribution {int(A.ood.sum())}")
    ch = A[(A.new != A.old) | (A.new_route != A.old_route)]
    print(f"\n{len(ch)} train decisions changed route:")
    if len(ch):
        print(ch[["id", "label", "p", "old_route", "new_route", "new_final", "why", "drift"]].to_string(index=False, max_colwidth=110))
    wrong = auto[auto.new != auto.label]
    if len(wrong):
        print("\nWRONG automatic train decisions:")
        print(wrong.to_string(index=False))

    trail = {json.loads(l)["id"]: json.loads(l) for l in (config.OUT_DIR / "audit_trail.jsonl").read_text(encoding="utf-8").splitlines()}
    sub = pd.read_csv(config.OUT_DIR / "submission.csv").set_index("id").disposition
    te = te[te.id.isin(trail)].reset_index(drop=True)
    p = np.array([trail[i]["p_not_pay"] for i in te.id])
    B = pd.DataFrame(decide_rows(te, p, OOD.profile(tr[cols])))
    B["submitted"] = B.id.map(sub)
    B["submitted_route"] = B.id.map(lambda i: trail[i]["route"])
    print(f"\n=== test ({len(B)} rows, TabPFN scores from the 1.00 run)")
    print("routes now   :", B.new_route.str.split("[").str[0].value_counts().to_dict())
    print("routes before:", B.old_route.str.split("[").str[0].value_counts().to_dict())
    print(f"misread {int((B.misread != '').sum())}, out of distribution {int(B.ood.sum())}")
    d = B[(B.new_final != B.submitted) | (B.new_route != B.old_route)]
    print(f"\n{len(d)} test documents differ from the submission run (route or disposition):")
    if len(d):
        print(d[["id", "submitted", "submitted_route", "new_route", "new_final", "why", "drift"]].to_string(index=False, max_colwidth=110))
    print(f"\ndisposition differences after fallback: {int((B.new_final != B.submitted).sum())}")
    pd.concat([A.assign(split="train"), B.assign(split="test")]).to_csv(config.OUT_DIR / "replay_decisions.csv", index=False)


if __name__ == "__main__":
    main()
