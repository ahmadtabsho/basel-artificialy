"""numbers_in: the amounts printed in an OCR text, used to ground the model's numbers."""

from apay.normalize import numbers_in


def test_common_notations_are_read():
    text = "Total Fr. 1'234.50 · 1.234,50 € · 1,234.50 · 1 234,50 · 235.-"
    assert {1234.5, 235.0} <= numbers_in(text)


def test_a_column_gap_separates_two_amounts():
    # doc-a03ee8d1c37b, text layer: the VAT amount sits 11 spaces after its base
    found = numbers_in("IVA 8,1% DI 173.160,00           14.025,96")
    assert {173160.0, 14025.96} <= found


def test_ocr_quote_marks_and_thin_spaces_are_thousands_separators():
    # doc-15407651d6ed: RapidOCR read the Swiss apostrophe as a prime (U+2032)
    assert 5267.65 in numbers_in("Total before VAT CHF 5′267.65")
    assert 5267.65 in numbers_in("CHF 5’267.65")
    assert 5267.65 in numbers_in("CHF 5 267.65")
