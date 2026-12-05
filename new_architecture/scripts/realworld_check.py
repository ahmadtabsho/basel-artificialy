"""Does a rule change keep the 600 challenge invoices exactly as they were?

    python scripts/realworld_check.py

Re-runs fusion (cached Apertus spans, no LLM calls) and the audit for every train and test invoice in memory
and compares with the stored baseline (cache/extract and outputs/features_pred.csv):
  * scored extraction fields that changed (train: right or wrong against train.csv),
  * model feature values that changed,
  * hard-rule sets that changed, and the precision of every hard rule on the 400 labelled invoices.
Nothing is written."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import audit, config, extract, ingest  # noqa: E402


def flat(d: dict, pre: str = "") -> dict:
    """Nested extraction dict -> {"issuer.address.city": value, ...}."""
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flat(v, f"{pre}{k}."))
        else:
            out[f"{pre}{k}"] = v
    return out


def main():
    gt = pd.read_csv(config.TRAIN_CSV).set_index("id")
    base = pd.read_csv(config.OUT_DIR / "features_pred.csv").set_index("id")
    recs = []
    n_ext = 0
    for i in base.index:
        p = config.EXTRACT_CACHE / f"{i}.json"
        old = json.loads(p.read_text(encoding="utf-8"))
        new = extract.fuse(ingest.load(i), old["spans"])
        a, b = flat(old["extraction"]), flat(new["extraction"])
        d = {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}
        if d:
            n_ext += 1
            if i in gt.index:
                t = flat(json.loads(gt.extraction[i]))
                d = {k: (*v, "now right" if v[1] == t.get(k) else ("was right" if v[0] == t.get(k) else "both wrong"))
                     for k, v in d.items()}
            print("EXTRACTION", i, base.split[i], json.dumps(d, ensure_ascii=False, default=str))
        recs.append((i, new["extraction"], new["aux"]))
    cc = audit.corpus_counter([e for _, e, _ in recs])
    rows = []
    for i, e, aux in recs:
        F, why = audit.audit(e, aux, cc)
        F.update(id=i, hard=",".join(audit.hard_flags(F)), findings=" | ".join(why))
        rows.append(F)
    now = pd.DataFrame(rows).set_index("id")
    cols = [c for c in base.columns if c not in ("split", "findings", "hard", "disposition")]
    n_feat = 0
    for c in cols:
        if not (pd.api.types.is_numeric_dtype(base[c]) and pd.api.types.is_numeric_dtype(now[c])):  # x_vat_id ...
            x, y = base[c].fillna("").astype(str), now[c].reindex(base.index).fillna("").astype(str)
            ch = x != y
        else:
            x, y = base[c].astype(float), now[c].reindex(base.index).astype(float)
            ch = ~(np.isclose(x, y, rtol=1e-9, atol=1e-12) | (x.isna() & y.isna()))
        if ch.any():
            n_feat += int(ch.sum())
            print(f"FEATURE {c}: {int(ch.sum())} changed, e.g. {list(zip(ch[ch].index[:3], x[ch][:3], y[ch][:3]))}")
    hb, hn = base.hard.fillna(""), now.hard.reindex(base.index).fillna("")
    n_hard = 0
    for i in base.index[hb != hn]:
        n_hard += 1
        print("HARD", i, base.split[i], gt.disposition.get(i, "test"), repr(hb[i]), "->", repr(hn[i]))
    tr = now.loc[base.index[base.split == "train"]].join(gt.disposition)
    bad = [(k, int(m.sum()), float((tr[m].disposition == "not_pay").mean()))
           for k in sorted({h for x in tr.hard for h in str(x).split(",") if h})
           for m in [tr.hard.str.contains(k)]]
    print("hard-rule precision on train:", ", ".join(f"{k} {n} {p:.3f}" for k, n, p in bad))
    fp = int(((tr.hard != "") & (tr.disposition == "pay")).sum())
    print(f"SUMMARY extraction changed {n_ext} docs, feature values changed {n_feat}, hard sets changed {n_hard}, "
          f"pay invoices stopped by a hard rule on train: {fp}")
    print("new findings text examples:", now.findings[now.findings.str.contains("VAT ID|tax id|VAT rate", case=False)].head(5).tolist())


if __name__ == "__main__":
    main()
