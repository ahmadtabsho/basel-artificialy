from __future__ import annotations

import html
import json
import logging
import re
import sqlite3
import unicodedata
from datetime import timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from src import checks
from src.document_reader import DocumentContent
from src.examples import ExampleIndex
from src.llm_cache import CachedApertusClient
from src.vendor_dates import VendorBillingDayFixer
from utils.models import InvoiceExtraction

logger = logging.getLogger(__name__)

PLAUSIBLE_YEARS = range(2023, 2028)
_INLINE_VAT_LINE_RE = re.compile(
    r"\b(?:VAT|MWST|TVA|IVA|USt|Imposta)\b[^\n]{0,55}?(\d[\d'’ .,\u00a0\u202f]*[.,]\d{2})\b",
    re.I,
)


def _extract_inline_vat_candidates(text: str, subtotal: float, total: float) -> list[float]:
    """Deterministically find printed VAT amounts on VAT/MWST/TVA/IVA lines when LLM omitted them."""
    found: list[float] = []
    for line in text.splitlines():
        if not re.search(r"\b(?:VAT|MWST|TVA|IVA|USt|Imposta)\b", line, re.I):
            continue
        for val in checks.numbers_in(line):
            if val <= 0.02:
                continue
            if abs(val - subtotal) <= 0.02 or abs(val - total) <= 0.02:
                continue
            # Plausible VAT on subtotal (0.5% to 25%)
            if 0.005 * subtotal <= val <= 0.25 * subtotal and val not in found:
                found.append(val)
    return found

_INV_WORD_RE = re.compile(
    r"^(?:VAT\s+Invoice|Invoice|Rechnung|Facture|Fattura|Faktura|Nr\.?|No\.?|N°|#)\s*",
    re.I,
)
_INV_PREFIX_OK = re.compile(r"^(?:INV|RE|RG|FA)[-/]", re.I)
_DATE_LIKE_NUM = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})$")
_OTHER_NUMBER_LABEL = re.compile(
    r"(?:deliver\w*|lieferung|lieferschein|livraison|consegna|ddt|bolla|customer|kunden|client\w*|"
    r"codice(?:\s+cliente)?|order|bestell\w*|auftrag|commande|ordine|periodo|period)\s*"
    r"(?:no\.?|nr\.?|n°|number|nummer|numéro)?[\s.:#]*$",
    re.I,
)
_TERMS_RE = re.compile(
    r"([0-9Oo]{1,3})\s*(?:-\s*)?(?:days?|Tage[n]?|jours?|giorni|gg\.?|Kalendertage[n]?)\b",
    re.I,
)
_TYPICAL_TERMS = {7, 10, 14, 15, 20, 21, 30, 45, 60, 90}

