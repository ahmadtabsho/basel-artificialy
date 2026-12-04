"""Report a pipeline run on train: the score, what was read wrong, and why decisions failed.

    uv run python -m invoice_triage.report runs/train400.csv

Reads the run's CSV and its audit log (`<name>.audit.jsonl`), scores them as the leaderboard does,
then lists per-field errors and every wrong decision with the rules, repairs and misread fields
behind it. The summary is appended to the experiment log.
"""

import argparse
import collections
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from utils.constants import Disposition
from utils.metric import Scorer, SubmissionReader

from .config import EXPERIMENT_LOG_PATH, TRAIN_LABELS_PATH, git_commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("predictions", type=Path, help="CSV written by the pipeline on train")
    parser.add_argument("--no-log", action="store_true", help="do not append to the experiment log")
    arguments = parser.parse_args()

    truths = {
        truth.id: truth
        for truth in SubmissionReader.read_ground_truths(
            pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        )
    }
    predictions = SubmissionReader.read_predictions(
        pd.read_csv(arguments.predictions, dtype=str, keep_default_na=False)
    )
    audit_path = arguments.predictions.with_suffix(".audit.jsonl")
    records = {
        record["id"]: record
        for record in map(json.loads, audit_path.open(encoding="utf-8"))
        if record["id"] in truths
    }

    run = Scorer.run(list(truths.values()), predictions, only_submitted=True)

    field_errors: collections.Counter[str] = collections.Counter()
    misread: dict[str, list[str]] = {}
    for prediction in predictions:
        scores = Scorer.score_extraction(truths[prediction.id].extraction, prediction.extraction)
        misread[prediction.id] = [field.value for field, s in scores.field_scores.items() if s < 1]
        field_errors.update(misread[prediction.id])

    refused_pay, missed_not_pay = [], []
    for prediction in predictions:
        truth = truths[prediction.id].disposition
        if truth is Disposition.PAY and prediction.disposition is Disposition.NOT_PAY:
            refused_pay.append(prediction.id)
        elif truth is Disposition.NOT_PAY and prediction.disposition is not Disposition.NOT_PAY:
            missed_not_pay.append(prediction.id)

    print(
        f"{run.invoice_count} invoices: extraction {run.extraction_score:.4f} x "
        f"balanced accuracy {run.classification_score:.4f} = {run.leaderboard_score:.4f}"
    )
    print(f"refused pay {len(refused_pay)}, missed not_pay {len(missed_not_pay)}")
    print("misread fields:", ", ".join(f"{f} {n}" for f, n in field_errors.most_common()))

    def describe(invoice_id: str) -> str:
        record = records.get(invoice_id, {})
        decision = record.get("decision") or {}
        probability = decision.get("not_pay_probability")
        return (
            f"  {invoice_id} rules={decision.get('hard_rule_hits')} "
            f"p={'-' if probability is None else f'{probability:.2f}'} "
            f"misread={misread[invoice_id]} repairs={record.get('repairs')}"
        )

    print("\nrefused pay:")
    print("\n".join(map(describe, refused_pay)) or "  none")
    print("\nmissed not_pay:")
    print("\n".join(map(describe, missed_not_pay)) or "  none")

    if not arguments.no_log:
        EXPERIMENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with EXPERIMENT_LOG_PATH.open("a", encoding="utf-8") as log:
            entry = {
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
                "commit": git_commit(),
                "experiment": f"pipeline_run_{arguments.predictions.stem}",
                "invoices": run.invoice_count,
                "extraction": round(run.extraction_score, 4),
                "balanced_accuracy": round(run.classification_score, 4),
                "score": round(run.leaderboard_score, 4),
                "refused_pay": len(refused_pay),
                "missed_not_pay": len(missed_not_pay),
                "misread_fields": dict(field_errors.most_common()),
            }
            log.write(json.dumps(entry) + "\n")


if __name__ == "__main__":
    main()
