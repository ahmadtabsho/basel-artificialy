"""Offline assertions on synthetic invoices; no competition data or API access."""

import copy
import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

from baseline_decision_engine import DecisionEngine as BaselineDecisionEngine
from decision_engine import DecisionEngine, VatEvidence, reconcile_vat


class VatRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        connect = sqlite3.connect
        cls.connections = []
        def synthetic_database(*args, **kwargs):
            connection = connect(":memory:")
            connection.executescript("""
                CREATE TABLE vendors (vendor_key INTEGER, uid TEXT, iban TEXT);
                CREATE TABLE blacklist (uid TEXT, iban TEXT, name TEXT);
                CREATE TABLE paid_invoices (vendor_key INTEGER, invoice_number TEXT);
                INSERT INTO vendors VALUES (1, 'SYNTHETIC', 'GB82WEST12345698765432');
            """)
            cls.connections.append(connection)
            return connection
        with patch("sqlite3.connect", side_effect=synthetic_database):
            cls.engine = DecisionEngine()
            cls.baseline = BaselineDecisionEngine()

    @classmethod
    def tearDownClass(cls):
        for connection in cls.connections:
            connection.close()

    def setUp(self):
        self.invoice = {
            "number": "SYNTHETIC-001", "subtotal": "100.00", "total": "108.10",
            "issuer": {"uid": "SYNTHETIC", "name": "Example"},
            "payment": {"iban": "GB82WEST12345698765432"},
        }

    def classify(self, **kwargs):
        return self.engine.classify_invoice(self.invoice, vat_evidence=VatEvidence(**kwargs))

    def test_correct_printed_vat(self):
        result = self.classify(printed_vat_candidates=("8.10",))
        self.assertEqual(result["disposition"], "pay")
        self.assertTrue(result["auto_pay_eligible"])

    def test_inconsistent_vat_adds_eleventh_rule(self):
        result = self.classify(printed_vat_candidates=("2.60",))
        self.assertEqual(result["reasons"], ["vat_reconciliation"])
        self.assertEqual(result["disposition"], "not_pay")

    def test_missing_vat_preserves_binary_baseline_but_requires_review(self):
        result = self.engine.classify_invoice(self.invoice)
        self.assertEqual(result["disposition"], self.baseline.classify_invoice(self.invoice)["disposition"])
        self.assertEqual(result["vat_reconciliation"]["status"], "missing")
        self.assertTrue(result["requires_review"])
        self.assertFalse(result["auto_pay_eligible"])

    def test_empty_candidates_require_review(self):
        self.assertTrue(self.classify(printed_vat_candidates=())["requires_review"])

    def test_conflicting_candidates_never_select_balancing_value(self):
        for values in [("2.60", "8.10"), ("8.10", "2.60")]:
            with self.subTest(values=values):
                result = self.classify(printed_vat_candidates=values)
                self.assertEqual(result["vat_reconciliation"]["status"], "conflicting")
                self.assertTrue(result["requires_review"])
                self.assertFalse(result["auto_pay_eligible"])

    def test_matching_repeated_candidates_are_not_conflicting(self):
        self.assertTrue(self.classify(printed_vat_candidates=(8.1, "8.10"))["auto_pay_eligible"])

    def test_zero_rated_invoice(self):
        self.invoice["total"] = "100.00"
        self.assertTrue(self.classify(printed_vat_candidates=(0,))["auto_pay_eligible"])

    def test_one_cent_tolerance_and_two_cent_rejection(self):
        for total, expected in [("108.11", "consistent"), ("108.12", "inconsistent")]:
            with self.subTest(total=total):
                self.invoice["total"] = total
                self.assertEqual(self.classify(printed_vat_candidates=("8.10",))["vat_reconciliation"]["status"], expected)

    def test_saved_float_noise_and_half_cent_rounding(self):
        for residual, expected in [(2.91e-11, "consistent"), (0.01000000001, "consistent"),
                                   ("0.014", "consistent"), ("0.015", "inconsistent")]:
            with self.subTest(residual=residual):
                self.assertEqual(self.classify(saved_residual=residual)["vat_reconciliation"]["status"], expected)

    def test_invalid_residual_is_reviewed(self):
        for value in [-1, float("nan"), float("inf"), "bad", True]:
            with self.subTest(value=value):
                result = self.classify(saved_residual=value)
                self.assertEqual(result["vat_reconciliation"]["status"], "invalid")
                self.assertFalse(result["auto_pay_eligible"])

    def test_missing_amount_with_printed_vat_requires_review(self):
        self.invoice["subtotal"] = None
        self.assertTrue(self.classify(printed_vat_candidates=("8.10",))["requires_review"])

    def test_existing_rejection_survives_consistent_vat(self):
        self.invoice["number"] = None
        result = self.classify(printed_vat_candidates=("8.10",))
        self.assertEqual(result["disposition"], "not_pay")
        self.assertIn("missing_number", result["reasons"])

    def test_inputs_not_mutated(self):
        before = copy.deepcopy(self.invoice)
        self.classify(printed_vat_candidates=("2.60",))
        self.assertEqual(self.invoice, before)

    def test_labels_ids_and_final_predictions_not_accepted_as_vat_input(self):
        for field in ["id", "disposition", "hard", "vat_arith_bad", "p_not_pay"]:
            with self.subTest(field=field), self.assertRaises(TypeError):
                VatEvidence(**{field: "not_pay"})
        with self.assertRaises(TypeError):
            self.engine.classify_invoice(self.invoice, vat_evidence={"saved_residual": 0})

    def test_evidence_sources_cannot_be_mixed(self):
        with self.assertRaises(ValueError):
            VatEvidence(printed_vat_candidates=("8.10",), saved_residual=0)

    def test_invalid_tolerance_rejected(self):
        with self.assertRaises(ValueError):
            reconcile_vat(self.invoice, tolerance=-1)

    def test_metadata_changes_cannot_change_predictions(self):
        from reproduce_analysis import align_vat_residuals, predict_extended
        features = pd.DataFrame({"id": ["a", "b"], "split": ["train", "train"],
                                 "vat_sum_err": [0, 5.5], "disposition": ["pay", "not_pay"],
                                 "hard": ["", "vat_arith_bad"], "p_not_pay": [0, 1]})
        expected = predict_extended(self.engine, [self.invoice] * 2,
                                    align_vat_residuals(features, ["a", "b"])).tolist()
        features["disposition"] = ["not_pay", "pay"]
        features["hard"] = ["arbitrary", ""]
        features["p_not_pay"] = [1, 0]
        features["id"] = ["renamed-a", "renamed-b"]
        actual = predict_extended(self.engine, [self.invoice] * 2,
                                  align_vat_residuals(features.iloc[::-1], ["renamed-a", "renamed-b"])).tolist()
        self.assertEqual(actual, expected)

    def test_invalid_join_rejected(self):
        from reproduce_analysis import align_vat_residuals
        for ids in [["a", "a"], ["a", "missing"]]:
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                align_vat_residuals(pd.DataFrame({"id": ids, "split": ["train"] * 2,
                                                 "vat_sum_err": [0, 5.5]}), ["a", "b"])

    def test_incomplete_prediction_input_rejected(self):
        from reproduce_analysis import predict_extended
        with self.assertRaises(ValueError):
            predict_extended(self.engine, [self.invoice], [])


if __name__ == "__main__":
    unittest.main()