SYSTEM_PROMPT = """You read vendor invoices received by Elsinore Research AG (Austrasse 39, 4052 Basel), in German, French, Italian or English, and return their fields as one JSON object.

CRITICAL RULES:
- Copy every value EXACTLY as the invoice prints it. Never correct anything: if the total is wrong, return the wrong total; if a name or city has a typo (e.g. "Zürch", "Lugnao", "Mornad"), keep the printed typo.
- A field the invoice does not print (or that is blank / blacked out) is null. NEVER guess or compute a scored field!
- The issuer is the VENDOR who sends the invoice, NEVER Elsinore Research AG (the recipient). Ignore Elsinore's address and its customer VAT number (`CHE-030.006.295`).
- `number`: ONLY the invoice number (Rechnungsnummer, Facture n°, N. fattura, Invoice #, Document no.). NEVER include label words ("Invoice", "Facture", "Fattura", "Rechnung", "#"). NEVER return an order number (PO-..., ORD-...), delivery note (BL..., LS-..., DN...), customer code (`Codice cliente`, `Kundennummer`), or date as `number`; if no invoice number is printed, return null.
- `issuer.uid`: the vendor's Swiss company identifier (`CHE-` + 9 digits in three groups of three, without trailing MWST/TVA/IVA/VAT). Labelled UID, UID(CH), Swiss VAT No., Unternehmens-Nr., MWST-Nr., IDE, IDE suisse, IDI, IDI svizzero, IVA svizzera, Company UID or VAT No. NEVER return `CHE-030.006.295` (Elsinore's own UID), a BIC/SWIFT, an Italian P.IVA, a German USt-IdNr., or a phone number; if no vendor CHE number is printed, return null.
- Dates as YYYY-MM-DD (between 2023 and 2027; two-digit year 24 -> 2024).
  - `issued_on` is the invoice date (`Datum`, `Rechnungsdatum`, `Date`, `Date de facturation`, `Data fattura`, `DATA EMISSIONE`, `Invoice date`, `Date of issue`, OR the date next to the city in the letterhead such as `Basel, 15.12.2025` or `Morbio Inferiore, 21 April 2026`). It is NEVER the order date (`Auftragsdatum`, `ORDERED ON`, `Bestelldatum`, `Date de commande`, `Data ordine`), delivery date, or billing period (`Abrechnungsperiode`, `Periodo`). When OCR stacks a column of labels followed by values (e.g. `SCADENZA:` then `DATA FATTURA:` then `06.03.2026` then `05.04.2026`), pair them carefully by meaning (issue <= due unless clearly misprinted).
  - `due_on` is the due date (`Fällig`, `Fälligkeit`, `Zahlbar bis`, `Échéance`, `Scadenza`, `Due by`, `Due date`, `Pay by`, `Payment due`, `Pagabile entro il`). If ONLY payment terms in days are printed (e.g. `innert 30 Tagen`, `30 days net`, `60 giorni netto`, `sous 14 jours`, `a 14 giorni data fattura`), compute `due_on = issued_on + N days`.
- Amounts as plain JSON numbers with a dot decimal (`1'234.50` and `1.234,50` -> `1234.5`).
  - `subtotal`: the overall net total before VAT (`Zwischentotal`, `Total exkl. MWST`, `Total HT`, `Imponibile`, `Totale imponibile`, `Totale netto`, `Net total`, `SUBTOTAL`), NOT a single VAT-rate base in a multi-rate VAT table.
  - `total`: the gross total to pay (`Total`, `Total inkl. MWST`, `Gesamtbetrag`, `Rechnungsbetrag`, `Total TTC`, `Montant dû`, `Totale da pagare`, `Totale documento`, `Totale fattura`, `Amount due`, `Summe brutto`). NEVER add `subtotal + VAT` in your head! If the total label has no amount (blank or blacked out), `total` MUST be null; if it prints the subtotal without adding VAT, return that printed number.
- `currency`: "CHF" or "EUR" (`Fr.` and `SFr.` mean "CHF").
- `issuer.address`: `street` without house number, `house_number` as printed, `zip`, `city`, and `country` as ISO alpha-2 (`CH`, `DE`, `FR`, `IT`, `AT`, `LI`, `LU`, `BE`, `NL`, `PT`, `ES`, `IE`, `GR`).
- `payment.iban`: the IBAN to pay to, or null if absent. `payment.reference`: ONLY a 27-digit Swiss QR reference or an `RF...` ISO creditor reference (joining wrapped lines if split); otherwise null.
- `extras.vat_lines`: each line of the VAT summary (`rate_percent`, `base`, `amount`) as printed. `extras.vat_total`: total VAT amount printed (or null if not printed separately).
- Decoded QR blocks are machine-read and exact: use them for IBAN, reference, and UTF-8 accents when OCR is noisy, while keeping what the invoice prints if they differ.
"""

VERIFY_AMOUNTS_PROMPT = """You check the amounts read off an invoice. OCR may have split tables or shuffled columns. Find each amount by its label and copy it EXACTLY as printed:
- `subtotal`: overall net total before VAT (`Netto`, `Total exkl. MWST`, `Zwischentotal`, `Total HT`, `Imponibile`, `Totale netto`, `Subtotal`, `Net total`). Not a single VAT-rate base in a multi-rate table. null if not printed.
- `vat_lines`: each line of the VAT summary (`rate_percent`, `base`, `amount`), as printed.
- `vat_total`: total VAT amount printed (`MWST`, `TVA`, `IVA`, `USt`, `VAT`). With one VAT line, its amount; null if no VAT amount is printed.
- `total`: gross amount due including VAT (`Total`, `Gesamtbetrag`, `Rechnungsbetrag`, `Total TTC`, `Montant dû`, `Totale`, `Amount due`, `Summe brutto`). null if missing, blank, or blacked out.
NEVER compute or correct any amount: an invoice whose amounts do not add up MUST be returned as printed."""


class VatLine(BaseModel):
    rate_percent: float | None = None
    base: float | None = None
    amount: float | None = None


class ExtractionExtras(BaseModel):
    vat_lines: list[VatLine] = Field(default_factory=list)
    vat_total: float | None = None


class InvoiceAnalysis(BaseModel):
    extraction: InvoiceExtraction
    extras: ExtractionExtras = Field(default_factory=ExtractionExtras)
    multi_rate: bool = False
    verified_vats: list[float] = Field(default_factory=list)


class ExtractionAnswer(BaseModel):
    extraction: InvoiceExtraction
    extras: ExtractionExtras


class AmountsAnswer(BaseModel):
    subtotal: float | None
    vat_lines: list[VatLine]
    vat_total: float | None
    total: float | None


