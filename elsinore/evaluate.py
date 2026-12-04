"""Field-level extraction evaluation against train.csv ground truth."""
from __future__ import annotations

import json
from collections import defaultdict

import pandas as pd

from . import config

FIELDS = ["number", "issued_on", "due_on", "currency", "issuer.name", "issuer.uid",
          "issuer.address.street", "issuer.address.house_number", "issuer.address.zip",
          "issuer.address.city", "issuer.address.country", "subtotal", "total",
          "payment.iban", "payment.reference"]


def get(d: dict, path: str):
    for k in path.split("."):
        d = (d or {}).get(k)
    return d


def same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 0.005
    return a == b


def eval_extraction(show_errors: int = 4) -> pd.DataFrame:
    gt = pd.read_csv(config.TRAIN_CSV)
    hits, n, errs = defaultdict(int), 0, defaultdict(list)
    for r in gt.itertuples():
        p = config.EXTRACT_CACHE / f"{r.id}.json"
        if not p.exists():
            continue
        pred = json.loads(p.read_text(encoding="utf-8"))
        g, e = json.loads(r.extraction), pred["extraction"]
        n += 1
        for f in FIELDS:
            ok = same(get(e, f), get(g, f))
            hits[f] += ok
            if not ok:
                errs[f].append((r.id, get(g, f), get(e, f), pred["aux"]["sources"].get(f.replace("address.", ""))))
    if not n:
        print("[eval] nothing extracted yet")
        return pd.DataFrame()
    df = pd.DataFrame({"field": FIELDS, "accuracy": [hits[f] / n for f in FIELDS]})
    print(f"[eval] {n} train documents")
    print(df.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    print(f"[eval] mean field accuracy: {df.accuracy.mean():.4f}   docs fully correct: "
          f"{sum(all(same(get(json.loads((config.EXTRACT_CACHE / f'{r.id}.json').read_text(encoding='utf-8'))['extraction'], f), get(json.loads(r.extraction), f)) for f in FIELDS) for r in gt.itertuples() if (config.EXTRACT_CACHE / f'{r.id}.json').exists())}/{n}")
    for f in FIELDS:
        for x in errs[f][:show_errors]:
            print(f"  {f:30s} {x[0]}  gt={x[1]!r}  pred={x[2]!r}  src={x[3]}")
    return df
