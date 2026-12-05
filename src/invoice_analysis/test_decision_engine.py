from decision_engine import (
    DecisionEngine,
    normalize_text,
    normalize_iban,
    normalize_uid,
    is_valid_iban
)

engine = DecisionEngine()

print("Vendors:", len(engine.vendors))
print("Blacklist:", len(engine.blacklist))
print("Paid invoices:", len(engine.paid_invoices))
print("\n--- Normalization Tests ---")

print(normalize_text("Arnold   Revision AG"))
print(normalize_iban("ch93 1161 3689 6768 9110 7"))
print(normalize_uid("che-017.290.527"))

print("\n--- IBAN Validation Tests ---")

print(is_valid_iban("CH9311613689676891107"))
print(is_valid_iban("CH9311613689678891107"))
print(is_valid_iban(None))
import json
import pandas as pd
from pathlib import Path

train_path = Path(__file__).parent / "train.csv"

df = pd.read_csv(train_path)

results = df["extraction"].apply(
    lambda value: engine.classify_invoice(json.loads(value))
)

df["prediction"] = results.apply(
    lambda result: result["disposition"]
)

df["reasons"] = results.apply(
    lambda result: result["reasons"]
)

pay_recall = (
    df.loc[df["disposition"] == "pay", "prediction"]
    == "pay"
).mean()

not_pay_recall = (
    df.loc[df["disposition"] == "not_pay", "prediction"]
    == "not_pay"
).mean()

balanced_accuracy = (pay_recall + not_pay_recall) / 2

accuracy = (
    df["disposition"] == df["prediction"]
).mean()

print("\n--- Decision Engine Evaluation ---")

print(f"Pay Recall: {pay_recall:.2%}")
print(f"Not Pay Recall: {not_pay_recall:.2%}")
print(f"Balanced Accuracy: {balanced_accuracy:.2%}")
print(f"Overall Accuracy: {accuracy:.2%}")

print("\nConfusion Matrix:")

print(pd.crosstab(
    df["disposition"],
    df["prediction"]
))
