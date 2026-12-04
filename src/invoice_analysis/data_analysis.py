import sqlite3
import pandas as pd

conn = sqlite3.connect("elsinore.sqlite")

vendors = pd.read_sql_query(
    "SELECT * FROM vendors", conn
)

print(vendors.head())

conn.close()
print("\nTotal vendors:", len(vendors))

print("\nMissing values:")
print(vendors.isna().sum())

print("\nMissing values (%):")
print(vendors.isna().mean() * 100)
print("\nUnique vendor keys:", vendors["vendor_key"].nunique())

print("Unique UIDs:", vendors["uid"].nunique())

print("Duplicate UIDs:", vendors["uid"].duplicated().sum())
import json

df = pd.read_csv("train.csv")

print("\nTraining dataset shape:", df.shape)

print("\nDisposition distribution:")
print(df["disposition"].value_counts())

extraction = df["extraction"].apply(json.loads)

extraction_df = pd.json_normalize(extraction)

invoices = pd.concat(
    [df[["id", "disposition"]], extraction_df],
    axis=1
)

print("\nInvoice columns:")
print(invoices.columns.tolist())

print("\nMissing invoice values:")
print(invoices.isna().sum())
fields = [
    "number",
    "total",
    "issuer.uid",
    "payment.iban",
    "payment.reference"
]

for field in fields:

    print("\nField:", field)

    print(pd.crosstab(
        invoices[field].isna(),
        invoices["disposition"]
    ))
merged = invoices.merge(
    vendors,
    left_on="issuer.uid",
    right_on="uid",
    how="left",
    indicator=True,
    validate="many_to_one"
)

print("\nVendor matching:")
print(merged["_merge"].value_counts())

print("\nVendor matching vs disposition:")

print(pd.crosstab(
    merged["_merge"],
    merged["disposition"]
))
merged["rule_missing_number"] = merged["number"].isna()

merged["rule_missing_total"] = merged["total"].isna()

merged["rule_missing_uid"] = merged["issuer.uid"].isna()

merged["rule_missing_iban"] = merged["payment.iban"].isna()

merged["rule_unknown_vendor"] = merged["_merge"] == "left_only"

rules = [
    "rule_missing_number",
    "rule_missing_total",
    "rule_missing_uid",
    "rule_missing_iban",
    "rule_unknown_vendor"
]

merged["reject"] = merged[rules].any(axis=1)

merged["prediction"] = merged["reject"].map({
    True: "not_pay",
    False: "pay"
})
pay_recall = (
    merged.loc[merged["disposition"] == "pay", "prediction"]
    == "pay"
).mean()

not_pay_recall = (
    merged.loc[merged["disposition"] == "not_pay", "prediction"]
    == "not_pay"
).mean()

balanced_accuracy = (pay_recall + not_pay_recall) / 2

print("\nPay Recall:", pay_recall)
print("Not Pay Recall:", not_pay_recall)
print("Balanced Accuracy:", balanced_accuracy)

print("\nConfusion Matrix:")
print(pd.crosstab(
    merged["disposition"],
    merged["prediction"]
))
conn = sqlite3.connect("elsinore.sqlite")

blacklist = pd.read_sql_query(
    "SELECT * FROM blacklist", conn
)

paid_invoices = pd.read_sql_query(
    "SELECT * FROM paid_invoices", conn
)

conn.close()

print("\nBlacklist shape:")
print(blacklist.shape)

print("\nBlacklist columns:")
print(blacklist.columns.tolist())

print("\nBlacklist data:")
print(blacklist.head(10).to_string())

print("\nBlacklist missing values:")
print(blacklist.isna().sum())

print("\nPaid invoices columns:")
print(paid_invoices.columns.tolist())

print("\nPaid invoices data:")
print(paid_invoices.head().to_string())
merged["blacklist_uid"] = merged["issuer.uid"].isin(
    blacklist["uid"]
)

merged["blacklist_iban"] = merged["payment.iban"].isin(
    blacklist["iban"]
)

merged["blacklist_name"] = merged["issuer.name"].isin(
    blacklist["name"]
)
merged["blacklist_uid"] = merged["issuer.uid"].isin(
    blacklist["uid"]
)

merged["blacklist_iban"] = merged["payment.iban"].isin(
    blacklist["iban"]
)

merged["blacklist_name"] = merged["issuer.name"].isin(
    blacklist["name"]
)
blacklist_rules = [
    "blacklist_uid",
    "blacklist_iban",
    "blacklist_name"
]

for rule in blacklist_rules:
    print("\nRule:", rule)

    print(pd.crosstab(
        merged[rule],
        merged["disposition"]
    ))
merged["rule_blacklisted"] = merged[
    blacklist_rules
].any(axis=1)

