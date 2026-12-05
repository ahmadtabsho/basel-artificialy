"""Deterministic checksums, candidate scanners, number grounding, and 1-char copy repair."""

from __future__ import annotations

import re
from utils.constants import UID_VAT_SUFFIX

RECIPIENT_UID = "CHE-030.006.295"

_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)
_QRR_TABLE = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)
_QR_IID_RANGE = range(30000, 32000)

_IBAN_CANDIDATE = re.compile(r"\b[A-Z]{2}[0-9Oo]{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_QRR_CANDIDATE = re.compile(r"\b\d{2}(?:[ ]?\d){25}\b")
_UID_CANDIDATE = re.compile(
    r"\bCHE[-.\s–]*([0-9OoSsLlIi]{3})[-.\s]*([0-9OoSsLlIi]{3})[-.\s]*([0-9OoSsLlIi]{3})", re.I
)
_NUMBER_RE = re.compile(
    r"\d{1,3}(?:['’.,\u00a0\u202f ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
)


def compact(value: str | None) -> str:
    """Return value without whitespace, upper-cased."""
    return "".join((value or "").split()).upper()


def normalize_uid(uid: str | None) -> str:
    """Normalize a UID: single spaces, strip trailing MWST/TVA/IVA/VAT, upper-case."""
    return UID_VAT_SUFFIX.sub("", " ".join((uid or "").split())).upper()


def clean_che_digits(group: str) -> str:
    return (
        group.replace("O", "0")
        .replace("o", "0")
        .replace("S", "5")
        .replace("s", "5")
        .replace("L", "1")
        .replace("l", "1")
        .replace("I", "1")
        .replace("i", "1")
    )


def _mod97(text: str) -> int:
    return int("".join(str(int(ch, 36)) for ch in text)) % 97


def iban_is_valid(iban: str | None) -> bool:
    """Validate IBAN ISO 13616 mod-97 check digits (excluding RF creditor references)."""
    value = compact(iban)
    if (
        len(value) < 15
        or value.startswith("RF")
        or not value.isalnum()
        or not value[:2].isalpha()
        or not value[2:4].isdigit()
    ):
        return False
    return _mod97(value[4:] + value[:4]) == 1


def is_qr_iban(iban: str | None) -> bool:
    """Return True if CH/LI IBAN has a QR-IID in 30000..31999."""
    value = compact(iban)
    return value[:2] in {"CH", "LI"} and value[4:9].isdigit() and int(value[4:9]) in _QR_IID_RANGE


def uid_is_valid(uid: str | None) -> bool:
    """Validate Swiss UID (CHE-123.456.789) modulo-11 check digit."""
    value = normalize_uid(uid)
    if not value.startswith("CHE"):
        return False
    digits = [int(ch) for ch in value if ch.isdigit()]
    if len(digits) != 9:
        return False
    check = 11 - sum(w * d for w, d in zip(_UID_WEIGHTS, digits[:8], strict=True)) % 11
    check = 0 if check == 11 else check
    return check != 10 and check == digits[8]


def qr_reference_is_valid(reference: str | None) -> bool:
    """Validate 27-digit Swiss QR reference recursive modulo-10 check digit."""
    value = compact(reference)
    if len(value) != 27 or not value.isdigit():
        return False
    carry = 0
    for ch in value[:-1]:
        carry = _QRR_TABLE[(carry + int(ch)) % 10]
    return (10 - carry) % 10 == int(value[-1])


def creditor_reference_is_valid(reference: str | None) -> bool:
    """Validate ISO 11649 RF creditor reference modulo-97 check."""
    value = compact(reference)
    if not value.startswith("RF") or len(value) < 5 or not value.isalnum():
        return False
    return _mod97(value[4:] + value[:4]) == 1


def reference_kind(reference: str | None) -> str:
    """Return 'none', 'qrr', 'scor', or 'other'."""
    if not reference:
        return "none"
    val = compact(reference)
    if len(val) == 27 and val.isdigit():
        return "qrr"
    if val.startswith("RF") and len(val) >= 5 and val[2:4].isdigit() and val.isalnum():
        return "scor"
    return "other"


def valid_ibans_in(text: str) -> list[str]:
    """Return all valid mod-97 IBANs printed in text, compacted, in order."""
    found: list[str] = []
    for match in _IBAN_CANDIDATE.finditer(text.upper()):
        cand = compact(match.group())
        cand = cand[:2] + cand[2:4].replace("O", "0") + cand[4:]
        if cand.startswith(("IE", "NL")) and len(cand) >= 8:
            bank = cand[4:8].replace("0", "O").replace("1", "I").replace("5", "S").replace("8", "B")
            cand = cand[:4] + bank + cand[8:]
        for end in range(len(cand), 14, -1):
            prefix = cand[:end]
            if iban_is_valid(prefix):
                if prefix not in found:
                    found.append(prefix)
                break
    return found


def valid_qr_references_in(text: str) -> list[str]:
    """Return all valid 27-digit QR references printed in text."""
    found: list[str] = []
    for match in _QRR_CANDIDATE.finditer(text):
        cand = compact(match.group())
        if qr_reference_is_valid(cand) and cand not in found:
            found.append(cand)
    return found


def printed_vendor_uids_in(text: str) -> list[str]:
    """Return all Swiss CHE UIDs printed in text except Elsinore's, keeping invalid-checksum frauds too."""
    found: list[str] = []
    for match in _UID_CANDIDATE.finditer(text):
        g1, g2, g3 = (clean_che_digits(g) for g in match.groups())
        if not (g1.isdigit() and g2.isdigit() and g3.isdigit()):
            continue
        uid = f"CHE-{g1}.{g2}.{g3}"
        if uid != RECIPIENT_UID and uid not in found:
            found.append(uid)
    return found


def repair_copied_value(value: str | None, valid_candidates: list[str], is_valid) -> str | None:
    """Mend a 1-char miscopied or prefix-truncated value using printed valid candidates."""
    if not value or is_valid(value):
        return value
    target = compact(value)
    close = [
        cand
        for cand in valid_candidates
        if cand.startswith(target)
        or target.startswith(cand)
        or (len(cand) == len(target) and sum(a != b for a, b in zip(cand, target)) == 1)
    ]
    return close[0] if len(close) == 1 else value


_LEADING_ONE_OCR_RE = re.compile(r"(?<![A-Za-z0-9])[lI|](?=['’]\d{3}\b)")


def normalize_ocr_thousands(text: str) -> str:
    """Fix OCR reading leading digit `1` before Swiss apostrophe as `l` (e.g. `l'356.10` -> `1'356.10`)."""
    return _LEADING_ONE_OCR_RE.sub("1", text)


def _parse_num_token(raw_tok: str) -> set[float]:
    s = (
        raw_tok.replace("’", "'")
        .replace("\u00a0", "")
        .replace("\u202f", "")
        .replace(" ", "")
        .replace("'", "")
    )
    out: set[float] = set()
    cands: set[str] = set()
    if "," in s and "." in s:
        last_comma = s.rfind(",") > s.rfind(".")
        cands.add(s.replace(".", "").replace(",", ".") if last_comma else s.replace(",", ""))
    elif "," in s:
        head, tail = s.rsplit(",", 1)
        if len(tail) in (1, 2):
            cands.add(head.replace(",", "") + "." + tail)
        cands.add(s.replace(",", ""))
    elif "." in s:
        head, tail = s.rsplit(".", 1)
        if len(tail) == 3:
            cands.add(s.replace(".", ""))
        cands.add(head.replace(".", "") + "." + tail)
    else:
        cands.add(s)
    for c in cands:
        try:
            out.add(round(float(c), 2))
        except ValueError:
            pass
    return out


def numbers_in(text: str) -> set[float]:
    """Return every numeric amount printed in text across European/Swiss/English notations."""
    text = normalize_ocr_thousands(text)
    out: set[float] = set()
    for m in _NUMBER_RE.finditer(text):
        tok = m.group(0)
        out.update(_parse_num_token(tok))
        if any(ws in tok for ws in (" ", "\u00a0", "\u202f")):
            for part in tok.split():
                out.update(_parse_num_token(part))
    for m in re.finditer(r"(\d[\d'’.\u00a0\u202f ]*)[.,][-–—]", text):
        for part in [m.group(1), *m.group(1).split()]:
            raw_int = re.sub(r"[\s'’.\u00a0\u202f]", "", part)
            if raw_int.isdigit():
                out.add(float(raw_int))
    return out
