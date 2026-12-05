"""Hard rules + TabPFN combined (elsinore/decide.py).   python tests/test_decide.py   (also runs under pytest)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import decide  # noqa: E402

CLEAN = {"vendor_known": 1, "iban_valid": 1, "uid_valid": 1, "n_missing": 0, "missing_uid": 0, "ocr_score": 0.99,
         "recipient_sim": 1.0, "amt_log_ratio_median": 0.03}


def run(p, hard="", **F):
    return decide.combine({**CLEAN, **F}, p, hard)


def test_veto_wins_over_a_safe_score():
    d = run(0.001, "dup_exact,dup_norm")
    assert d["disposition"] == "not_pay" and d["route"].startswith("fast-path:hard-rule[")
    assert d["model_says"] == "pay" and not d["agree"]


def test_evidence_rule_and_model_agree():
    d = run(0.99, "vat_arith_bad")
    assert d["disposition"] == "not_pay" and d["route"].startswith("fast-path:hard-rule+tabpfn[") and d["agree"]


def test_evidence_rule_but_model_says_pay_goes_to_review():
    d = run(0.02, "missing_field")
    assert d["disposition"] == "review" and "rule-vs-tabpfn" in d["route"] and not d["agree"]
    assert decide.fallback(d) == "not_pay"          # nobody to ask: the rule's side wins


def test_clean_and_low_risk_pays():
    d = run(0.0001)
    assert d["disposition"] == "pay" and d["route"] == "fast-path:low-risk" and d["agree"]


def test_model_catches_what_rules_missed():
    d = run(0.97)
    assert d["disposition"] == "not_pay" and d["route"] == "fast-path:high-risk"
    assert d["rules_say"] == "pay" and not d["agree"]


def test_watch_flag_blocks_automatic_payment():
    for F in ({"qr_iban_vs_printed": 1}, {"amt_log_ratio_median": 2.5}, {"recipient_sim": 0.4}, {"ocr_score": 0.6}):
        d = run(0.0001, **F)
        assert d["disposition"] == "review" and d["route"].startswith("review:watch["), F
        assert decide.fallback(d) == "not_pay"


def test_normal_amount_swings_are_not_watched():
    assert run(0.0001, amt_log_ratio_median=1.8)["disposition"] == "pay"      # 63x: seen on paid invoices


def test_unsure_model_and_missing_score():
    assert run(0.5)["disposition"] == "review"
    d = run(None)
    assert d["model_says"] == "unsure" and d["disposition"] == "review" and decide.fallback(d) == "not_pay"


def test_nan_hard_cell_means_no_rule():
    assert decide.combine(CLEAN, 0.0001, float("nan"))["disposition"] == "pay"


def test_unread_iban_is_evidence_not_veto():
    # IBAN empty: 'iban_mismatch' (None != master) is no proof of a changed bank account
    d = run(0.02, "iban_mismatch,missing_field", missing_iban=1, n_missing=1)
    assert d["veto"] == [] and d["evidence"] == ["iban_mismatch", "missing_field"]
    assert d["disposition"] == "review" and decide.fallback(d) == "not_pay"
    d = run(0.99, "iban_mismatch,missing_field", missing_iban=1, n_missing=1)
    assert d["disposition"] == "not_pay" and d["route"].startswith("fast-path:hard-rule+tabpfn[")
    d = run(0.02, "iban_mismatch", missing_iban=0)                       # a read IBAN: still a veto
    assert d["disposition"] == "not_pay" and d["veto"] == ["iban_mismatch"]


def test_bad_check_digits_need_a_confirmation_to_veto():
    d = run(0.02, "iban_mismatch,iban_invalid", iban_valid=0)
    assert d["veto"] == [] and d["disposition"] == "review"
    d = decide.combine({**CLEAN, "iban_valid": 0}, 0.02, "iban_mismatch,iban_invalid",
                       confirm={"iban_mismatch": "confirmed", "iban_invalid": "confirmed"})
    assert d["veto"] == ["iban_mismatch"] and d["disposition"] == "not_pay"


def test_contradicted_rule_goes_to_review_with_suggestion():
    conf = {"iban_mismatch": "contradicted", "iban_invalid": "contradicted", "suggest": {"iban": "CH63..."},
            "why": {"iban_mismatch": "OCR engines disagree on the IBAN"}}
    d = decide.combine({**CLEAN, "iban_valid": 0}, 0.99, "iban_mismatch,iban_invalid", confirm=conf)
    assert d["disposition"] == "review" and d["route"] == "review:misread[iban_mismatch,iban_invalid]"
    assert d["veto"] == d["evidence"] == [] and d["suggest"] == {"iban": "CH63..."}
    assert decide.fallback(d) == "not_pay"                                 # never paid unseen
    # another veto on a field that was read still decides
    d = decide.combine(CLEAN, 0.99, "dup_exact,iban_invalid", confirm={"iban_invalid": "contradicted"})
    assert d["disposition"] == "not_pay" and d["veto"] == ["dup_exact"]


def test_confirmed_and_inconclusive_change_nothing():
    for st in ("confirmed", "inconclusive"):
        d = decide.combine(CLEAN, 0.99, "vat_arith_bad", confirm={"vat_arith_bad": st})
        assert d["disposition"] == "not_pay" and d["route"].startswith("fast-path:hard-rule+tabpfn[")


def test_out_of_distribution_makes_the_model_unsure():
    rep = {"ood": True, "n": 3, "drift": [{"feature": f} for f in ("ocr_score", "terms_days", "vat_sum_err")]}
    d = decide.combine(CLEAN, 0.0001, "", ood=rep)
    assert d["model_says"] == "unsure" and d["disposition"] == "review"
    assert d["route"] == "review:ood[ocr_score,terms_days,vat_sum_err]" and decide.fallback(d) == "not_pay"
    d = decide.combine(CLEAN, 0.99, "vat_arith_bad", ood=rep)               # rule + confident model, but drift
    assert d["disposition"] == "review" and d["route"].startswith("review:ood[")
    assert decide.combine(CLEAN, 0.0001, "", ood={**rep, "ood": False})["disposition"] == "pay"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
