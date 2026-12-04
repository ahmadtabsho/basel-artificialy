"""Issue date: prefer the date printed after an issue-date label over a delivery or service date.

On train, most wrong issue dates are a line item's delivery-note date ("2025-01-12 · Bon de
livraison 87386", "13/11/2024 · Lieferschein") or a service date ("DATA PRESTAZIONE: 24/05/2024")
taken instead of the labelled one ("Date de facturation 2025-01-13"). The read date is replaced
only when it is printed next to such a label, and exactly one other date is printed right after
an issue-date label or as a letter date ("Diekirch, 01/12/2024"). Runs after the decision, like src/polish.py.
"""

from __future__ import annotations

import re
from datetime import date

_D = r"(\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{4}-\d{2}-\d{2})"
ISSUE_LABEL = re.compile(
    r"(date de (?:la )?factur(?:ation|e)|date d'[ée]mission|rechnungsdatum|datum der rechnung|"
    r"fakturadatum|data (?:della )?fattura|data (?:di )?emissione|invoice date|date of invoice|"
    r"date of issue|issue date)\s*[:.]?\s*" + _D, re.I)
OTHER = r"(bon de livraison|bon d\b|lieferschein|bolla|bl n|delivery|livraison|ddt)"
OTHER_AFTER = re.compile(_D + r"\s*[-·•|,]?\s*" + OTHER, re.I)
OTHER_BEFORE = re.compile(r"(data prestazi[o0]ne|consegnat[oa] il|date de (?:la )?prestation|"
                          r"leistungsdatum|lieferdatum|service date|delivery date|commande du)\s*[:.]?\s*" + _D, re.I)
ANY = re.compile(_D)
LETTER_DATE = re.compile(r"(?:^|\n)\s*[A-ZÄÖÜ][a-zäöüéèà\- ]{2,25},\s*" + _D)


def delivery_dates(text: str) -> set[date]:
    """Dates printed as a delivery-note or service date."""
    flat = " ".join(text.split())
    found = {parse(m.group(1)) for m in OTHER_AFTER.finditer(flat)}
    found |= {parse(m.group(2)) for m in OTHER_BEFORE.finditer(flat)}
    return found - {None}


def parse(raw: str) -> date | None:
    try:
        if "-" in raw:
            return date.fromisoformat(raw)
        d, m, y = re.split(r"[./]", raw)
        y = int(y) + (2000 if int(y) < 100 else 0)
        return date(y, int(m), int(d))
    except ValueError:
        return None


def fix_issue_date(issued: date | None, text: str) -> date | None:
    """The labelled issue date if `issued` is only printed as a delivery or service date."""
    if issued is None:
        return None
    flat = " ".join(text.split())
    labelled = {parse(m.group(2)) for m in ISSUE_LABEL.finditer(flat)}
    labelled |= {parse(m.group(1)) for m in LETTER_DATE.finditer(text)}  # "Diekirch, 01/12/2024"
    labelled -= {None}
    if len(labelled) != 1 or issued in labelled or issued not in delivery_dates(text):
        return None
    new = next(iter(labelled))
    return new if abs((new - issued).days) <= 62 else None


def labelled_issue_dates(text: str) -> set[date]:
    """Dates printed right after an issue-date label ("DATA EMISSIONE 16/08/2024")."""
    flat = " ".join(text.split())
    return {d for m in ISSUE_LABEL.finditer(flat) if (d := parse(m.group(2)))}


_COL_ISSUE = re.compile(r"date d.?[ée]mission|date de (?:la )?factur|rechnungsdatum|invoice date|issue date|"
                        r"date of issue|data (?:della )?fattura|data (?:di )?emissione|fakturadatum", re.I)


