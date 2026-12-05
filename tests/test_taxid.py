"""Tax id / VAT robustness on real-invoice noise.   python tests/test_taxid.py   (also runs under pytest)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elsinore import taxid as T  # noqa: E402
from elsinore.normalize import clean_uid  # noqa: E402


def valid(prefix, stem, suffix=""):
    """Complete `stem` with the last digit that makes the check digits valid."""
    for d in "0123456789":
        if T.check(prefix, stem + d + suffix):
            return stem + d
    raise AssertionError(f"no valid check digit for {prefix}{stem}")


DE = "DE" + valid("DE", "13669597")
CHE = valid("CHE", "11628171")
AT = "ATU" + valid("ATU", "1336960")
IT = "IT" + valid("IT", "0074379072")
EL = valid("EL", "09401420")
PT = "PT" + valid("PT", "50000000")
NL_ = valid("NL", "00449542", "B01")


def ids(text, **kw):
    return [h["id"] for h in T.find_tax_ids(text, **kw)]


def test_check_digits():
    assert T.check("CHE", CHE) and not T.check("CHE", CHE[:-1] + str((int(CHE[-1]) + 1) % 10))
    assert T.check("DE", DE[2:]) and T.check("ATU", AT[3:]) and T.check("IT", IT[2:])
    assert T.check("EL", EL) and T.check("PT", PT[2:]) and T.check("NL", NL_ + "B01")
    assert T.check("BE", "0403170701") and T.check("LU", "15027442")
    assert T.check("FR", "40303265045") and T.check("DK", "13585628")


def test_labels_and_spacing():
    assert ids(f"USt-IdNr.: DE {DE[2:5]} {DE[5:8]} {DE[8:]}") == [DE]
    assert ids(f"MWST-Nr. CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]} MWST") == ["CHE" + CHE]
    assert ids(f"UID-Nr: {AT}") == [AT]
    assert ids(f"P.IVA {IT}") == [IT]
    assert ids(f"BTW-nr NL{NL_}B01") == [f"NL{NL_}B01"]


def test_ocr_noise():
    o = CHE[:1] + "O" + CHE[2:] if CHE[1] == "0" else CHE
    assert ids(f"UID: CHE-{o[:3]}.{o[3:6]}.{o[6:]}") == ["CHE" + CHE]
    assert ids(f"UID: CHE {CHE[:3]} {CHE[3:6]} {CHE[6:]}") == ["CHE" + CHE]
    assert clean_uid(f"CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]} MWST") == f"CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]}"


def test_greece_prefix():
    h = T.find_tax_ids(f"ΑΦΜ / VAT: GR {EL}")
    assert h and h[0]["id"] == "EL" + EL and h[0]["country"] == "GR" and h[0]["printed_iso_prefix"]


def test_not_tax_ids():
    assert ids("IBAN DE89 3704 0044 0532 0130 00") == []
    assert ids("DE89370400440532013000") == []
    assert ids("www.steiner-che.ch") == [] and ids("https://shop.example.de/DE123456789") == []
    assert ids("Tel. +49 89 123 456 789") == []
    assert ids("Our IT department 12345678901") == []       # IT without a VAT label is a word
    assert ids("ES 12345678Z") == []                          # needs a label: 'es' is a word in three languages
    assert ids(f"NIF: ES{'B'}{'1234567'}{'4'}") == ["ESB12345674"]


def test_is_noise():
    for s in ("www.firma.ch", "info@firma.ch", "https://firma.de", "MWST-Nr.:", "CH93 0076 2011 6238 5295 7",
              "+41 44 123 45 67", "CH-8004", "90462", None, ""):
        assert T.is_noise(s), s
    for s in (f"CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]}", DE, AT, "EL" + EL):
        assert not T.is_noise(s), s
    assert clean_uid("www.steiner-ag.ch") is None and clean_uid("info@steiner.ch") is None


def test_date_after_id_and_buyer():
    assert ids(f"USt-IdNr. {DE} 12.05.2024") == [DE]
    h = T.find_tax_ids(f"N° TVA client: CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]}")
    assert h and h[0]["buyer"]


def test_rates_and_jurisdiction():
    assert 0.19 in T.vat_rates("DE") and 0.081 in T.vat_rates("CH") and 0.0 in T.vat_rates("FR")
    assert T.vat_rates("US") == (0.0,)
    assert T.jurisdiction("CHE-123.456.789", {"country": "DE"}, "DE", "DE89") == "CH"
    assert T.jurisdiction(None, {"country": "IT"}, "CH", None) == "IT"
    assert T.jurisdiction(None, None, None, "AT61190") == "AT"
    assert T.REVERSE_CHARGE.search("Steuerschuldnerschaft des Leistungsempfängers")
    assert T.REVERSE_CHARGE.search("Reverse charge: VAT to be accounted for by the recipient")


def test_norm():
    assert T.norm_tax_id(f"CHE-{CHE[:3]}.{CHE[3:6]}.{CHE[6:]} MWST") == "CHE" + CHE
    assert T.norm_tax_id(f"GR{EL}") == "EL" + EL


if __name__ == "__main__":
    n = 0
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            n += 1
    print(f"{n} test groups passed")