def _ascii_compact(s: str | None) -> str:
    if not s:
        return ""
    s_norm = s.replace("ß", "ss").replace("ẞ", "ss")
    nfkd = unicodedata.normalize("NFKD", s_norm)
    ascii_only = "".join(c for c in nfkd if c.isalnum() and not unicodedata.combining(c))
    return ascii_only.lower()


def build_db_accent_lookup(db_path: Path) -> dict[str, str]:
    lookup: dict[str, str] = {}
    if not db_path.exists():
        return lookup
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        for r in conn.execute("SELECT name, street, city FROM vendors").fetchall():
            for col in ("name", "street", "city"):
                val = r[col]
                if val and any(ord(c) > 127 for c in val):
                    lookup[_ascii_compact(val)] = val
        for r in conn.execute("SELECT name FROM blacklist").fetchall():
            val = r["name"]
            if val and any(ord(c) > 127 for c in val):
                lookup[_ascii_compact(val)] = val
    finally:
        conn.close()
    return lookup


def _terms_days(text: str) -> int | None:
    for m in _TERMS_RE.finditer(text):
        raw = m.group(1).replace("O", "0").replace("o", "0")
        if raw.isdigit() and int(raw) in _TYPICAL_TERMS:
            return int(raw)
    return None


_INV_HEADER_COL_RE = re.compile(
    r"\b(?:invoice|rechnung\w*|facture|fattura|faktura|beleg\w*|document\w*)\b",
    re.I,
)


def _after_other_label(before: str) -> bool:
    raw_lines = before.split("\n")
    on_new_line = len(raw_lines) >= 2 and not raw_lines[-1].strip()
    lines = [x.strip() for x in raw_lines if x.strip()]
    if not lines:
        return False
    # If `val` sits at the start of a new row under a horizontal multi-column table header
    # that ALSO has an Invoice/Facture/Rechnung column (e.g. `Numéro de facture ... Code client\n0042/2024`),
    # do NOT mistake the rightmost column header (`Code client`) for `val`'s label!
    if on_new_line and _INV_HEADER_COL_RE.search(lines[-1]):
        return False
    stacked = len(lines) >= 3 and not any(re.search(r"\d", x) for x in lines[-3:])
    tail = re.sub(r"\s+", " ", " ".join(lines[-2:]))[-45:]
    return not stacked and bool(_OTHER_NUMBER_LABEL.search(tail))


def _clean_invoice_number(number: str | None, text: str, qr_msg: str) -> str | None:
    if not number:
        return None
    val = html.unescape(number).strip()
    if not val:
        return None
    # Remove leading scan watermarks or glued labels ("FACTURE0020/2024", "DA R RADRA 00050")
    val = _INV_WORD_RE.sub("", val.split()[-1]).strip()
    if not val or not any(c.isdigit() for c in val):
        return None
    if _DATE_LIKE_NUM.match(val):
        return None
    if checks.reference_kind(val) in ("qrr", "scor"):
        return None
    if not val[0].isdigit() and not _INV_PREFIX_OK.match(val):
        return None
    # Grounding: must actually appear in the invoice text or QR message
    shown = _ascii_compact(text + " " + qr_msg)
    if _ascii_compact(val) not in shown:
        return None
    # Reject if it ONLY appears right after a customer/order/delivery label
    hits = [text[max(0, m.start() - 200) : m.start()] for m in re.finditer(re.escape(val), text)]
    if hits and all(_after_other_label(h) for h in hits):
        return None
    return val


def _qr_amount_float(doc: DocumentContent) -> float | None:
    raw = (doc.swiss_qr.amount if doc.swiss_qr else None) or (
        doc.epc_qr.amount if doc.epc_qr else None
    )
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def _qr_iban_str(doc: DocumentContent) -> str | None:
    return (doc.swiss_qr.iban if doc.swiss_qr else None) or (
        doc.epc_qr.iban if doc.epc_qr else None
    )


def _qr_ref_str(doc: DocumentContent) -> str | None:
    return (doc.swiss_qr.reference if doc.swiss_qr else None) or (
        doc.epc_qr.reference if doc.epc_qr else None
    )


def _qr_msg_str(doc: DocumentContent) -> str:
    parts = []
    if doc.swiss_qr and doc.swiss_qr.additional_info:
        parts.append(doc.swiss_qr.additional_info)
    if doc.epc_qr and doc.epc_qr.remittance_text:
        parts.append(doc.epc_qr.remittance_text)
    return " ".join(parts)


def _iban_is_printed(iban: str, text: str, doc: DocumentContent) -> bool:
    qr_ib = _qr_iban_str(doc)
    if qr_ib and checks.compact(qr_ib) == checks.compact(iban):
        return True
    digits = "".join(c for c in checks.compact(iban)[2:] if c.isdigit())
    text_digits = "".join(c for c in checks.clean_che_digits(text) if c.isdigit())
    return len(digits) >= 10 and digits in text_digits