print("\nBlacklist combined:")
print(pd.crosstab(
    merged["rule_blacklisted"],
    merged["disposition"]
))
remaining_errors = merged[
    (merged["disposition"] == "not_pay") &
    (merged["prediction"] == "pay")
]

print("\nPrevious errors:", len(remaining_errors))

print("Detected by blacklist:",
      remaining_errors["rule_blacklisted"].sum())
paid_keys = set(zip(
    paid_invoices["vendor_key"],
    paid_invoices["invoice_number"]
))

merged["rule_already_paid"] = [
    (vendor, number) in paid_keys
    for vendor, number in zip(
        merged["vendor_key"],
        merged["number"]
    )
]

print("\nAlready paid invoices:")
print(pd.crosstab(
    merged["rule_already_paid"],
    merged["disposition"]
))

print("\nPrevious errors detected by duplicate rule:",
      remaining_errors.index.isin(
          merged.index[merged["rule_already_paid"]]
      ).sum())
rules.extend([
    "rule_blacklisted",
    "rule_already_paid"
])

merged["reject"] = merged[rules].any(axis=1)

merged["prediction"] = merged["reject"].map({
    True: "not_pay",
    False: "pay"
})

pay_recall = (
    merged.loc[merged["disposition"] == "pay", "prediction"]
    == "pay"
).mean()

not_pay_recall = (
    merged.loc[merged["disposition"] == "not_pay", "prediction"]
    == "not_pay"
).mean()

balanced_accuracy = (pay_recall + not_pay_recall) / 2

print("\n--- Baseline V2 ---")

print("Pay Recall:", pay_recall)
print("Not Pay Recall:", not_pay_recall)
print("Balanced Accuracy:", balanced_accuracy)

print(pd.crosstab(
    merged["disposition"],
    merged["prediction"]
))
field_pairs = {
    "name": "issuer.name",
    "iban": "payment.iban",
    "street": "issuer.address.street",
    "house_number": "issuer.address.house_number",
    "zip": "issuer.address.zip",
    "city": "issuer.address.city",
    "country": "issuer.address.country"
}

for vendor_field, invoice_field in field_pairs.items():

    rule = f"mismatch_{vendor_field}"

    merged[rule] = (
        merged[vendor_field].notna() &
        merged[invoice_field].notna() &
        (merged[vendor_field] != merged[invoice_field])
    )

    print("\nRule:", rule)

    print(pd.crosstab(
        merged[rule],
        merged["disposition"]
    ))
remaining_errors = merged[
    (merged["disposition"] == "not_pay") &
    (merged["prediction"] == "pay")
]

print("\nRemaining errors:", len(remaining_errors))

for field in field_pairs:

    rule = f"mismatch_{field}"

    print(rule, remaining_errors[rule].sum())
rules.append("mismatch_iban")

merged["reject"] = merged[rules].any(axis=1)

merged["prediction"] = merged["reject"].map({
    True: "not_pay",
    False: "pay"
})

pay_recall = (
    merged.loc[merged["disposition"] == "pay", "prediction"]
    == "pay"
).mean()

not_pay_recall = (
    merged.loc[merged["disposition"] == "not_pay", "prediction"]
    == "not_pay"
).mean()

balanced_accuracy = (pay_recall + not_pay_recall) / 2

print("\n--- Baseline V3 ---")

print("Pay Recall:", pay_recall)
print("Not Pay Recall:", not_pay_recall)
print("Balanced Accuracy:", balanced_accuracy)

print(pd.crosstab(
    merged["disposition"],
    merged["prediction"]
))
issued = pd.to_datetime(
    merged["issued_on"], errors="coerce"
)

due = pd.to_datetime(
    merged["due_on"], errors="coerce"
)

total = pd.to_numeric(
    merged["total"], errors="coerce"
)

subtotal = pd.to_numeric(
    merged["subtotal"], errors="coerce"
)

merged["invalid_date"] = due < issued

merged["invalid_total"] = total <= 0

merged["invalid_subtotal"] = subtotal <= 0

merged["total_below_subtotal"] = total < subtotal

merged["invalid_currency"] = ~merged["currency"].isin(
    ["CHF", "EUR"]
)
validation_rules = [
    "invalid_date",
    "invalid_total",
    "invalid_subtotal",
    "total_below_subtotal",
    "invalid_currency"
]

remaining_errors = merged[
    (merged["disposition"] == "not_pay") &
    (merged["prediction"] == "pay")
]

print("\nRemaining errors:", len(remaining_errors))

for rule in validation_rules:

    print("\nRule:", rule)

    print(pd.crosstab(
        merged[rule],
        merged["disposition"]
    ))

    print("New detections:",
          remaining_errors[rule].sum())
    