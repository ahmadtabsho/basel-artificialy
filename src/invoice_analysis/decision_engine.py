import sqlite3
import pandas as pd
from pathlib import Path

def normalize_text(value):

    if pd.isna(value):
        return None

    return " ".join(
        str(value).upper().split()
    ) or None


def normalize_iban(value):

    if pd.isna(value):
        return None

    return "".join(
        str(value).upper().split()
    ) or None


def normalize_uid(value):

    if pd.isna(value):
        return None

    return "".join(
        str(value).upper().split()
    ) or None

def is_valid_iban(value):

    iban = normalize_iban(value)

    if iban is None:
        return False

    if len(iban) < 5:
        return False

    if not iban.isascii() or not iban.isalnum():
        return False

    if not iban[:2].isalpha():
        return False

    if not iban[2:4].isdigit():
        return False

    rearranged = iban[4:] + iban[:4]

    numeric = ""

    for char in rearranged:

        if char.isalpha():
            numeric += str(ord(char) - 55)
        else:
            numeric += char

    return int(numeric) % 97 == 1

class DecisionEngine:

    def __init__(self, db_path=None):

        if db_path is None:
            db_path = Path(__file__).parent / "elsinore.sqlite"

        with sqlite3.connect(db_path) as conn:

            self.vendors = pd.read_sql_query(
                "SELECT * FROM vendors", conn
            )

            self.blacklist = pd.read_sql_query(
                "SELECT * FROM blacklist", conn
            )

            self.paid_invoices = pd.read_sql_query(
                "SELECT * FROM paid_invoices", conn
            )
            self.vendor_lookup = {
            normalize_uid(row["uid"]): row
            for _, row in self.vendors.iterrows()
        }

        self.blacklist_uids = {
            normalize_uid(value)
            for value in self.blacklist["uid"]
        } - {None}

        self.blacklist_ibans = {
            normalize_iban(value)
            for value in self.blacklist["iban"]
        } - {None}

        self.blacklist_names = {
            normalize_text(value)
            for value in self.blacklist["name"]
        } - {None}

        self.paid_keys = {
            (row["vendor_key"], normalize_text(row["invoice_number"]))
            for _, row in self.paid_invoices.iterrows()
        }
    def classify_invoice(self, extraction):

        reasons = []

        issuer = extraction.get("issuer") or {}
        payment = extraction.get("payment") or {}

        number = normalize_text(extraction.get("number"))
        uid = normalize_uid(issuer.get("uid"))
        name = normalize_text(issuer.get("name"))
        iban = normalize_iban(payment.get("iban"))

        total = pd.to_numeric(
            extraction.get("total"), errors="coerce"
        )

        subtotal = pd.to_numeric(
            extraction.get("subtotal"), errors="coerce"
        )

        # Rule 1: Missing invoice number
        if number is None:
            reasons.append("missing_number")

        # Rule 2: Missing total
        if pd.isna(total):
            reasons.append("missing_total")

        # Rule 3: Missing UID
        if uid is None:
            reasons.append("missing_uid")

        # Rule 4: Missing IBAN
        if iban is None:
            reasons.append("missing_iban")

        # Rule 5: Unknown vendor
        vendor = self.vendor_lookup.get(uid)

        if vendor is None:
            reasons.append("unknown_vendor")

        # Rule 6: Blacklisted vendor
        if (
            uid in self.blacklist_uids
            or iban in self.blacklist_ibans
            or name in self.blacklist_names
        ):
            reasons.append("blacklisted_vendor")

        # Rule 7: Already paid
        if vendor is not None:

            vendor_key = vendor["vendor_key"]

            if (vendor_key, number) in self.paid_keys:
                reasons.append("already_paid")

        # Rule 8: IBAN mismatch
        if vendor is not None:

            registered_iban = normalize_iban(vendor["iban"])

            if (
                registered_iban is not None
                and iban is not None
                and registered_iban != iban
            ):
                reasons.append("iban_mismatch")

        # Rule 9: Invalid IBAN checksum
        if iban is not None and not is_valid_iban(iban):
            reasons.append("invalid_iban")

        # Rule 10: Amount anomaly
        if (
            pd.notna(total)
            and pd.notna(subtotal)
            and subtotal > 0
        ):

            tax_rate = ((total - subtotal) / subtotal) * 100

            if tax_rate > 10:
                reasons.append("amount_anomaly")

        return {
            "disposition": "not_pay" if reasons else "pay",
            "reasons": reasons
        }