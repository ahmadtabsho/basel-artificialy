"""Measure the decision layer on train with k-fold cross-validation.

By default the flags come from the ground-truth extractions of `train.csv`: the score measures
the decision alone, free of reading errors. With `--audit`, they come from the audit log of a
pipeline run on train: the score is then the one to expect on test, reading errors included.

    uv run python -m invoice_triage.evaluate --folds 5
    uv run python -m invoice_triage.evaluate --audit runs/train400.audit.jsonl
"""

import argparse
import itertools
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedKFold

from utils.constants import Disposition
from utils.metric import SubmissionReader

from .config import EXPERIMENT_LOG_PATH, RANDOM_SEED, TRAIN_LABELS_PATH
from .db import CompanyDatabase
from .decide import HARD_RULES, DecisionModel
from .features import InvoiceFlags, batch_keys, compute_flags


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument(
        "--classifiers",
        nargs="+",
        default=["none", "logreg", "tree", "tabpfn"],
        help="classifiers to compare after the hard rules; `none` is rules only",
    )
    parser.add_argument("--no-log", action="store_true", help="do not append to the experiment log")
    parser.add_argument("--audit", type=Path, help="flags from this audit log of a train run")
    parser.add_argument(
        "--soft",
        nargs="*",
        default=["vat_sum_mismatch"],
        help="hard rules also tried as classifier features only (one rule set per name)",
    )
    arguments = parser.parse_args()

    truths = SubmissionReader.read_ground_truths(
        pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
    )
    if arguments.audit:
        recorded = {
            record["id"]: InvoiceFlags.model_validate(record["flags"])
            for record in map(json.loads, arguments.audit.open(encoding="utf-8"))
        }
        truths = [truth for truth in truths if truth.id in recorded]
        flags = [recorded[truth.id] for truth in truths]
    else:
        database = CompanyDatabase()
        counts = batch_keys([truth.extraction for truth in truths])
        flags = [compute_flags(truth.extraction, database, counts) for truth in truths]
    labels = np.array([truth.disposition is Disposition.NOT_PAY for truth in truths], dtype=int)

    print("Hard rule hits per class (a rule must never hit `pay`):")
    for rule in HARD_RULES:
        hits = np.array([rule in f.failed() for f in flags])
        print(
            f"  {rule:28s} not_pay={int((hits & (labels == 1)).sum()):4d}  pay={int((hits & (labels == 0)).sum()):3d}"
        )

    folds = StratifiedKFold(arguments.folds, shuffle=True, random_state=RANDOM_SEED)
    rule_sets = {"all_rules": HARD_RULES} | {
        f"soft_{name}": tuple(rule for rule in HARD_RULES if rule != name)
        for name in arguments.soft
    }
    results = {}
    for (rule_set, rules), kind in itertools.product(rule_sets.items(), arguments.classifiers):
        predictions = np.zeros_like(labels)
        for train_index, test_index in folds.split(np.zeros(len(labels)), labels):
            model = DecisionModel(None if kind == "none" else kind, hard_rules=rules).fit(
                [flags[i] for i in train_index],
                [truths[i].disposition for i in train_index],
            )
            decisions = model.decide([flags[i] for i in test_index])
            predictions[test_index] = [d.disposition is Disposition.NOT_PAY for d in decisions]
        score = balanced_accuracy_score(labels, predictions)
        missed = [truths[i].id for i in np.where((labels == 1) & (predictions == 0))[0]]
        false_refusals = [truths[i].id for i in np.where((labels == 0) & (predictions == 1))[0]]
        results[f"{rule_set}/{kind}"] = {
            "balanced_accuracy": round(score, 4),
            "missed_not_pay": len(missed),
            "refused_pay": len(false_refusals),
        }
        print(
            f"{rule_set:26s} {kind:8s} balanced accuracy {score:.4f}  missed not_pay {len(missed):3d}  refused pay {len(false_refusals):3d}"
        )

    if not arguments.no_log:
        EXPERIMENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with EXPERIMENT_LOG_PATH.open("a", encoding="utf-8") as log:
            log.write(
                json.dumps(
                    {
                        "time": datetime.now(UTC).isoformat(timespec="seconds"),
                        "commit": _git_commit(),
                        "experiment": (
                            f"decision_cv_on_{arguments.audit.name}"
                            if arguments.audit
                            else "decision_oracle_cv"
                        ),
                        "folds": arguments.folds,
                        "results": results,
                    }
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
