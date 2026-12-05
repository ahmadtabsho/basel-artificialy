"""Reproduce aggregate benchmark calculations using private local inputs.

This evaluates the frozen baseline and an extended engine using saved VAT residuals.
It does not perform OCR, run a model, contact an API, or evaluate the team pipeline.
"""

import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import pandas as pd

from baseline_decision_engine import DecisionEngine, normalize_uid
from decision_engine import DecisionEngine as ExtendedDecisionEngine, VatEvidence


LABELS = ("pay", "not_pay")
RULE_ORDER = (
    "missing_number", "missing_total", "missing_uid", "missing_iban",
    "unknown_vendor", "blacklisted_vendor", "already_paid", "iban_mismatch",
    "invalid_iban", "amount_anomaly",
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def existing_file(value):
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"Existing input file required: {path}")
    return path


def metric_summary(labels, predictions):
    # Rows are actual/true labels; columns are predictions (no pandas transpose).
    confusion = {
        actual: {
            predicted: int(((labels == actual) & (predictions == predicted)).sum())
            for predicted in LABELS
        }
        for actual in LABELS
    }
    recalls = {
        actual: confusion[actual][actual] / int((labels == actual).sum())
        for actual in LABELS
    }
    return {
        "n": len(labels),
        "correct": int((labels == predictions).sum()),
        "accuracy": float((labels == predictions).mean()),
        "balanced_accuracy": sum(recalls.values()) / len(LABELS),
        "recall": recalls,
        "confusion_matrix_true_rows_predicted_columns": confusion,
        "false_approvals": confusion["not_pay"]["pay"],
        "false_rejections": confusion["pay"]["not_pay"],
    }


def numeric_or_none(value):
    value = pd.to_numeric(value, errors="coerce")
    return float(value) if pd.notna(value) and math.isfinite(float(value)) else None


