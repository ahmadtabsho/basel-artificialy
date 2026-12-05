"""Second-read confirmation (elsinore/confirm.py).   python tests/test_confirm.py   (also runs under pytest)

Synthetic second reads (text2 = Tesseract, text3 = zoomed bands) against a real vendor in elsinore.sqlite:
Steiner AG, CHE-768.697.541, master IBAN CH63 1877 4861 6360 0987 9.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import confirm as C  # noqa: E402

UID, MASTER = "CHE-768.697.541", "CH6318774861636009879"
OFF_BY_ONE = "CH6318774861636009779"           # one digit off the master, bad check digits


def ext(iban=MASTER, uid=UID, sub=2963.0, total=3203.0):
    return dict(number="00057", issued_on="2026-08-17", due_on="2026-09-16", currency="CHF", subtotal=sub,
                total=total, issuer=dict(name="Steiner AG", uid=uid, address={}),
                payment=dict(iban=iban, reference=None))


def rec(text2=None, text3=None, native=None):
    if native is not None:
        return dict(pages=[dict(page=0, source="native", text=native)])
    return dict(pages=[dict(page=0, source="ocr", text="(first read)", text2=text2, text3=text3)])


def g4(s):
    return " ".join(s[i:i + 4] for i in range(0, len(s), 4))


def test_printed_fraud_is_confirmed():
    # the paper really prints the off-by-one IBAN: both reads see it, so the rule stands
    r = C.confirm(ext(OFF_BY_ONE), {"vat_sum": 240.0}, rec(text2=f"IBAN {g4(OFF_BY_ONE)}"))
    assert r["iban_mismatch"] == "confirmed" and r["iban_invalid"] == "confirmed"
    assert r["seen"]["iban"] == ["ocr2"] and not r["suggest"]


def test_smudged_digit_is_contradicted():
    # first OCR read a smudged 8 as 7; Tesseract and the zoomed footer show the master IBAN
    r = C.confirm(ext(OFF_BY_ONE), {}, rec(text2=f"IBAN {g4(MASTER)}", text3=f"IBAN: {g4(MASTER)}"))
    assert r["iban_mismatch"] == "contradicted" and r["iban_invalid"] == "contradicted"
    assert r["suggest"] == {"iban": MASTER} and "disagree" in r["why"]["iban_mismatch"]


def test_no_second_read_is_inconclusive():
    r = C.confirm(ext(OFF_BY_ONE), {}, rec())
    assert r["iban_mismatch"] == "inconclusive" and r["reads"] == []


def test_born_digital_text_layer_confirms():
    r = C.confirm(ext(OFF_BY_ONE), {}, rec(native=f"Steiner AG\nIBAN {g4(OFF_BY_ONE)}\nCHE-768.697.541 MWST"))
    assert r["iban_mismatch"] == "confirmed" and r["uid_invalid"] == "confirmed"


def test_unread_iban_cut_off_at_master_prefix():
    r = C.confirm(ext(None), {"printed_iban": MASTER[:14]}, rec(text2="Bankverbindung\nIBAN CH63 1877 4861 63"))
    assert r["missing_field"] == "contradicted" and r["iban_mismatch"] == "contradicted"
    assert r["suggest"] == {"iban": MASTER}


def test_cut_off_found_in_page_text_only():
    page = dict(page=0, source="ocr", text="Bankverbindung\nIBAN CH63 1877 4861 636", text2=None, text3=None)
    r = C.confirm(ext(None), {}, dict(pages=[page]))
    assert r["missing_field"] == "contradicted" and "cut off" in r["why"]["missing_field"]
    page["text"] = "IBAN CH63 1877 4861 6360 0937 9  Bankverbindung"     # a misread digit, not a cut
    assert C.confirm(ext(None), {}, dict(pages=[page]))["missing_field"] == "inconclusive"


def test_smeared_digit_beats_two_agreeing_reads():
    # the '6' of 4861 is an ink blot: first read '48 1', Tesseract '48@1', the zoom guesses '4801'. The extraction
    # took '4801' and the zoom agrees, but the paper prints a smear, not a 0.
    wrong = "CH6318774801636009879"
    page = dict(page=0, source="ocr", text="IBAN CH63 1877 48 1 6360 0987 9", text2="IBAN CH63 1877 48@1 6360 0987 9",
                text3="IBAN CH63 1877 4801 6360 0987  9")
    r = C.confirm(ext(wrong), {}, dict(pages=[page]))
    assert r["iban_mismatch"] == "contradicted" and r["suggest"] == {"iban": MASTER}
    assert "smeared" in r["why"]["iban_mismatch"]
    r = C.confirm(ext(None), {}, dict(pages=[page]))                       # the IBAN came out empty
    assert r["missing_field"] == "contradicted" and r["iban_mismatch"] == "contradicted"


def test_printed_off_by_one_is_not_a_smear():
    page = dict(page=0, source="ocr", text=f"IBAN {g4(OFF_BY_ONE)}", text2=f"IBAN {g4(OFF_BY_ONE)}", text3=None)
    assert C.confirm(ext(OFF_BY_ONE), {}, dict(pages=[page]))["iban_mismatch"] == "confirmed"


def test_blacked_out_iban_stays_missing():
    r = C.confirm(ext(None), {}, rec(text2="IBAN:  UID-Nr.:"))
    assert r["missing_field"] == "inconclusive" and r["iban_mismatch"] == "inconclusive"


def test_one_digit_off_uid_printed_is_confirmed():
    off = "CHE-768.697.542"
    r = C.confirm(ext(uid=off), {}, rec(text2=f"MWST-Nr. {off} MWST"))
    assert r["unknown_vendor"] == "confirmed"


def test_uid_misread_is_contradicted():
    r = C.confirm(ext(uid="CHE-768.697.547"), {}, rec(text2=f"MWST-Nr. {UID} MWST"))
    assert r["unknown_vendor"] == "contradicted" and r["suggest"]["uid"] == UID


def test_misread_total_contradicted_by_qr_amount():
    # subtotal 2963.00 + VAT 240.00 = 3203.00; OCR read the total as 3208.00, the QR-bill says 3203.00
    a = {"vat_sum": 240.0, "qr": {"amount": 3203.0, "iban": MASTER}}
    r = C.confirm(ext(total=3208.0), a, rec(text2="Zwischensumme 2'963.00\nMWST 8.1 % 240.00\nTotal CHF 3'2O8.0"))
    assert r["vat_arith_bad"] == "contradicted" and r["suggest"] == {"total": 3203.0}


def test_vat_off_on_paper_is_confirmed():
    r = C.confirm(ext(total=3208.0), {"vat_sum": 240.0},
                  rec(text2="Zwischensumme 2'963.00\nMWST 8.1 % 240.00\nTotal CHF 3'208.00"))
    assert r["vat_arith_bad"] == "confirmed" and not r["suggest"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
