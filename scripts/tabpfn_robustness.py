"""How much does the decision model need, and how well does it hold when the reading gets worse?

    python scripts/tabpfn_robustness.py            # writes outputs/tabpfn_robustness.json

Two experiments on the 400 labelled invoices, features from the pipeline's own extractions
(outputs/features_pred.csv), the model alone (no hard-rule override), TabPFN v2 against LightGBM:

1. Context size: the model sees only n labelled invoices (n = 10 ... 320), stratified, and decides the
   held-out fold. For TabPFN this is the number of examples in its prompt; nothing is trained.
2. Missing reads: in the held-out fold a share of feature values is blanked (NaN), as when a new layout
   or a poor scan leaves fields unread. Context stays complete.

For both, besides accuracy and log-loss, the routing view the desk uses: an invoice with P(not pay) under
0.15 is paid, over 0.85 is stopped, in between goes to a person. "auto_wrong" is the share decided
automatically and wrongly, "review" the share sent to a person.

5-fold stratified CV, 3 repeats, fixed seeds.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, log_loss
from sklearn.model_selection import StratifiedKFold

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import classify as C  # noqa: E402
from elsinore.config import P_HIGH, P_LOW  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs" / "tabpfn_robustness.json"
SIZES = [10, 20, 40, 80, 160, 320]
BLANK = [0.0, 0.1, 0.2, 0.3, 0.4]
KINDS = ["tabpfn", "lgbm"]


def score(yv, p):
    auto_wrong = np.mean(((p < P_LOW) & (yv == 1)) | ((p > P_HIGH) & (yv == 0)))
    review = np.mean((p >= P_LOW) & (p <= P_HIGH))
    return (accuracy_score(yv, p > .5), log_loss(yv, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1]), auto_wrong, review)


def summary(v):
    a = np.array(v)
    return {"acc": float(a[:, 0].mean()), "logloss": float(a[:, 1].mean()), "auto_wrong": float(a[:, 2].mean()), "review": float(a[:, 3].mean())}


def main():
    df = C.load_table("pred")
    tr = df[df.split == "train"].reset_index(drop=True)
    cols = C.feature_columns(tr)
    X = tr[cols].to_numpy(dtype=float)
    y = (tr.disposition == "not_pay").astype(int).to_numpy()
    res = {"n_features": len(cols), "n_invoices": int(len(y)), "curve": {}, "blank": {}}
    t0 = time.time()
    for kind in KINDS:
        curve = {n: [] for n in SIZES}
        blank = {b: [] for b in BLANK}
        for rep in range(3):
            rng = np.random.default_rng(rep)
            for trn, val in StratifiedKFold(5, shuffle=True, random_state=rep).split(X, y):
                for n in SIZES:
                    # stratified subsample of the training part, at least 2 of each class
                    pos, neg = trn[y[trn] == 1], trn[y[trn] == 0]
                    k = max(2, round(n * len(pos) / len(trn)))
                    sel = np.concatenate([rng.choice(pos, min(k, len(pos)), replace=False),
                                          rng.choice(neg, min(n - k, len(neg)), replace=False)])
                    p = C.fit_predict(kind, X[sel], y[sel], X[val])
                    curve[n].append(score(y[val], p))
                for b in BLANK:
                    Xv = X[val].copy()
                    Xv[rng.random(Xv.shape) < b] = np.nan
                    p = C.fit_predict(kind, X[trn], y[trn], Xv)
                    blank[b].append(score(y[val], p))
            print(kind, "repeat", rep, f"{time.time() - t0:.0f}s", flush=True)
        res["curve"][kind] = {str(n): summary(v) for n, v in curve.items()}
        res["blank"][kind] = {str(b): summary(v) for b, v in blank.items()}
    res["seconds"] = round(time.time() - t0, 1)
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