def _uid_is_printed(uid: str, text: str) -> bool:
    norm = checks.normalize_uid(uid)
    digits = "".join(c for c in norm if c.isdigit())
    text_digits = "".join(c for c in checks.clean_che_digits(text) if c.isdigit())
    return (
        norm.startswith("CHE")
        and len(digits) == 9
        and norm != checks.RECIPIENT_UID
        and digits in text_digits
    )


def _repair_and_ground(
    ext: InvoiceExtraction,
    doc: DocumentContent,
    full_text: str,
    accent_lookup: dict[str, str],
    date_fixer: VendorBillingDayFixer | None,
) -> InvoiceExtraction:
    ext = ext.model_copy(deep=True)
    if ext.issuer.name:
        ext.issuer.name = html.unescape(ext.issuer.name).strip()

    # 1. Invoice number cleanup & grounding
    ext.number = _clean_invoice_number(ext.number, full_text, _qr_msg_str(doc))

    # 2. Vendor UID repair & grounding (preserve printed invalid-checksum frauds!)
    printed_uids = checks.printed_vendor_uids_in(full_text)
    if ext.issuer.uid:
        m = re.search(
            r"CHE[-.\s–]*([0-9OoSsLlIi]{3})[-.\s]*([0-9OoSsLlIi]{3})[-.\s]*([0-9OoSsLlIi]{3})",
            ext.issuer.uid,
            re.I,
        )
        if m:
            g1, g2, g3 = (checks.clean_che_digits(g) for g in m.groups())
            ext.issuer.uid = f"CHE-{g1}.{g2}.{g3}"
    if not ext.issuer.uid or not _uid_is_printed(ext.issuer.uid, full_text):
        valid_uids = [u for u in printed_uids if checks.uid_is_valid(u)]
        ext.issuer.uid = valid_uids[0] if len(valid_uids) == 1 else None

    # 3. IBAN 1-char copy repair & grounding
    valid_ibans = checks.valid_ibans_in(full_text)
    qr_ib = _qr_iban_str(doc)
    if qr_ib and checks.iban_is_valid(qr_ib):
        valid_ibans = list(dict.fromkeys([*valid_ibans, checks.compact(qr_ib)]))
    iban = ext.payment.iban
    if iban:
        iban_c = checks.compact(iban)
        if iban_c.startswith(("IE", "NL")) and len(iban_c) >= 8:
            bank = iban_c[4:8].replace("0", "O").replace("1", "I").replace("5", "S").replace("8", "B")
            iban = iban_c[:4] + bank + iban_c[8:]
        elif iban_c.startswith("CH") and len(iban_c) == 25 and iban_c[17:21] == iban_c[21:25]:
            iban = iban_c[:21]
    repaired_iban = checks.repair_copied_value(iban, valid_ibans, checks.iban_is_valid)
    if (repaired_iban and not _iban_is_printed(repaired_iban, full_text, doc)) or (
        not repaired_iban and len(valid_ibans) == 1
    ):
        repaired_iban = valid_ibans[0] if len(valid_ibans) == 1 else None
    ext.payment.iban = checks.compact(repaired_iban) if repaired_iban else None

    # 4. Payment reference repair & strict QRR/RF filter
    ref = ext.payment.reference
    if ref:
        ref_c = checks.compact(ref)
        if ref_c.startswith("RF") and len(ref_c) < 16:
            m_rf = re.search(
                rf"{re.escape(ref.strip())}\s*\n\s*([0-9A-Z]{{2,8}})\b", full_text, re.I
            )
            if m_rf:
                ref = ref_c + m_rf.group(1)
        elif ref_c.isdigit():
            valid_qrrs = checks.valid_qr_references_in(full_text)
            qr_ref = _qr_ref_str(doc)
            if qr_ref and checks.qr_reference_is_valid(qr_ref):
                valid_qrrs = list(dict.fromkeys([*valid_qrrs, checks.compact(qr_ref)]))
            ref = checks.repair_copied_value(ref, valid_qrrs, checks.qr_reference_is_valid)
    if checks.reference_kind(ref) == "other":
        ref = None
    elif checks.reference_kind(ref) == "scor":
        # Reject French IBANs accidentally flipped from FR76... -> RF76... (fails ISO 11649 mod-97)
        if not checks.creditor_reference_is_valid(ref):
            ref = None
        elif ext.payment.iban and checks.compact(ref)[2:] == checks.compact(ext.payment.iban)[2:]:
            ref = None
    if ref is None:
        qr_ref = _qr_ref_str(doc)
        if qr_ref and checks.reference_kind(qr_ref) in ("qrr", "scor"):
            ref = checks.compact(qr_ref)
    ext.payment.reference = checks.compact(ref) if ref else None

    # 5. Address street / house_number / zip cleanup
    addr = ext.issuer.address
    if addr.street:
        addr.street = html.unescape(addr.street).strip()
    if addr.city:
        addr.city = html.unescape(addr.city).strip()
    if addr.street and addr.house_number:
        st, hn = addr.street, addr.house_number.strip()
        if st.endswith(" " + hn):
            addr.street = st[: -len(hn) - 1].strip(" ,")
        elif re.match(rf"^{re.escape(hn)}[,\s]+", st):
            addr.street = re.sub(rf"^{re.escape(hn)}[,\s]+", "", st).strip()
    elif addr.street and addr.house_number is None:
        m_trail = re.match(r"^(.+?\D)[\s,]+(\d+\s?[a-zA-Z]?)$", addr.street)
        m_lead = re.match(r"^(\d+\s?[a-zA-Z]?)[,\s]+(\D.+)$", addr.street)
        if m_trail:
            addr.street = m_trail.group(1).strip(" ,")
            addr.house_number = m_trail.group(2).replace(" ", "")
        elif m_lead:
            addr.house_number = m_lead.group(1).replace(" ", "")
            addr.street = m_lead.group(2).strip(" ,")

    if addr.zip is None:
        if doc.swiss_qr and doc.swiss_qr.creditor_zip:
            addr.zip = doc.swiss_qr.creditor_zip
        elif addr.city:
            m_zip = re.search(
                rf"(?:[A-Z]{{1,2}}-)?(\d{{4,5}})\s+{re.escape(addr.city)}", full_text, re.I
            ) or re.search(
                rf"{re.escape(addr.city)}\s+([A-Z]\d{{2}}\s*[A-Z0-9]{{4}})\b", full_text, re.I
            )
            if m_zip:
                addr.zip = m_zip.group(1)

    # 6. Accent restoration from QR & DB (ONLY when exact ASCII-compact letters match!)
    if doc.swiss_qr is not None:
        qr = doc.swiss_qr
        if qr.creditor_name and _ascii_compact(ext.issuer.name) == _ascii_compact(qr.creditor_name):
            ext.issuer.name = qr.creditor_name
        if qr.creditor_street and _ascii_compact(addr.street) == _ascii_compact(qr.creditor_street):
            addr.street = qr.creditor_street
        if qr.creditor_city and _ascii_compact(addr.city) == _ascii_compact(qr.creditor_city):
            addr.city = qr.creditor_city
    if doc.epc_qr is not None and doc.epc_qr.creditor_name:
        if _ascii_compact(ext.issuer.name) == _ascii_compact(doc.epc_qr.creditor_name):
            ext.issuer.name = doc.epc_qr.creditor_name
    if accent_lookup:
        if ext.issuer.name and _ascii_compact(ext.issuer.name) in accent_lookup:
            ext.issuer.name = accent_lookup[_ascii_compact(ext.issuer.name)]
        if addr.street and _ascii_compact(addr.street) in accent_lookup:
            addr.street = accent_lookup[_ascii_compact(addr.street)]
        if addr.city and _ascii_compact(addr.city) in accent_lookup:
            addr.city = accent_lookup[_ascii_compact(addr.city)]

    # 7. Fix issue date from vendor's fixed monthly billing day, and fill due_on from payment terms
    if date_fixer is not None:
        ext = date_fixer.fix(ext, full_text)
    if ext.due_on is None and ext.issued_on is not None:
        days = _terms_days(full_text)
        if days is not None:
            ext.due_on = ext.issued_on + timedelta(days=days)

    # 8. Ground amounts against printed numbers (drop computed totals/subtotals!)
    printed = checks.numbers_in(full_text)
    qr_amt = _qr_amount_float(doc)
    if ext.subtotal is not None and round(ext.subtotal, 2) not in printed:
        ext.subtotal = None
    if ext.total is not None and round(ext.total, 2) not in printed:
        if not (qr_amt is not None and abs(qr_amt - ext.total) < 0.005):
            ext.total = None

    return ext


