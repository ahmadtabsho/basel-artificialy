"""Tests of the repairs made after extraction: each mends or drops one kind of copy error."""

import json

from invoice_triage.features import ExtractionExtras
from invoice_triage.pipeline import repair_copy_errors, reread_amounts
from invoice_triage.tools.qr import PaymentQr
from utils.models import InvoiceExtraction

IBAN = "CH9300762011623852957"
OTHER_IBAN = "CH5604835012345678009"
QR_REFERENCE = "210000000003139471430009017"


def extraction(**fields) -> InvoiceExtraction:
    extraction = InvoiceExtraction()
    for name, value in fields.items():
        owner = extraction
        *path, last = name.split("__")
        for part in path:
            owner = getattr(owner, part)
        setattr(owner, last, value)
    return extraction


def test_an_iban_missing_a_digit_is_mended_when_the_qr_code_repeats_the_printed_one():
    invoice = extraction(payment__iban=IBAN[:-1])
    qr = PaymentQr(kind="swiss_qr_bill", iban=IBAN)
    repair_copy_errors(invoice, f"Bank: IBAN {IBAN[:4]} {IBAN[4:]}", qr)
    assert invoice.payment.iban == IBAN


def test_an_iban_the_invoice_does_not_show_is_dropped():
    invoice = extraction(payment__iban=OTHER_IBAN)
    repairs = repair_copy_errors(invoice, "Rechnung 2025-0003, zahlbar in 30 Tagen", None)
    assert invoice.payment.iban is None
    assert repairs


def test_an_iban_the_invoice_does_not_show_is_replaced_by_the_one_it_shows():
    invoice = extraction(payment__iban=OTHER_IBAN)
    repair_copy_errors(invoice, f"IBAN {IBAN}", None)
    assert invoice.payment.iban == IBAN


def test_an_iban_split_into_groups_by_ocr_is_kept():
    invoice = extraction(payment__iban=IBAN)
    repair_copy_errors(invoice, "IBAN CH93 0076 2011 6238 5295 7", None)
    assert invoice.payment.iban == IBAN


def test_an_empty_iban_takes_the_one_iban_the_invoice_shows():
    invoice = extraction()
    repair_copy_errors(invoice, f"IBAN {IBAN}", None)
    assert invoice.payment.iban == IBAN


def test_an_invoice_number_the_invoice_does_not_print_is_dropped():
    invoice = extraction(number="2025-0002")
    repair_copy_errors(invoice, "INVOICE DATE 17.08.2025 CUSTOMER NUMBER 21632", None)
    assert invoice.number is None


def test_an_invoice_number_printed_only_in_the_qr_message_is_kept():
    invoice = extraction(number="00099")
    qr = PaymentQr(kind="epc", message="Invoice 00099")
    repair_copy_errors(invoice, "Invoice  Payment due: 5 July 2026", qr)
    assert invoice.number == "00099"


def test_an_invoice_number_printed_with_other_spacing_is_kept():
    invoice = extraction(number="RE-2025/001")
    repair_copy_errors(invoice, "Rechnung Nr. RE - 2025 / 001", None)
    assert invoice.number == "RE-2025/001"


def test_a_qr_reference_missing_a_digit_is_mended_not_dropped():
    invoice = extraction(payment__reference=QR_REFERENCE[:-1])
    qr = PaymentQr(kind="swiss_qr_bill", reference=QR_REFERENCE)
    repair_copy_errors(invoice, f"Referenz {QR_REFERENCE}", qr)
    assert invoice.payment.reference == QR_REFERENCE


def test_a_reference_that_is_free_text_is_dropped():
    invoice = extraction(payment__reference="KCXXDEQO")
    repair_copy_errors(invoice, "Referenz KCXXDEQO", None)
    assert invoice.payment.reference is None


def test_a_total_equal_to_the_qr_amount_is_kept_when_ocr_garbled_the_printed_one():
    invoice = extraction(total=702.65)
    qr = PaymentQr(kind="swiss_qr_bill", amount=702.65)
    repair_copy_errors(invoice, "AMOUNT DUE CHF7O2.6S", qr)
    assert invoice.total == 702.65


def test_a_total_the_invoice_does_not_print_is_dropped():
    invoice = extraction(total=1234.5)
    repair_copy_errors(invoice, "Total CHF 999.00", None)
    assert invoice.total is None


def test_accents_dropped_by_ocr_come_back_from_the_qr_code():
    invoice = extraction(issuer__name="Rossi Sarl", issuer__address__city="Geneve")
    qr = PaymentQr(kind="swiss_qr_bill", creditor_name="Rossi Sàrl", creditor_city="Genève")
    repair_copy_errors(invoice, "Rossi Sarl, Geneve", qr)
    assert (invoice.issuer.name, invoice.issuer.address.city) == ("Rossi Sàrl", "Genève")


def test_a_different_spelling_in_the_qr_code_is_not_taken():
    invoice = extraction(issuer__name="Rossi Sarl")
    qr = PaymentQr(kind="swiss_qr_bill", creditor_name="Rosi Sàrl")
    repair_copy_errors(invoice, "Rossi Sarl", qr)
    assert invoice.issuer.name == "Rossi Sarl"


class FakeClient:
    """Answers the amounts re-read with a fixed JSON object."""

    def __init__(self, answer: dict) -> None:
        self.answer, self.calls = answer, 0

    def text(self, messages, **kwargs) -> str:
        self.calls += 1
        return json.dumps(self.answer)


def amounts(subtotal, vat_total, total) -> dict:
    return {"subtotal": subtotal, "vat_lines": [], "vat_total": vat_total, "total": total}


def test_a_misread_vat_figure_is_replaced_by_the_printed_one_read_again():
    invoice = extraction(subtotal=7154.48, total=7733.99)
    extras = ExtractionExtras(vat_total=426.07)
    client = FakeClient(amounts(7154.48, 579.51, 7733.99))
    text = "Netto 7'154.48  MWST 8.1% 579.51  Total CHF 7'733.99"
    reread_amounts(client, invoice, extras, text)
    assert extras.vat_total == 579.51


def test_a_value_read_again_that_the_invoice_does_not_print_is_ignored():
    invoice = extraction(subtotal=2497.5, total=26998.0)
    extras = ExtractionExtras(vat_total=202.3)
    client = FakeClient(amounts(2497.5, 24500.5, 26998.0))
    reread_amounts(client, invoice, extras, "Netto 2497.50  MWST 202.30  Total 26998.00")
    assert extras.vat_total == 202.3


def test_amounts_that_add_up_are_not_read_again():
    invoice = extraction(subtotal=100.0, total=108.1)
    client = FakeClient(amounts(None, None, None))
    reread_amounts(client, invoice, ExtractionExtras(vat_total=8.1), "Netto 100.00 MWST 8.10")
    assert client.calls == 0
