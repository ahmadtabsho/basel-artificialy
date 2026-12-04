"""Read-only access to the company records: vendors, blacklist, paid invoices."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .checks import compact, normalize_uid
from .config import DATABASE_PATH


@dataclass(frozen=True)
class Vendor:
    """A vendor of the master data; any field but the UID may be unknown (None)."""

    vendor_key: int
    uid: str
    name: str | None
    iban: str | None
    street: str | None
    house_number: str | None
    zip: str | None
    city: str | None
    country: str | None


@dataclass(frozen=True)
class PaidInvoice:
    invoice_number: str
    issued_on: str
    total: float
    currency: str
    paid_on: str


@dataclass(frozen=True)
class BlacklistEntry:
    name: str
    uid: str
    iban: str
    reason: str


class CompanyDatabase:
    """The dump of the company database, opened read-only and loaded once into memory."""

    def __init__(self, path: Path = DATABASE_PATH) -> None:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            vendors = [
                Vendor(*row)
                for row in connection.execute(
                    "SELECT vendor_key, uid, name, iban, street, house_number, zip, city, country "
                    "FROM vendors"
                )
            ]
            self.blacklist = [
                BlacklistEntry(*row)
                for row in connection.execute("SELECT name, uid, iban, reason FROM blacklist")
            ]
            paid_rows = connection.execute(
                "SELECT vendor_key, invoice_number, issued_on, total, currency, paid_on "
                "FROM paid_invoices ORDER BY vendor_key, issued_on, invoice_number"
            ).fetchall()
        finally:
            connection.close()

        self._vendor_by_uid = {normalize_uid(vendor.uid): vendor for vendor in vendors}
        self._paid_by_vendor: dict[int, list[PaidInvoice]] = {}
        for vendor_key, *fields in paid_rows:
            self._paid_by_vendor.setdefault(vendor_key, []).append(PaidInvoice(*fields))

    def vendor(self, uid: str | None) -> Vendor | None:
        return self._vendor_by_uid.get(normalize_uid(uid))

    def paid_invoices(self, vendor: Vendor | None) -> list[PaidInvoice]:
        return self._paid_by_vendor.get(vendor.vendor_key, []) if vendor else []

    def blacklist_hits(
        self, name: str | None, uid: str | None, iban: str | None
    ) -> list[BlacklistEntry]:
        """The blacklist entries that share the name, the UID or the IBAN of an invoice."""
        name_key = " ".join((name or "").lower().split())
        uid_key, iban_key = normalize_uid(uid), compact(iban)
        return [
            entry
            for entry in self.blacklist
            if (name_key and " ".join(entry.name.lower().split()) == name_key)
            or (uid_key and normalize_uid(entry.uid) == uid_key)
            or (iban_key and compact(entry.iban) == iban_key)
        ]
