"""Real-invoice amount patterns: discount, shipping, rounding, deposit, Skonto, credit note.
    python tests/test_realworld_amounts.py   (also runs under pytest)

The training invoices never carry these lines; a real invoice that does must not trip vat_arith_bad."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import audit, extract  # noqa: E402
from elsinore.normalize import adjustment_kind, signed_amount  # noqa: E402

STEINER = dict(name="Steiner AG", uid="CHE-768.697.541", address=dict(street="Masanserstrasse", house_number="94",
                                                                      zip="7000", city="Chur", country="CH"))


def ext(sub, total):
    return dict(number="00057", issued_on="2026-08-17", due_on="2026-09-16", currency="CHF", issuer=STEINER,
                subtotal=sub, total=total, payment=dict(iban="CH6318774861636009879", reference=None))


def flags(sub, total, **aux):
    F, why = audit.audit(ext(sub, total), aux)
    return audit.hard_flags(F), audit.watch_flags(F), F, why


def test_signed_amounts():
    for s, v in [("Rabatt 5 % -148.15", -148.15), ("Discount 10 % 373.10-", -373.10), ("(88.89)", -88.89),
                 ("Versandkosten 45.00", 45.0), ("Rundungsdifferenz -0.02", -0.02), ("Fr. 3'203.--", 3203.0),
                 ("Deposit received 12.07.2026 -1'000.00", -1000.0)]:
        assert signed_amount(s) == v, (s, signed_amount(s))
    assert adjustment_kind("Zahlbar innert 10 Tagen abzüglich 2 % Skonto") == "early"
    assert adjustment_kind("Transport") == "charge" and adjustment_kind("Report") == "carry"
    assert adjustment_kind("Übertrag") == "carry" and adjustment_kind("Riporto") == "carry"
    assert adjustment_kind("Transport") == "charge" and adjustment_kind("Reportage fee") == "charge"


def test_adjustments_leave_out_skonto_and_unprinted():
    text = "Remise 3 % -111.93\nFrais de port 18.50"
    a = extract.adjustments(["Remise 3 % -111.93", "Frais de port 18.50", "2 % Skonto 80.66", "Rabatt 99.00"], text)
    assert [(x["kind"], x["amount"]) for x in a] == [("discount", -111.93), ("charge", 18.5)]
    assert extract.adjustments(["Übertrag 4'099.00"], "Übertrag 4'099.00") == []          # page carry, not a charge


def test_discount_adds_up():
    # 3731.00 - 111.93 = 3619.07 net, VAT 8.1 % 293.14, total 3912.21
    adj = [dict(label="Remise 3 % -111.93", amount=-111.93, kind="discount")]
    hard, watch, F, why = flags(3731.0, 3912.21, vat_sum=293.14, vat_rate=8.1, adjustments=adj, adj_applied=-111.93)
    assert "vat_arith_bad" not in hard and "vat_rate_bad" not in hard, (hard, why)
    hard, *_ = flags(3731.0, 3912.21, vat_sum=293.14)                    # the same invoice read without the discount
    assert "vat_arith_bad" in hard


def test_rounding_printed_and_implicit():
    adj = [dict(label="Rundungsdifferenz -0.02", amount=-0.02, kind="rounding")]
    hard, *_ = flags(3743.40, 4046.60, vat_sum=303.22, adjustments=adj, rounding=-0.02)
    assert "vat_arith_bad" not in hard
    hard, _, F, why = flags(3743.40, 4046.60, vat_sum=303.22)            # no rounding line printed
    assert "vat_arith_bad" not in hard and F["x_rounding_implicit"] == 1, why
    hard, *_ = flags(3743.40, 4046.70, vat_sum=303.22)                   # 8 Rappen off is not rounding
    assert "vat_arith_bad" in hard


def test_deposit_qr_asks_for_the_rest():
    qr = dict(amount=3033.21, iban="CH6318774861636009879")
    _, watch, F, _ = flags(3731.0, 4033.21, vat_sum=302.21, qr=qr, amount_due=3033.21,
                           adjustments=[dict(label="Deposit -1000.00", amount=-1000.0, kind="deposit")], deposit=-1000.0)
    assert F["qr_amount_mismatch"] == 0 and "qr_amount_mismatch" not in watch
    _, watch, *_ = flags(3731.0, 4033.21, vat_sum=302.21, qr=qr)          # no deposit printed: a real mismatch
    assert "qr_amount_mismatch" in watch


def test_credit_note_is_never_paid_unseen():
    _, watch, *_ = flags(385.0, 416.19, vat_sum=31.19, credit_note=True)
    assert "x_credit_note" in watch


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
