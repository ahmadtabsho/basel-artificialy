"""Ideas ported from the `apay` pipeline (branch feat/v5-vat-recheck-dates), each behind a switch.

    MERGE=M1,M2,M3,M4 uv run python -m invoice_triage.pipeline --split train ...

M1  invoice number: shape and label rules. On all 400 train invoices a number has no space and
    starts with a digit. Scan watermarks glue letters in front ("DA R RADRA 00050"), OCR glues a
    label ("FACTURE0020/2024"), and the model picks delivery notes (BL..., LS-...), phone
    numbers (T 023...) or values printed only after a delivery/customer/order label.
M2  issue date from the vendor's billing day: 48 vendors of `paid_invoices` always bill on one
    day of the month. A date read on another day is usually the delivery or order date: if
    exactly one printed date within 62 days falls on the vendor's day, it is the issue date.
M3  read the amounts again also when no VAT total was read at all (the arithmetic check could
    not run; test doc-b14e: printed net 19'965.00, VAT base and line items 19'993.50).
M4  two more classifier inputs from the paid history: issue day off the vendor's billing day,
    and an issue date equal to a paid invoice's.

Each is kept only if it raises the cross-validated train score (see experiments/log.jsonl).
"""

import os
import re
from datetime import date

from utils.models import InvoiceExtraction

from .db import CompanyDatabase

ENABLED = {part.strip() for part in os.environ.get("MERGE", "").split(",") if part.strip()}


def enabled(part: str) -> bool:
    return part in ENABLED


# --- M1: invoice number -----------------------------------------------------------------------

OTHER_NUMBER_LABEL = re.compile(
    r"(deliver\w*|lieferung|lieferschein|livraison|consegna|customer|kunden|client\w*|"
    r"order|bestell\w*|auftrag|commande|ordine)\s*(no\.?|nr\.?|n°|number|nummer|numéro)?"
    r"[\s.:#]*$",
    re.IGNORECASE,
)
INVOICE_WORD = re.compile(r"^(facture|rechnung|invoice|fattura|nr\.?|no\.?|n°)\s*", re.IGNORECASE)
INVOICE_PREFIX = re.compile(r"^(INV|RE|RG|FA)[-/]", re.IGNORECASE)


def _after_other_label(before: str) -> bool:
    """The text right before a value is a delivery/customer/order label (not in a label stack)."""
    lines = [line.strip() for line in before.splitlines() if line.strip()]
    if not lines:
        return False
    stacked = len(lines) >= 3 and not any(re.search(r"\d", line) for line in lines[-3:])
    tail = re.sub(r"\s+", " ", " ".join(lines[-2:]))[-40:]
    return not stacked and bool(OTHER_NUMBER_LABEL.search(tail))


def clean_number(number: str | None, text: str) -> str | None:
    if not number:
        return number
    number = INVOICE_WORD.sub("", number.split()[-1])
    if not number or not re.search(r"\d", number):
        return None
    if not number[0].isdigit() and not INVOICE_PREFIX.match(number):
        return None
    before = [
        text[max(0, m.start() - 200) : m.start()] for m in re.finditer(re.escape(number), text)
    ]
    if before and all(_after_other_label(b) for b in before):
        return None
    return number


