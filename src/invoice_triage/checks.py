"""Deterministic checks of single values: check digits and the ways a value is written.

None of these change what an invoice prints; they only say whether a value is valid.
"""

from utils.constants import UID_VAT_SUFFIX

# Swiss UID check digit: weights of the first eight digits, modulo 11.
_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)
# Swiss QR reference: recursive modulo 10 table.
_QRR_TABLE = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)
# A QR-IBAN carries an institution id (IID) between these bounds.
_QR_IID_RANGE = range(30000, 32000)


def compact(value: str | None) -> str:
    """The value without any whitespace, upper-cased; empty for None."""
    return "".join((value or "").split()).upper()


def normalize_uid(uid: str | None) -> str:
    """A UID written one way: single spaces, no trailing tax name (MWST, TVA, IVA, VAT)."""
    return UID_VAT_SUFFIX.sub("", " ".join((uid or "").split())).upper()


def _mod97(text: str) -> int:
    return int("".join(str(int(character, 36)) for character in text)) % 97


def iban_is_valid(iban: str | None) -> bool:
    """Whether an IBAN passes its ISO 13616 mod-97 check."""
    value = compact(iban)
    if len(value) < 15 or not value.isalnum() or not value[:2].isalpha():
        return False
    return _mod97(value[4:] + value[:4]) == 1


def is_qr_iban(iban: str | None) -> bool:
    """Whether a Swiss/Liechtenstein IBAN is a QR-IBAN, which must carry a QR reference."""
    value = compact(iban)
    return value[:2] in {"CH", "LI"} and value[4:9].isdigit() and int(value[4:9]) in _QR_IID_RANGE


def uid_is_valid(uid: str | None) -> bool:
    """Whether a Swiss UID (CHE-123.456.789) passes its mod-11 check digit."""
    value = normalize_uid(uid)
    if not value.startswith("CHE"):
        return False
    digits = [int(character) for character in value if character.isdigit()]
    if len(digits) != 9:
        return False
    check = 11 - sum(w * d for w, d in zip(_UID_WEIGHTS, digits[:8], strict=True)) % 11
    check = 0 if check == 11 else check
    return check != 10 and check == digits[8]


def qr_reference_is_valid(reference: str | None) -> bool:
    """Whether a 27-digit Swiss QR reference passes its recursive mod-10 check digit."""
    value = compact(reference)
    if len(value) != 27 or not value.isdigit():
        return False
    carry = 0
    for character in value[:-1]:
        carry = _QRR_TABLE[(carry + int(character)) % 10]
    return (10 - carry) % 10 == int(value[-1])


def creditor_reference_is_valid(reference: str | None) -> bool:
    """Whether an ISO 11649 creditor reference (RF…) passes its mod-97 check."""
    value = compact(reference)
    if not value.startswith("RF") or len(value) < 5 or not value.isalnum():
        return False
    return _mod97(value[4:] + value[:4]) == 1


def reference_kind(reference: str | None) -> str:
    """`none`, `qrr`, `scor` or `other`: which kind of payment reference is printed."""
    value = compact(reference)
    if not value:
        return "none"
    if value.startswith("RF"):
        return "scor"
    if value.isdigit() and len(value) == 27:
        return "qrr"
    return "other"