def _sanity_problems(ans: ExtractionAnswer, full_text: str, doc: DocumentContent) -> list[str]:
    problems: list[str] = []
    for fname in ("issued_on", "due_on"):
        d = getattr(ans.extraction, fname)
        if d is not None and d.year not in PLAUSIBLE_YEARS:
            problems.append(f"{fname} {d.isoformat()} is outside 2023-2027; two-digit year means 20xx.")
    if checks.normalize_uid(ans.extraction.issuer.uid) == checks.RECIPIENT_UID:
        problems.append(
            f"issuer.uid {ans.extraction.issuer.uid} is Elsinore's own customer VAT number; "
            "return the vendor's CHE number or null."
        )
    if checks.reference_kind(ans.extraction.payment.reference) == "other":
        problems.append(
            f"payment.reference {ans.extraction.payment.reference!r} is not a 27-digit QRR or RF... reference; "
            "return a valid printed QRR/RF reference or null."
        )
    printed = checks.numbers_in(full_text)
    qr_amt = _qr_amount_float(doc)
    if ans.extraction.total is not None and round(ans.extraction.total, 2) not in printed:
        if not (qr_amt is not None and abs(qr_amt - ans.extraction.total) < 0.005):
            problems.append(
                f"total {ans.extraction.total} is NOT printed on the invoice (you computed subtotal + VAT)! "
                "Read the exact number printed on the Total line, or return null if blank/redacted."
            )
    return problems


