"""Does this invoice look like the ones TabPFN learnt from?

TabPFN returns a confident probability for any row, also for one unlike every training example (a new
layout that leaves fields unread, a value far outside anything seen). Such a score is not evidence, so
the decision treats it as "unsure" and a person looks (elsinore/decide.py).

A feature drifts when
    blank    it is empty, and the training rows practically never are   (an unread value)
    unseen   it has a handful of values in training and this one is new (e.g. three missing fields)
    range    it lies outside the training range by more than OOD_MARGIN of that range

The row is out of distribution with OOD_MIN_DRIFT or more drifting features. Calibrated on the 400
labelled invoices (5-fold): fires on 0.3 % of held-out rows and 0.5 % of the test set, on every row with
20 % of its values blanked.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import config

DISCRETE_MAX = 4          # at most this many distinct values: compare as a set, not as a range


def profile(X: pd.DataFrame) -> dict:
    """Per-feature summary of the training context (the same rows TabPFN sees)."""
    P = {}
    for c in X.columns:
        a = pd.to_numeric(X[c], errors="coerce").to_numpy(float)
        ok = a[~np.isnan(a)]
        if not len(ok):
            continue
        vals = np.unique(ok)
        lo, hi = float(ok.min()), float(ok.max())
        span = hi - lo if hi > lo else abs(hi) + 1.0
        P[c] = dict(nan=float(np.isnan(a).mean()), lo=lo, hi=hi,
                    lo_ok=lo - config.OOD_MARGIN * span, hi_ok=hi + config.OOD_MARGIN * span,
                    values=[float(v) for v in vals] if len(vals) <= DISCRETE_MAX else None)
    return P


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


def report(P: dict, row) -> dict:
    """{ood, n, drift: [{feature, value, why, train}]} for one feature row (dict or Series)."""
    drift = []
    for c, s in P.items():
        v = _f(row.get(c))
        if math.isnan(v):
            if s["nan"] <= config.OOD_MAX_NAN:
                drift.append(dict(feature=c, value=None, why="blank", train=f"empty in {s['nan']:.1%} of training rows"))
        elif s["values"] is not None:
            if not any(abs(v - x) < 1e-9 for x in s["values"]):
                drift.append(dict(feature=c, value=round(v, 4), why="unseen",
                                  train="values " + ", ".join(f"{x:g}" for x in s["values"])))
        elif v < s["lo_ok"] or v > s["hi_ok"]:
            drift.append(dict(feature=c, value=round(v, 4), why="range", train=f"{s['lo']:g} to {s['hi']:g}"))
    return dict(ood=len(drift) >= config.OOD_MIN_DRIFT, n=len(drift), drift=drift,
                min_drift=config.OOD_MIN_DRIFT)


def names(rep: dict | None) -> list[str]:
    """Drifting feature names when the row is out of distribution, else []."""
    return [d["feature"] for d in rep["drift"]] if rep and rep.get("ood") else []