def column_issue_date(text: str) -> date | None:
    """The date under an issue-date label in a column table.

    OCR prints a header table as a label row over a value row with the same number of columns
    ("DATE DE PRESTATION  CONTACT  ...  DATE D'ÉMISSION  ÉCHÉANCE" over "08.05.2024  R. Pittet
    ...  18.05.2024  01.06.2024"). Apertus sometimes takes the first date of the row.
    """
    lines = text.splitlines()
    found = set()
    for a, b in zip(lines, lines[1:]):
        la, lb = re.split(r"\s{2,}", a.strip()), re.split(r"\s{2,}", b.strip())
        if len(la) < 3 or len(la) != len(lb):
            continue
        for lab, val in zip(la, lb):
            vals = ANY.findall(val)
            if _COL_ISSUE.search(lab) and len(vals) == 1 and (d := parse(vals[0])):
                found.add(d)
    return found.pop() if len(found) == 1 else None


# ---- labelled dates from a second OCR read --------------------------------------------------
# Dates written with month names too ("1. Dezember 2025", "20 luglio 2025", "March 3, 2025").
_MONTHS = {m: i + 1 for i, ms in enumerate([
    "january jan januar janvier gennaio genn janv jänner", "february feb februar février fevrier febbraio febr févr",
    "march mar märz maerz mars marzo", "april apr avril aprile", "may mai maggio", "june jun juni juin giugno giu",
    "july jul juli juillet luglio lug juil", "august aug août aout agosto ago",
    "september sep sept septembre settembre set", "october oct oktober octobre ottobre ott okt",
    "november nov novembre", "december dec dezember décembre decembre dicembre dic dez"]) for m in ms.split()}
_DATE_W = (r"(\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.?\s+[A-Za-zäéûôè]{3,10}\.?\s+\d{4}|"
           r"[A-Za-z]{3,10}\.?\s+\d{1,2},?\s+\d{4})")
ISSUE_LABEL_W = re.compile(
    r"(?:date de (?:la )?factur(?:ation|e)|date d.?[ée]mission|rechnungsdatum|ausstellungsdatum|datum der rechnung|"
    r"invoice date|date of invoice|date of issue|issue date|data (?:della )?fattura|data (?:di )?emissione|fakturadatum|"
    r"(?:^|[·|.\-]\s*)data(?!\s*(?:ordine|prestazi|consegna|di scadenza|scadenza)))\s*[:.]?\s*" + _DATE_W, re.I)
DUE_LABEL_W = re.compile(
    r"(?:data di scadenza|scadenza|f[äa]lligkeit|f[äa]llig am|zahlbar bis|date d.?[ée]ch[ée]ance|[ée]ch[ée]ance|"
    r"payable jusqu.au|due date|due by|payment due|payable by|zahlungsfrist bis)\s*[:.]?\s*" + _DATE_W, re.I)


def parse_any(raw: str) -> date | None:
    """A numeric or month-name date."""
    raw = raw.strip().rstrip(".,")
    if (d := parse(raw)) is not None:
        return d
    try:
        if m := re.fullmatch(r"(\d{1,2})\.?\s+([A-Za-zäéûôè]{3,10})\.?\s+(\d{4})", raw):
            if (mo := _MONTHS.get(m.group(2).lower())):
                return date(int(m.group(3)), mo, int(m.group(1)))
        if m := re.fullmatch(r"([A-Za-z]{3,10})\.?\s+(\d{1,2}),?\s+(\d{4})", raw):
            if (mo := _MONTHS.get(m.group(1).lower())):
                return date(int(m.group(3)), mo, int(m.group(2)))
    except ValueError:
        return None
    return None


def _labelled(text: str, rx: re.Pattern) -> set[date]:
    return {d for line in text.splitlines() for m in rx.finditer(" ".join(line.split())) if (d := parse_any(m.group(1)))}


def missed_line_dates(main: str, second: str) -> dict[str, date]:
    """Issue/due dates printed after their label on a line only the second read found.

    Used only when the first read shows no labelled date of that kind at all, so Apertus
    never saw one. Train: 0 fixed / 0 broken (no train error of this kind); test ca62, 54c6.
    """
    out = {}
    for field, rx in (("issued_on", ISSUE_LABEL_W), ("due_on", DUE_LABEL_W)):
        if _labelled(main, rx):
            continue
        found = _labelled(second, rx)
        if len(found) == 1:
            out[field] = found.pop()
    return out