def _build_user_prompt(doc: DocumentContent, full_text: str) -> str:
    qr_blocks: list[str] = []
    if doc.swiss_qr is not None:
        qr_dict = {k: v for k, v in doc.swiss_qr.__dict__.items() if v is not None}
        qr_blocks.append(
            "Decoded from the Swiss QR-bill:\n" + json.dumps(qr_dict, ensure_ascii=False)
        )
    if doc.epc_qr is not None:
        epc_dict = {k: v for k, v in doc.epc_qr.__dict__.items() if v is not None}
        qr_blocks.append(
            "Decoded from the SEPA EPC QR code:\n" + json.dumps(epc_dict, ensure_ascii=False)
        )
    qr_section = ("\n\n" + "\n\n".join(qr_blocks)) if qr_blocks else ""
    return f"Invoice ({doc.doc_id}):\n{full_text}{qr_section}"


class ApertusExtractor:
    """Extracts and verifies invoice fields with strict schema, grounding, and 2nd-read amounts."""

    def __init__(
        self,
        client: CachedApertusClient,
        accent_lookup: dict[str, str] | None = None,
        date_fixer: VendorBillingDayFixer | None = None,
        example_index: ExampleIndex | None = None,
        shots: int = 2,
    ) -> None:
        self.client = client
        self.accent_lookup = accent_lookup or {}
        self.date_fixer = date_fixer
        self.example_index = example_index
        self.shots = shots
        self._extract_schema = ExtractionAnswer.model_json_schema()
        self._amounts_schema = AmountsAnswer.model_json_schema()

    def _verify_amounts(self, full_text: str) -> AmountsAnswer | None:
        messages = [
            {"role": "system", "content": VERIFY_AMOUNTS_PROMPT},
            {"role": "user", "content": f"Invoice:\n{full_text}"},
        ]
        raw = self.client.chat_text(messages, json_schema=self._amounts_schema, max_tokens=1000)
        try:
            return AmountsAnswer.model_validate_json(raw)
        except ValidationError:
            return None

    def extract(self, doc: DocumentContent, extra_footer_text: str = "") -> InvoiceAnalysis:
        full_text = doc.full_text
        if extra_footer_text.strip():
            full_text = f"{full_text}\n\n[HIGH-RES HEADER/FOOTER OCR]\n{extra_footer_text.strip()}"
        full_text = checks.normalize_ocr_thousands(full_text)

        examples = (
            self.example_index.nearest(full_text, k=self.shots, exclude_id=doc.doc_id)
            if self.example_index is not None and self.shots > 0
            else []
        )
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if examples:
            ref_block = "\n\n".join(
                f"### Example {idx}: text\n{ex_text}\n### Example {idx}: correct scored fields\n"
                f"{ex_ext.model_dump_json()}"
                for idx, (ex_text, ex_ext) in enumerate(examples, start=1)
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Reference: other invoices, read correctly. They show where fields sit in a "
                        "layout and how to write them. NEVER copy a value from them: an invoice of "
                        "the same vendor may print a different IBAN, UID, number, date or amount.\n\n"
                        + ref_block
                    ),
                }
            )
            messages.append({"role": "assistant", "content": "Understood. Send the invoice to read."})
        messages.append({"role": "user", "content": _build_user_prompt(doc, full_text)})

        answer: ExtractionAnswer | None = None
        last_err: Exception | None = None
        for attempt in range(3):
            raw = self.client.chat_text(messages, json_schema=self._extract_schema, max_tokens=2200)
            try:
                answer = ExtractionAnswer.model_validate_json(raw)
            except (ValidationError, ValueError) as exc:
                last_err = exc
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": f"Invalid JSON: {exc}. Return corrected JSON only."},
                ]
                continue

            problems = _sanity_problems(answer, full_text, doc)
            if problems and attempt < 2:
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": " ".join(problems) + " Return the corrected JSON."},
                ]
                continue
            break

        if answer is None:
            raise ValueError(f"Failed to extract valid JSON for {doc.doc_id}: {last_err}")

        ext = _repair_and_ground(
            answer.extraction, doc, full_text, self.accent_lookup, self.date_fixer
        )
        extras = answer.extras
        if ext.subtotal is not None and ext.subtotal <= 0.0:
            ext.subtotal = None
        all_vat_lines: list[VatLine] = list(extras.vat_lines)

        # Machine-decoded QR null-amount invariant (`3/3` in all 400 train PDFs):
        # When a Swiss QR-bill or EPC QR code is present with an empty amount (`□`), `total` is missing (`None`).
        qr_missing_amount = (doc.swiss_qr is not None and not doc.swiss_qr.amount) or (
            doc.epc_qr is not None and not doc.epc_qr.amount
        )
        if qr_missing_amount:
            if ext.total is not None:
                vat_bases = {
                    round(l.base, 2) for l in extras.vat_lines if l.base is not None
                }
                if ext.subtotal is None or (
                    round(ext.subtotal, 2) in vat_bases and ext.total > ext.subtotal
                ):
                    ext.subtotal = ext.total
                ext.total = None
            return InvoiceAnalysis(
                extraction=ext,
                extras=extras,
                multi_rate=len(extras.vat_lines) > 1,
                verified_vats=[],
            )

        # Candidate VAT readings from first pass (0% VAT rate always has 0.0 tax, never its base!)
        line_vats = [
            0.0 if (l.rate_percent is not None and abs(l.rate_percent) < 1e-6) else l.amount
            for l in extras.vat_lines
            if l.amount is not None
        ]
        rates = [round(l.rate_percent, 2) for l in extras.vat_lines if l.rate_percent is not None]
        multi_rate = len(set(rates)) > 1 or (len(extras.vat_lines) > 1 and not rates)

        vats: list[float] = []
        if extras.vat_total is not None:
            vats.append(round(extras.vat_total, 2))
        if line_vats:
            vats.append(round(sum(line_vats), 2))
        if extras.vat_total is not None and multi_rate and rates:
            main_rate = max(set(rates), key=rates.count)
            other = [
                l.amount
                for l in extras.vat_lines
                if l.rate_percent is not None
                and round(l.rate_percent, 2) != main_rate
                and l.amount is not None
            ]
            if other:
                vats.append(round(extras.vat_total + sum(other), 2))
        vats = list(dict.fromkeys(vats))

        # Trigger neutral 2nd-read (`verify_amounts`) when amounts conflict or VAT is missing!
        printed = checks.numbers_in(full_text)
        # If model accidentally placed the 8.1% VAT amount into `subtotal` (ratio ~ 1.081/0.081 = 13.3457)
        if (
            ext.subtotal is not None
            and ext.total is not None
            and ext.subtotal > 0
            and abs((ext.total / ext.subtotal) - (1.081 / 0.081)) < 0.05
        ):
            cand_net = round(ext.total - ext.subtotal, 2)
            if cand_net > 0 and cand_net in printed:
                logger.info(
                    "%s: fixed VAT-as-subtotal %.2f -> printed net %.2f",
                    doc.doc_id,
                    ext.subtotal,
                    cand_net,
                )
                vats = list(dict.fromkeys([*vats, round(ext.subtotal, 2)]))
                ext.subtotal = cand_net

        need_reread = False
        if ext.subtotal is None or ext.total is None:
            need_reread = True
        elif not (0.9999 <= ext.total / ext.subtotal <= 1.10):
            need_reread = True
        elif not vats:
            need_reread = True
        elif vats and all(abs(ext.subtotal + v - ext.total) > 0.05 for v in vats):
            need_reread = True

        if need_reread:
            again = self._verify_amounts(full_text)
            if again is not None:
                all_vat_lines.extend(again.vat_lines)
                again_rates = [
                    round(l.rate_percent, 2) for l in again.vat_lines if l.rate_percent is not None
                ]
                if len(set(again_rates)) > 1 or (len(again.vat_lines) > 1 and not again_rates):
                    multi_rate = True
                again_line_vats = [
                    0.0 if (l.rate_percent is not None and abs(l.rate_percent) < 1e-6) else l.amount
                    for l in again.vat_lines
                    if l.amount is not None and round(l.amount, 2) in printed
                ]
                if again.vat_total is not None and round(again.vat_total, 2) in printed:
                    vats = list(dict.fromkeys([*vats, round(again.vat_total, 2)]))
                if again_line_vats:
                    vats = list(dict.fromkeys([*vats, round(sum(again_line_vats), 2)]))

                # Accept re-read subtotal ONLY if printed AND (missing or multi-rate)!
                # Never overwrite a non-null single-rate subtotal (preserves planted net-vs-base frauds).
                disagree_total = (
                    ext.total is not None
                    and again.total is not None
                    and abs(again.total - ext.total) > 0.01
                )
                if (
                    not disagree_total
                    and again.subtotal is not None
                    and again.subtotal > 0
                    and round(again.subtotal, 2) in printed
                    and ext.total is not None
                ):
                    if (
                        (multi_rate or ext.subtotal is None)
                        and any(abs(again.subtotal + v - ext.total) <= 0.05 for v in vats)
                    ) or (ext.subtotal is None and 0.9999 <= ext.total / again.subtotal <= 1.10):
                        ext.subtotal = again.subtotal

        # Disentangle copied-total bug (`subtotal == total` when printed net `total - vat` exists)
        # vs genuine forgotten-VAT fraud (where `total - vat` is NEVER printed on the invoice).
        if ext.subtotal is not None and ext.total is not None and abs(ext.subtotal - ext.total) <= 0.02:
            if not vats:
                vats = _extract_inline_vat_candidates(full_text, ext.subtotal, ext.total)
            for v in vats:
                if v > 0.02:
                    cand_net = round(ext.total - v, 2)
                    if cand_net > 0 and cand_net in printed and 0.9999 <= ext.total / cand_net <= 1.15:
                        logger.info(
                            "%s: fixed copied total-as-subtotal %.2f -> printed net %.2f",
                            doc.doc_id,
                            ext.subtotal,
                            cand_net,
                        )
                        ext.subtotal = cand_net
                        break

        # Recover missing `subtotal` when `total` and `vats` exist and `total - v` is printed (`0/400` train docs have null subtotal)
        if ext.subtotal is None and ext.total is not None and vats:
            for v in vats:
                cand_net = round(ext.total - v, 2)
                if cand_net > 0 and cand_net in printed and 0.9999 <= ext.total / cand_net <= 1.10:
                    logger.info(
                        "%s: recovered missing subtotal %.2f from printed net",
                        doc.doc_id,
                        cand_net,
                    )
                    ext.subtotal = cand_net
                    break

        # Multi-rate ONLY subtotal/VAT recovery (`0.92-repo` F10: NEVER on single-rate invoices!)
        vat_bases = {round(l.base, 2) for l in all_vat_lines if l.base is not None and l.base > 0}
        if multi_rate and ext.subtotal is not None and round(ext.subtotal, 2) in vat_bases:
            # If LLM grabbed a single rate's taxable base instead of the sum of multi-rate bases
            for vlines in [extras.vat_lines, all_vat_lines[len(extras.vat_lines) :]]:
                if len(vlines) >= 2 and all(l.base is not None and l.base >= 0 for l in vlines):
                    sum_b = round(sum(l.base for l in vlines if l.base is not None), 2)
                    if sum_b > ext.subtotal and sum_b in printed:
                        logger.info(
                            "%s: restored multi-rate subtotal %.2f from sum of bases (was single base %.2f)",
                            doc.doc_id,
                            sum_b,
                            ext.subtotal,
                        )
                        ext.subtotal = sum_b
                        break

        if multi_rate and ext.subtotal is not None and ext.total is not None and ext.subtotal > 0 and vats:
            if all(abs(ext.subtotal + v - ext.total) > 0.05 for v in vats):
                diff_vat = round(ext.total - ext.subtotal, 2)
                if (
                    diff_vat > 0
                    and diff_vat not in vat_bases
                    and diff_vat in printed
                    and 0.9999 <= ext.total / ext.subtotal <= 1.10
                ):
                    vats.append(diff_vat)
                else:
                    recovered = False
                    for v in vats:
                        cand_net = round(ext.total - v, 2)
                        if cand_net > 0 and cand_net in printed and 0.9999 <= ext.total / cand_net <= 1.10:
                            logger.info(
                                "%s: multi-rate subtotal recovered %.2f (was %.2f)",
                                doc.doc_id,
                                cand_net,
                                ext.subtotal,
                            )
                            ext.subtotal = cand_net
                            recovered = True
                            break
                    if not recovered and ext.subtotal < ext.total:
                        pair_hits = [
                            (cs, round(ext.total - cs, 2))
                            for cs in sorted(printed)
                            if ext.subtotal < cs < ext.total
                            and 1.005 <= ext.total / cs <= 1.10
                            and round(ext.total - cs, 2) in printed
                        ]
                        if len(pair_hits) == 1:
                            cs, cv = pair_hits[0]
                            logger.info(
                                "%s: multi-rate pair recovered subtotal=%.2f vat=%.2f (was %.2f)",
                                doc.doc_id,
                                cs,
                                cv,
                                ext.subtotal,
                            )
                            ext.subtotal = cs
                            vats.append(cv)

        return InvoiceAnalysis(
            extraction=ext,
            extras=extras,
            multi_rate=multi_rate,
            verified_vats=vats,
        )