# --- M2: issue date ---------------------------------------------------------------------------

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
MONTH = {name: i + 1 for i, names in enumerate(_MONTHS) for name in names.split()}
MAX_DISTANCE_DAYS = 62


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def dates_in(text: str) -> set[date]:
    found = set()
    for d, m, y in re.findall(r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b", text):
        found.add(_date(int(y) + (2000 if int(y) < 100 else 0), int(m), int(d)))
    for y, m, d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
        found.add(_date(int(y), int(m), int(d)))
    for d, name, y in re.findall(r"\b(\d{1,2})\.?\s+([^\W\d_]+)\.?\s+(20\d\d)\b", text):
        if (month := MONTH.get(name.lower())) is not None:
            found.add(_date(int(y), month, int(d)))
    found.discard(None)
    return found


def billing_day(extraction: InvoiceExtraction, database: CompanyDatabase) -> int | None:
    history = database.paid_invoices(database.vendor(extraction.issuer.uid))
    days = {date.fromisoformat(p.issued_on).day for p in history}
    return next(iter(days)) if len(history) >= 3 and len(days) == 1 else None


def fix_issue_date(
    extraction: InvoiceExtraction, text: str, database: CompanyDatabase
) -> str | None:
    """Move a misread issue date to the vendor's billing day; return the repair, if any."""
    day = billing_day(extraction, database)
    issued = extraction.issued_on
    if day is None or issued is None or issued.day == day:
        return None
    near = [
        d for d in dates_in(text) if d.day == day and abs((d - issued).days) <= MAX_DISTANCE_DAYS
    ]
    if len(near) != 1:
        return None
    extraction.issued_on = near[0]
    return f"issued_on {issued.isoformat()} -> {near[0].isoformat()} (vendor bills on day {day})"


# --- M4: classifier inputs --------------------------------------------------------------------


def history_flags(
    extraction: InvoiceExtraction, database: CompanyDatabase
) -> tuple[bool | None, bool | None]:
    """(issue day differs from the vendor's billing day, issue date equals a paid invoice's)."""
    issued = extraction.issued_on
    if issued is None:
        return None, None
    history = database.paid_invoices(database.vendor(extraction.issuer.uid))
    if not history:
        return None, None
    day = billing_day(extraction, database)
    off_day = None if day is None else issued.day != day
    return off_day, any(p.issued_on == issued.isoformat() for p in history)


# --- M5: totals block read again from a sharper crop (Christina's idea), 2-of-3 vote ------------
#
# The amounts are the most common misread left (train: subtotal 7 of the apay errors, 3+2 of
# the team's). The lower part of the last page, where the totals and the VAT table sit, is
# rendered at 350 dpi, cleaned (grey, auto-contrast, unsharp mask) and OCR'd on its own; Apertus
# reads only the amounts from it. A value changes only when two independent reads agree on a
# printed value the first read did not give: one disagreeing read never changes anything, so a
# falsified amount stays as printed.

CROP_DPI = 350
CROP_TOP = 0.25  # keep the lower 75 % of the last page: totals, VAT table, payment slip


def _ocr_engine():
    global _ENGINE
    try:
        return _ENGINE
    except NameError:
        import logging

        from rapidocr import EngineType, RapidOCR

        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        torch = EngineType.TORCH  # the backend this environment installs (as Docling uses it)
        _ENGINE = RapidOCR(
            params={
                "Det.engine_type": torch,
                "Cls.engine_type": torch,
                "Rec.engine_type": torch,
                "EngineConfig.torch.use_cuda": True,
            }
        )
        return _ENGINE


def totals_crop_images(pdf_path) -> list:
    """The cleaned crop of the last page (and of the one before, on multi-page invoices)."""
    import pypdfium2 as pdfium
    from PIL import ImageFilter, ImageOps

    document = pdfium.PdfDocument(pdf_path)
    images = []
    for index in sorted({len(document) - 1, max(0, len(document) - 2)}):
        page = document[index].render(scale=CROP_DPI / 72).to_pil()
        width, height = page.size
        crop = (
            page.crop((0, int(height * CROP_TOP), width, height))
            if index == len(document) - 1
            else page
        )
        crop = ImageOps.autocontrast(ImageOps.grayscale(crop), cutoff=1)
        images.append(crop.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3)))
    return images


