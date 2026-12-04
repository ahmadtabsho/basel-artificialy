"""Fix misread `issued_on` dates using vendor fixed monthly billing-day history in `elsinore.sqlite`."""

from __future__ import annotations

import re
import sqlite3
from datetime import date
from pathlib import Path

from src.checks import compact, normalize_uid
from utils.models import InvoiceExtraction

_MONTHS = [
    "jan january januar janvier gennaio janeiro enero",
    "feb february februar février fevrier febbraio fevereiro",
    "mar march märz maerz mars marzo março",
    "apr april avril aprile abril",
    "may mai maggio maio mayo",
    "jun june juni juin giugno junho",
    "jul july juli juillet luglio julho",
    "aug august août aout agosto",
    "sep sept september septembre settembre setembro",
    "oct october oktober octobre ottobre outubro",
    "nov november novembre novembro",
    "dec december dezember décembre decembre dicembre dezembro",
]
_MONTH_MAP = {name: idx + 1 for idx, names in enumerate(_MONTHS) for name in names.split()}
_MAX_DISTANCE_DAYS = 62


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def dates_in_text(text: str) -> set[date]:
    """Parse dates written as DD.MM.YYYY, DD/MM/YY, DD-MM-YYYY, YYYY-MM-DD, or '21 April 2026'."""
    found: set[date | None] = set()
    for d, m, y in re.findall(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", text):
        yr = int(y) + (2000 if int(y) < 100 else 0)
        if 2023 <= yr <= 2027:
            found.add(_safe_date(yr, int(m), int(d)))
    for y, m, d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
        found.add(_safe_date(int(y), int(m), int(d)))
    for d, name, y in re.findall(r"\b(\d{1,2})\.?\s+([^\W\d_]+)\.?\s+(20\d\d)\b", text):
        if (m_num := _MONTH_MAP.get(name.lower())) is not None:
            found.add(_safe_date(int(y), m_num, int(d)))
    found.discard(None)
    return found  # type: ignore[return-value]


class VendorBillingDayFixer:
    """Identifies the 48 vendors who always bill on one fixed day of the month."""

    def __init__(self, db_path: Path) -> None:
        self.fixed_day_by_uid: dict[str, int] = {}
        self.fixed_day_by_iban: dict[str, int] = {}
        if not db_path.exists():
            return
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            vendors = [dict(r) for r in conn.execute("SELECT * FROM vendors").fetchall()]
            paid = [dict(r) for r in conn.execute("SELECT * FROM paid_invoices").fetchall()]
        finally:
            conn.close()

        by_vk: dict[int, list[int]] = {}
        for p in paid:
            by_vk.setdefault(p["vendor_key"], []).append(date.fromisoformat(p["issued_on"]).day)

        for v in vendors:
            days = by_vk.get(v["vendor_key"], [])
            if len(days) >= 3 and len(set(days)) == 1:
                day = days[0]
                if v["uid"]:
                    self.fixed_day_by_uid[normalize_uid(v["uid"])] = day
                if v["iban"]:
                    self.fixed_day_by_iban[compact(v["iban"])] = day

    def fix(self, ext: InvoiceExtraction, text: str) -> InvoiceExtraction:
        """If vendor always bills on day D and exactly one printed date within 62 days has day D, use it."""
        day = self.fixed_day_by_uid.get(normalize_uid(ext.issuer.uid)) or self.fixed_day_by_iban.get(
            compact(ext.payment.iban)
        )
        if day is None or ext.issued_on is None or ext.issued_on.day == day:
            return ext
        near = [
            d
            for d in dates_in_text(text)
            if d.day == day and abs((d - ext.issued_on).days) <= _MAX_DISTANCE_DAYS
        ]
        if len(near) != 1:
            return ext
        updated = ext.model_copy(deep=True)
        updated.issued_on = near[0]
        return updated
