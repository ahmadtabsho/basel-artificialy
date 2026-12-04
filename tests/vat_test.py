"""Rule D5: the printed VAT block adds up. Cases are taken from train invoices."""

from apay.vat import VatBlock, VatLine, check


def block(subtotal, lines, total, vat_total=None):
    return VatBlock(subtotal=subtotal, total=total, vat_total=vat_total,
                    vat_lines=[VatLine(rate=r, base=b, amount=a) for r, b, a in lines])


def test_a_consistent_block_passes():
    assert check(block(1950.50, [(8.1, 1950.50, 157.99)], 2108.49)) == []


def test_mixed_rates_with_a_zero_rate_pass():
    # doc-a25efa0038ea: 8.1 % on 2'855.00 and 0 % on 20'000.00
    assert check(block(22855.0, [(8.1, 2855.0, 231.26), (0, 20000.0, 0.0)], 23086.26)) == []


def test_no_vat_printed_and_total_equals_subtotal_passes():
    assert check(block(17376.0, [], 17376.0)) == []


def test_rappen_rounding_passes():
    assert check(block(100.0, [(8.1, 100.0, 8.10)], 108.10)) == []
    assert check(block(1234.0, [(8.1, 1234.0, 99.95)], 1333.95)) == []


def test_unreadable_block_never_refuses():
    assert check(VatBlock()) == []
    assert check(block(None, [(8.1, None, 240.0)], None)) == []


def test_columns_read_in_the_wrong_order_still_pass():
    # doc-b27ce875afc2 (pay): the flat OCR text made the model swap base, subtotal and VAT total
    v = block(1101.8, [(8.1, 1185.8, 91.43), (2.6, 84.0, 2.18)], 1277.23, vat_total=93.61)
    assert check(v) == []
    # doc-d1c92f127511 (pay): subtotal 13'665.00 + VAT 1'106.87 = 14'771.87, read jumbled
    v = block(13665.0, [(8.1, 13000.0, 1106.87), (8.1, 665.0, 665.0)], 14771.87, vat_total=1771.87)
    assert check(v) == []


def test_a_wrong_vat_amount_fires():
    # doc-77308ab76207, invoice 00067: 8.1 % of 1950.50 printed as 50.71, total 2108.49
    assert check(block(1950.50, [(8.1, 1950.50, 50.71)], 2108.49)) != []


def test_vat_printed_but_not_added_to_the_total_fires():
    # doc-c661893637a1, invoice 00076: VAT 240.00 printed, total = subtotal = 2963.00
    assert check(block(2963.0, [(8.1, 2963.0, 240.0)], 2963.0, vat_total=240.0)) != []


def test_the_printed_total_overrides_a_total_the_model_computed():
    # doc-ba68a7aa1ea8: prints total 17'376.00; the VAT read returned 17'376 + 1'407.46
    v = block(17376.0, [(8.1, 17376.0, 1407.46)], 18783.46, vat_total=1407.46)
    assert check(v) == []
    assert check(v, total=17376.0) != []


def test_a_subtotal_that_is_not_the_sum_of_the_bases_fires():
    # doc-15407651d6ed, invoice 0025/2024: bases 4'574.65 + 792.00 = 5'366.65, but the invoice
    # prints a subtotal of 5'267.65 and a total of 5'549.74 (= the bases + VAT)
    v = block(5267.65, [(2.6, 4574.65, 118.94), (8.1, 792.0, 64.15)], 5549.74, vat_total=183.09)
    assert check(v) != []


def test_grounding_drops_amounts_the_model_computed():
    from apay.vat import ground

    # doc-ba68a7aa1ea8: the read returned total 17'376 + 1'407.46, which is printed nowhere
    v = block(17376.0, [(8.1, 17376.0, 1407.46)], 18783.46, vat_total=1407.46)
    g = ground(v, printed={17376.0, 1407.46, 8.1})
    assert g.total is None and g.vat_total == 1407.46 and g.vat_lines[0].rate == 8.1
    assert check(g) == []  # no printed total left: fail open
    assert check(g, total=17376.0) != []
