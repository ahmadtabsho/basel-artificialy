"""Deterministic checks of single values: check digits and the ways a value is written.

None of these change what an invoice prints; they only say whether a value is valid.
"""

import re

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


_IBAN_CANDIDATE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_QRR_CANDIDATE = re.compile(r"\b\d{2}(?:[ ]?\d){25}\b")


def valid_ibans_in(text: str) -> list[str]:
    """Every IBAN printed in a text that passes its check digits, compacted, in order."""
    found: list[str] = []
    for match in _IBAN_CANDIDATE.finditer(text.upper()):
        candidate = compact(match.group())
        # A match may run into the next word: try the longest valid prefix.
        for end in range(len(candidate), 14, -1):
            if iban_is_valid(candidate[:end]):
                if candidate[:end] not in found:
                    found.append(candidate[:end])
                break
    return found


def valid_qr_references_in(text: str) -> list[str]:
    """Every 27-digit QR reference printed in a text that passes its check digit."""
    found: list[str] = []
    for match in _QRR_CANDIDATE.finditer(text):
        candidate = compact(match.group())
        if qr_reference_is_valid(candidate) and candidate not in found:
            found.append(candidate)
    return found


_UID_CANDIDATE = re.compile(r"CHE[-\s]?\d{3}[.\s]?\d{3}[.\s]?\d{3}")
# The recipient's own UID, printed on some invoices as the customer's VAT number.
RECIPIENT_UID = "CHE-030.006.295"


def valid_vendor_uids_in(text: str) -> list[str]:
    """Every valid Swiss UID printed in a text, but the recipient's, as CHE-123.456.789."""
    found: list[str] = []
    for match in _UID_CANDIDATE.finditer(text.upper()):
        digits = "".join(character for character in match.group() if character.isdigit())
        uid = f"CHE-{digits[:3]}.{digits[3:6]}.{digits[6:]}"
        if uid_is_valid(uid) and uid != RECIPIENT_UID and uid not in found:
            found.append(uid)
    return found


def repair_copied_value(value: str | None, valid_candidates: list[str], is_valid) -> str | None:
    """Mend a value the model miscopied from the text, never one the invoice misprints.

    A value that passes its check is kept. One that fails is replaced only when exactly one valid
    value printed in the text is close to it (it starts with the value, or differs by one
    character), which is what a dropped or misread character looks like.
    """
    if not value or is_valid(value):
        return value
    target = compact(value)
    close = [
        candidate
        for candidate in valid_candidates
        if candidate.startswith(target)
        or (len(candidate) == len(target) and sum(a != b for a, b in zip(candidate, target)) == 1)
    ]
    return close[0] if len(close) == 1 else value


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
