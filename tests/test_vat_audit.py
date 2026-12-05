"""Audit behaviour for invoices from outside Switzerland.   python tests/test_vat_audit.py   (also runs under pytest)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import audit, classify, config  # noqa: E402
from ui import checks as CK, pages  # noqa: E402

import pandas as pd  # noqa: E402


def _de(total=119.0, rc=False, vat_ok=True, n_vat=1):
    ext = {"number": "R-1", "issued_on": "2026-01-02", "due_on": "2026-02-01", "currency": "EUR",
           "issuer": {"name": "Muster GmbH", "uid": None, "address": {"country": "DE"}},
           "subtotal": 100.0, "total": total, "payment": {"iban": "DE89370400440532013000"}}
    aux = {"vat_sum": total - 100.0, "vat_amounts": [1] * n_vat, "reverse_charge": rc,
           "issuer_vat_id": {"id": "DE136695976", "valid": vat_ok, "country": "DE"}}
    return ext, aux


def test_local_rate_is_not_a_hard_fail():
    F, why = audit.audit(*_de(119.0))
    assert F["vat_rate_bad"] == 0 and "vat_rate_bad" not in audit.hard_flags(F)
    assert F["x_jurisdiction"] == "DE" and F["x_vat_id"]


def test_rate_wrong_everywhere_still_fails():
    F, _ = audit.audit(*_de(131.0))           # 31 %: neither Swiss nor German
    assert F["vat_rate_bad"] == 1


def test_mixed_rates_inside_the_band():
    F, _ = audit.audit(*_de(112.0, n_vat=2))  # 7 % and 19 % lines blend to 12 %
    assert F["vat_rate_bad"] == 0


def test_reverse_charge_with_vat_is_reported():
    _, why = audit.audit(*_de(119.0, rc=True))
    assert any("reverse charge" in w for w in why)


def test_bad_vat_number_is_reported_and_shown():
    ext, aux = _de(119.0, vat_ok=False)
    F, why = audit.audit(ext, aux)
    assert any("fails its check digit" in w for w in why)
    c = {x["id"]: x for x in CK.build_checks(F, ext, aux, {})}
    assert c["vat_id"]["status"] == "warn" and c["vat_rate"]["label"].endswith("DE rate")


def test_x_facts_never_reach_the_model():
    F, _ = audit.audit(*_de(119.0))
    cols = classify.feature_columns(pd.DataFrame([F, {**F, "x_vat_id_valid": 0.0, "x_reverse_charge": 1.0, "total": 1.0}]))
    assert not [c for c in cols if c.startswith("x_")]


def test_policy_flag():
    ext, aux = _de(119.0)
    old = config.ACCEPT_FOREIGN_VAT_ID
    try:
        config.ACCEPT_FOREIGN_VAT_ID = False
        assert "missing_field" in audit.hard_flags(audit.audit(ext, aux)[0])
        config.ACCEPT_FOREIGN_VAT_ID = True
        h = audit.hard_flags(audit.audit(ext, aux)[0])
        assert "missing_field" not in h and "unknown_vendor" in h   # not in the vendor master: still stopped
    finally:
        config.ACCEPT_FOREIGN_VAT_ID = old


def test_uid_box_ignores_a_website_span():
    t = pages.targets({"issuer": {"uid": "CHE-116.281.710"}}, {"issuer_uid": "www.steiner.ch"}, {})
    assert [x["cands"] for x in t if x["key"] == "issuer.uid"] == [["che116281710"]]


if __name__ == "__main__":
    n = 0
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            n += 1
    print(f"{n} test groups passed")