def analyze(train_path, db_path):
    train = pd.read_csv(train_path)
    required = {"id", "extraction", "disposition"}
    if not required.issubset(train.columns):
        raise ValueError(f"Training CSV must contain columns {sorted(required)}")
    if train.id.isna().any() or train.id.duplicated().any():
        raise ValueError("Training invoice IDs must be present and unique")
    labels = train.disposition
    if set(labels) != set(LABELS):
        raise ValueError("Evaluation requires both pay and not_pay, and no other labels")
    extractions = train.extraction.map(json.loads)
    if not extractions.map(lambda value: isinstance(value, dict)).all():
        raise ValueError("Each extraction must decode to a dictionary")

    # Preserve the engine source while forcing its connection to read-only mode.
    # This audit is single-threaded; the patch is scoped to construction only.
    original_connect = sqlite3.connect
    with patch("sqlite3.connect", side_effect=lambda *args, **kwargs: original_connect(
        db_path.as_uri() + "?mode=ro", uri=True
    )):
        engine = DecisionEngine(db_path=db_path)

    results = extractions.map(engine.classify_invoice)
    predictions = results.map(lambda result: result["disposition"])
    reasons = results.map(lambda result: result["reasons"])
    unknown_reasons = set(reason for row in reasons for reason in row) - set(RULE_ORDER)
    if unknown_reasons:
        raise ValueError(f"Update the audit rule order for new reasons: {unknown_reasons}")
    flattened = pd.json_normalize(extractions)

    def count_by_label(mask):
        return {label: int((mask & (labels == label)).sum()) for label in LABELS}

    contributions = []
    covered = pd.Series(False, index=train.index)
    for rule in RULE_ORDER:
        fires = reasons.map(lambda row: rule in row)
        only_rule = reasons.map(lambda row: row == [rule])
        contributions.append({
            "rule": rule,
            "fires": count_by_label(fires),
            "unique_catches": count_by_label(only_rule),
            "sequential_new": count_by_label(fires & ~covered),
        })
        covered |= fires

    stages = []
    for name, count in (
        ("required_fields_and_vendor", 5),
        ("plus_blacklist_and_already_paid", 7),
        ("plus_iban_mismatch", 8),
        ("plus_invalid_iban_and_amount_anomaly", 10),
    ):
        enabled = set(RULE_ORDER[:count])
        decisions = reasons.map(lambda row: "not_pay" if enabled.intersection(row) else "pay")
        stages.append({"stage": name, **metric_summary(labels, decisions)})

    errors = []
    for index in train.index[predictions != labels]:
        extraction = extractions.at[index]
        subtotal = numeric_or_none(extraction.get("subtotal"))
        total = numeric_or_none(extraction.get("total"))
        errors.append({
            "id": train.at[index, "id"],
            "label": labels.at[index],
            "prediction": predictions.at[index],
            "reasons": reasons.at[index],
            "currency": extraction.get("currency"),
            "subtotal": subtotal,
            "total": total,
            "implied_markup_percent": (
                100 * (total - subtotal) / subtotal
                if subtotal is not None and subtotal > 0 and total is not None else None
            ),
        })

    missing_fields = {field: int(count) for field, count in flattened.isna().sum().items()}
    currencies = flattened.get("currency", pd.Series(dtype="object"))
    return {
        "scope": "Ground-truth training extraction classification; no OCR or end-to-end evaluation",
        "environment": {"python": sys.version.split()[0], "pandas": pd.__version__},
        "hashes_sha256": {
            "baseline_decision_engine.py": sha256(Path(__file__).with_name("baseline_decision_engine.py")),
            "decision_engine.py": sha256(Path(__file__).with_name("decision_engine.py")),
            "train": sha256(train_path), "database": sha256(db_path),
        },
        "dataset": {
            "rows": len(train), "unique_ids": int(train.id.nunique()),
            "class_counts": {label: int((labels == label).sum()) for label in LABELS},
            "currencies": {str(key): int(value) for key, value in currencies.fillna("<missing>").value_counts().items()},
            "missing_fields": missing_fields,
            "missing_by_label": {field: count_by_label(flattened[field].isna()) for field in flattened.columns},
            "vat_fields_in_extraction_schema": [field for field in flattened.columns if "vat" in field.lower()],
        },
        "database": {
            "vendors": len(engine.vendors), "blacklist": len(engine.blacklist),
            "paid_invoices": len(engine.paid_invoices),
            "unique_vendor_uids": int(engine.vendors.uid.nunique()),
            "unique_vendor_keys": int(engine.vendors.vendor_key.nunique()),
            "duplicate_normalized_vendor_uids": int(engine.vendors.uid.map(normalize_uid).duplicated().sum()),
            "vendors_missing": {field: int(count) for field, count in engine.vendors.isna().sum().items()},
        },
        "metrics": metric_summary(labels, predictions),
        "contribution_definitions": {
            "fires": "All invoices with the reason; overlapping counts cannot be added",
            "unique_catches": "Invoices with this sole reason; removing only this rule changes these decisions",
            "sequential_new": "First reason in the documented order; counts depend on that order",
        },
        "rule_contributions": contributions, "stages": stages,
        "reason_count_distribution": {str(key): int(value) for key, value in reasons.map(len).value_counts().sort_index().items()},
        "remaining_errors": errors,
    }


def align_vat_residuals(features, invoice_ids):
    """IDs are join keys only; return the sole numerical feature allowed to predict."""
    selected = features.loc[features["split"] == "train", ["id", "vat_sum_err"]]
    if selected.id.isna().any() or selected.id.duplicated().any():
        raise ValueError("VAT feature IDs must be present and unique")
    if set(selected.id) != set(invoice_ids):
        raise ValueError("VAT feature training IDs do not match the evaluation dataset")
    return selected.set_index("id").loc[list(invoice_ids), "vat_sum_err"].reset_index(drop=True)


def predict_extended(engine, extractions, residuals):
    """Prediction boundary: no labels, document IDs, hard flags or final predictions."""
    if len(extractions) != len(residuals):
        raise ValueError("Extraction and VAT input lengths differ")
    return pd.Series([
        engine.classify_invoice(extraction, vat_evidence=VatEvidence(
            saved_residual=None if pd.isna(residual) else residual))
        for extraction, residual in zip(extractions, residuals)
    ])


