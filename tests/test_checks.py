import pytest

from invoice_triage import checks


@pytest.mark.parametrize(
    ("iban", "valid"),
    [
        ("CH93 0076 2011 6238 5295 7", True),  # the standard Swiss example
        ("CH9300762011623852958", False),  # last digit changed
        ("CH93", False),
        (None, False),
    ],
)
def test_iban_check_digits(iban: str | None, valid: bool) -> None:
    assert checks.iban_is_valid(iban) is valid


@pytest.mark.parametrize(
    ("uid", "valid"),
    [
        ("CHE-123.456.788", True),  # 5+8+9+8+35+36+35+32 = 168; 11 - 168 % 11 = 8
        ("CHE-123.456.788 MWST", True),
        ("CHE-123.456.789", False),
        ("123.456.788", False),
        (None, False),
    ],
)
def test_uid_check_digit(uid: str | None, valid: bool) -> None:
    assert checks.uid_is_valid(uid) is valid


def test_qr_reference_check_digit() -> None:
    # The example of the Swiss QR-bill implementation guidelines.
    assert checks.qr_reference_is_valid("21 00000 00003 13947 14300 09017")
    assert not checks.qr_reference_is_valid("210000000003139471430009018")


def test_creditor_reference_check_digits() -> None:
    # The example of ISO 11649.
    assert checks.creditor_reference_is_valid("RF18 5390 0754 7034")
    assert not checks.creditor_reference_is_valid("RF19539007547034")


def test_qr_iban_is_told_by_its_institution_id() -> None:
    assert checks.is_qr_iban("CH44 3199 9123 0008 8901 2")
    assert not checks.is_qr_iban("CH93 0076 2011 6238 5295 7")


@pytest.mark.parametrize(
    ("reference", "kind"),
    [
        (None, "none"),
        ("RF18539007547034", "scor"),
        ("210000000003139471430009017", "qrr"),
        ("X1", "other"),
    ],
)
def test_reference_kind(reference: str | None, kind: str) -> None:
    assert checks.reference_kind(reference) == kind