def totals_crop_text(pdf_path, cache_dir) -> str:
    """OCR of the cleaned crops, cached per invoice."""
    import json

    path = cache_dir / "totals_crop" / f"{pdf_path.stem}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["text"]
    parts = []
    for image in totals_crop_images(pdf_path):
        result = _ocr_engine()(image)
        parts.append("\n".join(result.txts or []))
    text = "\n\f\n".join(parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    return text


def vote(first: float | None, *others: float | None, printed=lambda value: True) -> float | None:
    """The first read, unless two other reads agree on another printed value."""
    counts: dict[float, int] = {}
    for value in others:
        if value is not None:
            counts[round(value, 2)] = counts.get(round(value, 2), 0) + 1
    for value, count in counts.items():
        if count >= 2 and (first is None or abs(value - first) > 0.005) and printed(value):
            return value
    return first


# --- M6: the same crop transcribed by an open vision model (only if M5 leaves misreads) --------
#
# Apertus is text-only, so it cannot look at pixels itself. A small open VLM turns the crop into
# text, and Apertus still reads the amounts from that text: the answers stay Apertus's.

VLM_NAME = os.environ.get("MERGE_VLM", "Qwen/Qwen2.5-VL-3B-Instruct")


def _vlm():
    global _VLM
    try:
        return _VLM
    except NameError:
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        processor = AutoProcessor.from_pretrained(VLM_NAME)
        model = AutoModelForImageTextToText.from_pretrained(
            VLM_NAME, torch_dtype=torch.bfloat16, device_map="auto"
        )
        _VLM = (processor, model)
        return _VLM


def vlm_crop_text(pdf_path, cache_dir) -> str:
    """Transcription of the totals crop by the VLM: text only, no interpretation. Cached."""
    import json

    path = cache_dir / "totals_vlm" / f"{pdf_path.stem}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["text"]
    processor, model = _vlm()
    parts = []
    for image in totals_crop_images(pdf_path):
        image.thumbnail((1600, 1600))
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image"},
                    {
                        "type": "text",
                        "text": "Transcribe all text in this image exactly, line by line, "
                        "keeping table rows on one line. Do not summarise or correct anything.",
                    },
                ],
            }
        ]
        prompt = processor.apply_chat_template(messages, add_generation_prompt=True)
        inputs = processor(text=[prompt], images=[image.convert("RGB")], return_tensors="pt").to(
            model.device
        )
        output = model.generate(**inputs, max_new_tokens=1200, do_sample=False)
        parts.append(
            processor.batch_decode(
                output[:, inputs["input_ids"].shape[1] :], skip_special_tokens=True
            )[0]
        )
    text = "\n\f\n".join(parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    return text


# --- M7: spelling of the vendor's name and address from the vendor register -------------------
#
# Train: 17 names and 16 addresses lost points on spelling only: "&amp;" left as an HTML code,
# accents dropped by OCR (Sarl/Sàrl, Geneve/Genève, Pfaffikon/Pfäffikon). When the read and the
# register differ only in accents, case, punctuation or spaces, the register's spelling is the
# printed one. A real difference (a planted typo such as "Sàrrl") is never touched.


def _fold(value: str) -> str:
    import html
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", html.unescape(value))
    return "".join(c for c in decomposed if c.isalnum() and not unicodedata.combining(c)).lower()


def fix_vendor_spelling(extraction: InvoiceExtraction, database: CompanyDatabase) -> list[str]:
    import html

    issuer, changes = extraction.issuer, []
    if issuer.name and "&" in issuer.name:
        unescaped = html.unescape(issuer.name)
        if unescaped != issuer.name:
            changes.append(f"name {issuer.name!r} -> {unescaped!r} (HTML code)")
            issuer.name = unescaped
    vendor = database.vendor(issuer.uid)
    if vendor is None:
        return changes
    pairs = [(issuer, "name", vendor.name)]
    if issuer.address is not None:
        pairs += [
            (issuer.address, field, getattr(vendor, field, None)) for field in ("street", "city")
        ]
    for holder, field, registered in pairs:
        read = getattr(holder, field)
        if read and registered and read != registered and _fold(read) == _fold(registered):
            changes.append(f"{field} {read!r} -> {registered!r} (register spelling)")
            setattr(holder, field, registered)
    return changes


# --- M8: IBAN and UID read again from a sharper full-page OCR, accepted only if valid ----------
#
# Train: 3 good invoices refused for an IBAN misread by one character, 2 for a UID misread. A
# planted error is a printed IBAN/UID that fails its check digits (10 IBANs, 11 UIDs on train,
# all not_pay): a sharper read of it fails them too. So a value read again is taken only if it
# passes its check digits, is the only such candidate, and is within two characters of the
# first read; a value nobody could read is filled only if the page has exactly one candidate.

HIRES_DPI = 350
MAX_EDIT = 2


def hires_text(pdf_path, cache_dir) -> str:
    """All pages at 350 dpi, cleaned, OCR'd on the GPU; cached per invoice."""
    import json

    import pypdfium2 as pdfium
    from PIL import ImageFilter, ImageOps

    path = cache_dir / "hires_full" / f"{pdf_path.stem}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["text"]
    parts = []
    for page in pdfium.PdfDocument(pdf_path):
        image = ImageOps.autocontrast(
            ImageOps.grayscale(page.render(scale=HIRES_DPI / 72).to_pil()), cutoff=1
        )
        image = image.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3))
        parts.append("\n".join(_ocr_engine()(image).txts or []))
    text = "\n\f\n".join(parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    return text


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _pick(read: str | None, candidates: list[str], key) -> str | None:
    if read:
        candidates = [c for c in candidates if _edit_distance(key(read), key(c)) <= MAX_EDIT]
    return candidates[0] if len(candidates) == 1 else None


def reread_ids(extraction: InvoiceExtraction, pdf_path, cache_dir) -> list[str]:
    from . import checks

    payment, issuer = extraction.payment, extraction.issuer
    iban = payment.iban if payment else None
    need_iban = payment is not None and not checks.iban_is_valid(iban)
    need_uid = not checks.uid_is_valid(issuer.uid)
    if not (need_iban or need_uid):
        return []
    text, changes = hires_text(pdf_path, cache_dir), []
    # An RF creditor reference passes the same mod-97 check as an IBAN: never an IBAN.
    ibans = [c for c in checks.valid_ibans_in(text) if not c.startswith("RF")]
    if need_iban and (new := _pick(iban, ibans, checks.compact)):
        changes.append(f"iban {iban!r} -> {new!r} (sharper read, valid check digits)")
        payment.iban = new
    if need_uid and (
        new := _pick(issuer.uid, checks.valid_vendor_uids_in(text), checks.normalize_uid)
    ):
        changes.append(f"uid {issuer.uid!r} -> {new!r} (sharper read, valid check digit)")
        issuer.uid = new
    return changes