def evaluate_extended(reference, train_path, db_path, baseline_report):
    repository = Path(__file__).resolve().parents[2]
    def git(*arguments):
        return subprocess.check_output(["git", "-C", str(repository), *arguments], stderr=subprocess.PIPE)
    commit = git("rev-parse", "--verify", "--end-of-options", reference + "^{commit}").decode().strip()
    payload = git("show", f"{commit}:outputs/features_pred.csv")
    # Explicit allowlist: classification flags, findings, labels and predictions are not loaded.
    features = pd.read_csv(io.BytesIO(payload), usecols=["id", "split", "vat_sum_err"])
    train = pd.read_csv(train_path)
    residuals = align_vat_residuals(features, train.id)
    original_connect = sqlite3.connect
    with patch("sqlite3.connect", side_effect=lambda *args, **kwargs: original_connect(
        db_path.as_uri() + "?mode=ro", uri=True
    )):
        engine = ExtendedDecisionEngine(db_path)
    results = predict_extended(engine, train.extraction.map(json.loads), residuals)
    # Labels are introduced only AFTER every prediction has been computed.
    labels = train.disposition
    predictions = results.map(lambda result: result["disposition"])
    reasons = results.map(lambda result: result["reasons"])
    statuses = results.map(lambda result: result["vat_reconciliation"]["status"])
    reviews = results.map(lambda result: result["requires_review"])
    contributions, covered = [], pd.Series(False, index=train.index)
    for rule in (*RULE_ORDER, "vat_reconciliation"):
        fires = reasons.map(lambda row: rule in row)
        sole = reasons.map(lambda row: row == [rule])
        contributions.append({
            "rule": rule,
            "fires": {label: int((fires & (labels == label)).sum()) for label in LABELS},
            "unique_catches": {label: int((sole & (labels == label)).sum()) for label in LABELS},
            "sequential_new": {label: int((fires & ~covered & (labels == label)).sum()) for label in LABELS},
        })
        covered |= fires
    baseline_errors = {row["id"] for row in baseline_report["remaining_errors"]}
    resolved = [{"id": train.at[i, "id"], "label": labels.at[i],
                 "prediction": predictions.at[i], "saved_residual": numeric_or_none(residuals.at[i])}
                for i in train.index if train.at[i, "id"] in baseline_errors and predictions.at[i] == labels.at[i]]
    metrics = metric_summary(labels, predictions)
    return {
        "scope": "Ground-truth training fields plus saved team VAT residuals; binary classification, not fresh OCR or payment authorization",
        "source_commit": commit, "feature_sha256": hashlib.sha256(payload).hexdigest(),
        "decision_input_columns": ["vat_sum_err"], "join_only_columns": ["id", "split"],
        "tolerance": "Residual rounded to cents HALF_UP; reject if > 0.01",
        "metrics": metrics, "rule_contributions": contributions,
        "stages": baseline_report["stages"] + [{"stage": "plus_saved_vat_reconciliation", **metrics}],
        "vat_status_counts": {str(k): int(v) for k, v in statuses.value_counts().items()},
        "vat_status_by_label": {status: {label: int(((statuses == status) & (labels == label)).sum())
                                        for label in LABELS} for status in sorted(set(statuses))},
        "requires_review": int(reviews.sum()),
        "pay_classifications_requiring_review": int((reviews & (predictions == "pay")).sum()),
        "auto_pay_eligible": int(results.map(lambda result: result["auto_pay_eligible"]).sum()),
        "resolved_baseline_errors": resolved,
        "remaining_errors": [{"id": train.at[i, "id"], "label": labels.at[i], "prediction": predictions.at[i]}
                             for i in train.index[predictions != labels]],
    }


