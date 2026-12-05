"""Stage 4 - Risk classification (pay vs not_pay).

Hybrid decision:
  1. deterministic hard rules from the audit (blacklist, duplicate, IBAN hijack, invalid checksums, ...)
     -> not_pay with P=1 (zero exceptions in the 400 training rows)
  2. TabPFN-2.5 (in-context learning, GPU) over the audit feature vector -> calibrated P(not_pay)
     for everything else.

Features are computed from the pipeline's OWN extractions (not from ground-truth JSON), so the model
is trained on exactly the noise it will see at test time. Extraction is zero-shot (nothing is fitted on
train labels), so this introduces no leakage.
"""
from __future__ import annotations

import json
import os
import warnings

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, log_loss, roc_auc_score
from sklearn.model_selection import GroupKFold, StratifiedKFold

from . import audit, config

warnings.filterwarnings("ignore")
NON_FEATURES = {"id", "split", "findings", "hard", "disposition"}


def feature_columns(df: pd.DataFrame) -> list[str]:
    cols = [c for c in df.columns if c not in NON_FEATURES and not c.startswith("x_")  # x_*: shown to people only
            and pd.api.types.is_numeric_dtype(df[c])]
    return [c for c in cols if df[c].nunique(dropna=True) > 1]


def tabpfn_available() -> bool:
    try:
        import tabpfn  # noqa: F401
    except ImportError:
        return False
    return True


def tabpfn_version():
    """TabPFN v2 (open weights, no licence gate) by default; v2.5 if a Prior Labs token is configured."""
    from tabpfn.constants import ModelVersion
    want = os.environ.get("TABPFN_VERSION", "v2.5" if os.environ.get("TABPFN_TOKEN") else "v2")
    return ModelVersion(want)


def make_model(kind: str):
    if kind == "tabpfn":
        import torch
        from tabpfn import TabPFNClassifier
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        return TabPFNClassifier.create_default_for_version(tabpfn_version(), device=dev, random_state=0)
    if kind == "lgbm":
        from lightgbm import LGBMClassifier
        return LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=5,
                              subsample=0.9, subsample_freq=1, colsample_bytree=0.8, verbose=-1, random_state=0)
    if kind == "logreg":
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(C=0.5, max_iter=2000))
    raise ValueError(kind)


def default_kind() -> str:
    return "tabpfn" if tabpfn_available() else "lgbm"


def fit_predict(kind: str, Xtr, ytr, Xte) -> np.ndarray:
    m = make_model(kind)
    if kind == "logreg":
        Xtr, Xte = Xtr.astype(float), Xte.astype(float)
    m.fit(Xtr, ytr)
    return m.predict_proba(Xte)[:, 1]


def hybrid(p: np.ndarray, hard: pd.Series) -> np.ndarray:
    return np.where(hard.fillna("").astype(str).str.len() > 0, 1.0, p)


def load_table(source: str = "pred") -> pd.DataFrame:
    df = audit.build_feature_table(source=source)
    return df


def _metrics(y, p, thr=0.5) -> dict:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return dict(acc=accuracy_score(y, p >= thr), f1_not_pay=f1_score(y, p >= thr), logloss=log_loss(y, p),
                auc=roc_auc_score(y, p))


def report_agreement(tr: pd.DataFrame, p_model: np.ndarray) -> pd.DataFrame:
    """Rules vs TabPFN (its own out-of-fold score, no override) under decide.combine. Zero disagreements means
    TabPFN adds nothing the rules do not already say. Second reads count (confirm.py); the drift check needs
    the fold's training rows and is left to scripts/replay_decisions.py."""
    from . import confirm, decide, extract
    rows = []
    for (_, r), p in zip(tr.iterrows(), p_model):
        ex = extract.load(r["id"])
        d = decide.combine(r.to_dict(), float(p), r["hard"], confirm=confirm.for_doc(r["id"], ex["extraction"], ex["aux"]))
        rows.append(dict(id=r["id"], label=r["disposition"], decision=d["disposition"], route=d["route"].split("[")[0],
                         rules_say=d["rules_say"], model_says=d["model_says"], agree=d["agree"], p=float(p)))
    a = pd.DataFrame(rows)
    auto = a[a.decision != "review"]
    print(f"[agree] rules vs TabPFN: {int(a.agree.sum())} agree, {int((~a.agree).sum())} disagree or unsure "
          f"| routes: {a.route.value_counts().to_dict()}")
    print(f"[agree] automatic decisions {len(auto)}, wrong {int((auto.decision != auto.label).sum())}, "
          f"sent to review {int((a.decision == 'review').sum())}")
    if (~a.agree).any():
        print(a[~a.agree].to_string(index=False))
    return a


def cross_validate(kinds: tuple[str, ...] | None = None, repeats: int = 3, source: str = "pred") -> pd.DataFrame:
    df = load_table(source)
    tr = df[df.split == "train"].reset_index(drop=True)
    if tr.empty:
        print("[cv] no training rows with features yet")
        return pd.DataFrame()
    y = (tr.disposition == "not_pay").astype(int).values
    cols = feature_columns(tr)
    X = tr[cols]
    kinds = kinds or tuple(k for k in ("tabpfn", "lgbm", "logreg") if k != "tabpfn" or tabpfn_available())
    print(f"[cv] {len(tr)} train rows, {len(cols)} features, source={source}, models={kinds}")
    rows, oof_store = [], {}
    hard_only = (tr.hard.fillna("") != "").astype(float).values
    rows.append(dict(model="rules only", **_metrics(y, np.clip(hard_only, 0.02, 0.98))))
    groups = tr.id.map(lambda i: i)  # fallback
    try:
        ext = {r.id: json.loads(r.extraction) for r in pd.read_csv(config.TRAIN_CSV).itertuples()}
        groups = tr.id.map(lambda i: (ext[i]["issuer"]["uid"] or i))
    except Exception:
        pass
    for kind in kinds:
        oof = np.zeros((repeats, len(y)))
        for rep in range(repeats):
            for trn, val in StratifiedKFold(5, shuffle=True, random_state=rep).split(X, y):
                oof[rep, val] = fit_predict(kind, X.iloc[trn], y[trn], X.iloc[val])
        p = oof.mean(0)
        oof_store[kind] = p
        rows.append(dict(model=kind, **_metrics(y, p)))
        rows.append(dict(model=f"rules + {kind}", **_metrics(y, hybrid(p, tr.hard))))
        # unseen-vendor generalisation
        pg = np.zeros(len(y))
        for trn, val in GroupKFold(5).split(X, y, groups):
            pg[val] = fit_predict(kind, X.iloc[trn], y[trn], X.iloc[val])
        rows.append(dict(model=f"rules + {kind} (GroupKFold vendor)", **_metrics(y, hybrid(pg, tr.hard))))
    res = pd.DataFrame(rows)
    print(res.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    best = default_kind() if default_kind() in oof_store else (list(oof_store)[0] if oof_store else None)
    if best:
        ph = hybrid(oof_store[best], tr.hard)
        out = tr[["id", "disposition", "hard", "findings"]].copy()
        out["p_not_pay"] = ph
        out.to_csv(config.OUT_DIR / f"oof_{best}.csv", index=False)
        report_agreement(tr, oof_store[best])
        wrong = out[(out.p_not_pay >= 0.5) != (out.disposition == "not_pay")]
        print(f"[cv] {best}: {len(wrong)} OOF errors")
        print(wrong[["id", "disposition", "p_not_pay", "findings"]].to_string(index=False, max_colwidth=90))
    res.to_csv(config.OUT_DIR / "cv_results.csv", index=False)
    return res
