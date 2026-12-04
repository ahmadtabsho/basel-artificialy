"""Score a run on train like Kaggle does, plus per-field and per-rule breakdowns, and log it."""

from __future__ import annotations

import csv
import json
from datetime import datetime

import pandas as pd

from utils.metric import Scorer, SubmissionReader

from .config import ROOT, settings

EXPERIMENT_LOG = ROOT / "experiments" / "log.csv"
DEV_IDS = ROOT / "experiments" / "dev_ids.txt"


def dev_ids() -> list[str]:
    """The fixed sample every OCR/prompt variant is compared on (committed, so it never moves)."""
    return DEV_IDS.read_text().split()


def score(df: pd.DataFrame, only_submitted: bool = True) -> dict:
    gt_table = pd.read_csv(settings().data_dir / "train.csv", dtype=str, keep_default_na=False)
    truths = SubmissionReader.read_ground_truths(gt_table)
    preds = SubmissionReader.read_predictions(
        df[["id", "extraction", "disposition"]].astype(str))
    run = Scorer.run(truths, preds, only_submitted=only_submitted)

    by_id = {t.id: t for t in truths}
    fields: dict[str, list[float]] = {}
    for p in preds:
        for f, v in Scorer.score_extraction(by_id[p.id].extraction, p.extraction).field_scores.items():
            fields.setdefault(f.value, []).append(v)
    return {
        "n": run.invoice_count,
        "extraction": round(run.extraction_score, 4),
        "classification": round(run.classification_score, 4),
        "product": round(run.extraction_score * run.classification_score, 4),
        "fields": {f: round(sum(v) / len(v), 3) for f, v in fields.items()},
    }


def log_experiment(name: str, result: dict, notes: str = "") -> None:
    """Append one line per experiment: the evidence trail for the technical report."""
    EXPERIMENT_LOG.parent.mkdir(exist_ok=True)
    new = not EXPERIMENT_LOG.exists()
    s = settings()
    with EXPERIMENT_LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "name", "llm", "ocr_backend", "n", "extraction",
                        "classification", "product", "fields", "notes"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), name, s.llm_name, s.ocr_backend,
                    result["n"], result["extraction"], result["classification"],
                    result["product"], json.dumps(result["fields"]), notes])


def _flat(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def field_errors(df: pd.DataFrame) -> pd.DataFrame:
    """One row per wrongly read value (as raw strings; the scorer is a bit more lenient)."""
    gt = pd.read_csv(settings().data_dir / "train.csv").set_index("id")
    rows = []
    for _, r in df[df.id.isin(gt.index)].iterrows():
        pred = _flat(json.loads(r.extraction))
        true = _flat(json.loads(gt.loc[r.id, "extraction"]))
        for k, v in true.items():
            if str(pred.get(k)) != str(v):
                rows.append({"id": r.id, "field": k, "predicted": pred.get(k), "truth": v})
    return pd.DataFrame(rows, columns=["id", "field", "predicted", "truth"])


def decision_errors(df: pd.DataFrame) -> pd.DataFrame:
    """Invoices where pay/not_pay is wrong, with the reasons our rules gave."""
    gt = pd.read_csv(settings().data_dir / "train.csv").set_index("id")
    m = df[df.id.isin(gt.index)].copy()
    m["truth"] = m.id.map(gt.disposition)
    return m[m.disposition != m.truth][["id", "disposition", "truth", "reasons"]]