def audit_team_artifacts(reference, train_path, independent_report):
    """Cross-check recorded artifacts at one commit; never execute team code."""
    source_dir = Path(__file__).resolve().parent
    repository = next((parent for parent in source_dir.parents if (parent / ".git").exists()), None)
    if repository is None:
        raise ValueError("--team-ref requires this script to be inside the team Git checkout")

    def git(*arguments):
        return subprocess.check_output(["git", "-C", str(repository), *arguments], stderr=subprocess.PIPE)

    commit = git("rev-parse", "--verify", "--end-of-options", reference + "^{commit}").decode().strip()
    artifacts = {}
    frames = {}
    for path in ("outputs/features_pred.csv", "outputs/oof_tabpfn.csv", "outputs/cv_results.csv"):
        payload = git("show", f"{commit}:{path}")
        frames[path] = pd.read_csv(io.BytesIO(payload))
        artifacts[path] = {
            "git_blob": git("rev-parse", f"{commit}:{path}").decode().strip(),
            "sha256": hashlib.sha256(payload).hexdigest(), "rows": len(frames[path]),
        }

    train = pd.read_csv(train_path).set_index("id")
    features = frames["outputs/features_pred.csv"]
    if "split" not in features:
        raise ValueError("Team features must identify the training split")
    features = features[features.split == "train"].set_index("id")
    oof = frames["outputs/oof_tabpfn.csv"].set_index("id")
    for name, table in (("features_pred training rows", features), ("oof_tabpfn", oof)):
        if not table.index.is_unique or set(table.index) != set(train.index):
            raise ValueError(f"{name}: invoice IDs do not match the private training dataset")
        if not table.loc[train.index, "disposition"].equals(train.disposition):
            raise ValueError(f"{name}: labels do not match the private training dataset")
    features = features.loc[train.index]
    oof = oof.loc[train.index]
    labels = train.disposition
    hard_reasons = features.hard.fillna("").map(lambda value: [part.strip() for part in str(value).split(",") if part.strip()])
    hard_predictions = hard_reasons.map(lambda values: "not_pay" if values else "pay")
    probabilities = pd.to_numeric(oof.p_not_pay, errors="raise")
    if probabilities.isna().any() or not probabilities.between(0, 1).all():
        raise ValueError("OOF probabilities must be finite values between zero and one")
    oof_predictions = probabilities.map(lambda value: "not_pay" if value >= 0.5 else "pay")
    flags = sorted(set(reason for row in hard_reasons for reason in row))
    contributions = []
    for flag in flags:
        fires = hard_reasons.map(lambda values: flag in values)
        unique = hard_reasons.map(lambda values: values == [flag])
        contributions.append({
            "rule": flag,
            "fires": {label: int((fires & (labels == label)).sum()) for label in LABELS},
            "unique_catches": {label: int((unique & (labels == label)).sum()) for label in LABELS},
        })
    mapped_errors = []
    for error in independent_report["remaining_errors"]:
        invoice_id = error["id"]
        mapped_errors.append({
            "id": invoice_id,
            "recorded_hard_flags": hard_reasons.at[invoice_id],
            "recorded_vat_sum_err": numeric_or_none(features.at[invoice_id, "vat_sum_err"]),
            "recorded_findings": None if pd.isna(features.at[invoice_id, "findings"]) else features.at[invoice_id, "findings"],
            "recorded_oof_p_not_pay": float(probabilities.at[invoice_id]),
        })
    cv = frames["outputs/cv_results.csv"]
    return {
        "scope": "Recomputed from committed feature and OOF artifacts; not a fresh end-to-end run or Kaggle verification",
        "commit": commit, "artifacts": artifacts,
        "training_ids_and_labels_match_private_inputs": True,
        "hard_flag_metrics": metric_summary(labels, hard_predictions),
        "oof_metrics_at_threshold_0_5": metric_summary(labels, oof_predictions),
        "hard_flag_contributions": contributions,
        "remaining_independent_errors": mapped_errors,
        "recorded_cv_results": json.loads(cv.to_json(orient="records")),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", required=True, type=existing_file, help="Private train.csv")
    parser.add_argument("--db", required=True, type=existing_file, help="Private elsinore.sqlite")
    parser.add_argument("--output", type=Path, help="Optional aggregate JSON path outside this repository; default stdout")
    parser.add_argument("--team-ref", help="Optional Git commit/ref for in-memory checks of committed feature, OOF, and CV artifacts")
    args = parser.parse_args()
    if args.output:
        output = args.output.expanduser().resolve()
        source_dir = Path(__file__).resolve().parent
        repository = next((parent for parent in source_dir.parents if (parent / ".git").exists()), source_dir)
        if output.is_relative_to(repository):
            parser.error("Save generated audit output outside the repository")
        if output in {args.train, args.db, Path(__file__).resolve()}:
            parser.error("Output must not overwrite an input or this script")
        if not output.parent.is_dir():
            parser.error("Output parent directory must already exist")
    try:
        report = analyze(args.train, args.db)
        if args.team_ref:
            report["extended_benchmark"] = evaluate_extended(args.team_ref, args.train, args.db, report)
            report["team_artifact_audit"] = audit_team_artifacts(args.team_ref, args.train, report)
    except subprocess.CalledProcessError as error:
        parser.error(f"Could not read requested team artifacts: {error.stderr.decode(errors='replace').strip()}")
    except (ValueError, KeyError, sqlite3.Error, pd.errors.DatabaseError) as error:
        parser.error(str(error))
    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        output.write_text(payload, encoding="utf-8")
        print(f"Wrote aggregate audit to {output}")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
