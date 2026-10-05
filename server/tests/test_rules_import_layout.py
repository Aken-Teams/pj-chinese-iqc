"""Which columns identify the product, and which vendor a row belongs to.

Two sheet layouts are in use and they disagree about all three identifier
columns:

    exporter / 徐州 JJW 管控表   產品型號 | JJW Product ID | JJW 對外型號
    徐州 MOS 電性管控表          晶片供應商 | 晶片型號      | 強茂型號

Cross-checking both against the codes real CP files carry settled which is
which: 強茂型號 holds the same values as 產品型號, 晶片型號 holds the same
values as 對外型號, and the key the system actually stores — the vendor's own
Product ID (J018A, A050A …) — appears in the MOS sheet not at all.

Reading these by position is therefore not a shortcut but a way to import a
whole limits table onto the wrong products, which is why they are resolved by
header. A sheet with no Product ID is still readable when it names the model
number, which resolves through Product.external_code; a sheet naming neither
is refused rather than guessed at.
"""

import pytest

from app.services.rules_import_parser import (
    SheetLayoutError, _identifier_columns, _parse_sheet, _vendor_code_from,
)

PARAMS = ["VTH", "BVDSS"]
NOTE = "電性管控項目：\nQ1 L&U Limit 與供應商 CP data 管控一致（系統已依 CP 檔案帶出，可修改）"


def _rows(headers, data, note_in_d1=False):
    """Header block + data rows in the shape both layouts share: row1 the
    identifier headers, row2 parameter names, row3 levels, row4 limit labels,
    row5+ data."""
    # However many identifier columns the caller declares — a sheet may carry a
    # fourth, and the limits block starts after it rather than at a fixed D.
    n = max(3, len(headers))
    width = n + len(PARAMS) * 6

    def blank():
        return [None] * width

    r1 = blank()
    for j, h in enumerate(headers):
        r1[j] = h
    if note_in_d1:
        r1[n] = NOTE

    r2, r3, r4 = blank(), blank(), blank()
    for i, p in enumerate(PARAMS):
        base = n + i * 6
        r2[base] = p
        for j, lvl in enumerate(("Q1", "Q2", "Q3")):
            r3[base + j * 2] = lvl
            r4[base + j * 2] = "L LIMIT"
            r4[base + j * 2 + 1] = "U LIMIT"

    out = [r1, r2, r3, r4]
    for cells in data:
        r = blank()
        for j, v in enumerate(cells):
            r[j] = v
        for i in range(len(PARAMS)):
            base = n + i * 6
            r[base], r[base + 1] = 0.3, 5.1
        out.append(r)
    return [tuple(r) for r in out]


EXPORTER_HEADERS = ("產品型號", "JJW Product ID", "JJW 對外型號")
MOS_HEADERS = ("晶片供應商", "晶片型號", "強茂型號")
MOS_FIXED = ("晶片供應商", "JJW Product ID", "晶片型號")


# ---------------------------------------------------------------------------
# column resolution
# ---------------------------------------------------------------------------

def test_the_exporters_own_layout_resolves_to_its_historical_positions():
    cols = _identifier_columns(_rows(EXPORTER_HEADERS, [("PJA3401", "J001A", "JMT3401LJ")]))
    assert cols == {"vendor": None, "product": 1, "pjxz": 0, "external": 2}


def test_an_unheaded_sheet_falls_back_to_position():
    """Nothing recognisable in row 1 — keep reading it the way it always was."""
    cols = _identifier_columns(_rows((None, None, None), [("PJA3401", "J001A", "x")]))
    assert cols == {"vendor": None, "product": 1, "pjxz": 0, "external": 2}


def test_the_exporters_note_is_not_mistaken_for_a_vendor_column():
    """D1 carries an explanatory note containing the word 供應商. Searching
    that far found it, called column D the vendor column, and then dropped
    every data row because D is blank below the header."""
    rows = _rows(EXPORTER_HEADERS, [("PJA3401", "J001A", "JMT3401LJ")], note_in_d1=True)

    cols = _identifier_columns(rows)

    assert cols["vendor"] is None
    assert len(_parse_sheet(rows, "JJW")) == len(PARAMS), "data rows were dropped"


def test_the_mos_sheet_resolves_through_its_model_number_column():
    """徐州's 電性管控表 carries no Product ID, but 晶片型號 holds the same
    values as 對外型號 — so the sheet is identifiable through the mapping, and
    the DB layer resolves it rather than the parser guessing a column."""
    cols = _identifier_columns(_rows(MOS_HEADERS, [("JJW捷捷微", "JMT3401LJ", "PJA3401")]))

    assert cols == {"vendor": 0, "product": None, "pjxz": 2, "external": 1}


def test_a_sheet_identifying_products_by_nothing_is_refused():
    """No Product ID and no model number: there is no honest way to key these
    rows, and inventing one would import a limits table onto the wrong
    products."""
    rows = _rows(("晶片供應商", "備註", "強茂型號"), [("JJW捷捷微", "x", "PJA3401")])

    with pytest.raises(SheetLayoutError) as exc:
        _identifier_columns(rows)

    assert "對外型號" in str(exc.value)


def test_a_vendor_column_is_found_and_the_product_id_with_it():
    cols = _identifier_columns(_rows(MOS_FIXED, [("JJW捷捷微", "J001A", "JMT3401LJ")]))
    assert cols == {"vendor": 0, "product": 1, "pjxz": None, "external": 2}


@pytest.mark.parametrize("headers,row,where", [
    (("JJW Product ID", "晶片供應商", "晶片型號", "強茂型號"),
     ("J001A", "JJW捷捷微", "JMT3401LJ", "PJA3401"), "first"),
    (("晶片供應商", "JJW Product ID", "晶片型號", "強茂型號"),
     ("JJW捷捷微", "J001A", "JMT3401LJ", "PJA3401"), "middle"),
    (("晶片供應商", "晶片型號", "強茂型號", "JJW Product ID"),
     ("JJW捷捷微", "JMT3401LJ", "PJA3401", "J001A"), "last"),
])
def test_an_added_product_id_column_is_found_wherever_it_is_put(headers, row, where):
    """徐州 adding the column would most naturally append it rather than insert
    it at the front, and either has to work. Nothing is read by position: each
    identifier is found by its header, and the boundary between identifiers and
    limits is derived from where row 2 starts naming parameters.
    """
    rows = _rows(headers, [row])

    cols = _identifier_columns(rows)
    rules = _parse_sheet(rows, "MOS")

    assert cols["product"] == headers.index("JJW Product ID")
    assert cols["vendor"] == headers.index("晶片供應商")
    assert {r["product_code"] for r in rules} == {"J001A"}
    assert {r["vendor_code"] for r in rules} == {"JJW"}
    # The parameters are still read, not swallowed by the extra column.
    assert {r["param_name_excel"] for r in rules} == set(PARAMS)


def test_a_fourth_identifier_column_does_not_become_a_parameter():
    """The boundary used to be fixed at column D, so a fourth identifier would
    have been scanned as the first electrical parameter."""
    rows = _rows(("晶片供應商", "晶片型號", "強茂型號", "JJW Product ID"),
                 [("JJW捷捷微", "JMT3401LJ", "PJA3401", "J001A")])

    names = {r["param_name_excel"] for r in _parse_sheet(rows, "MOS")}

    assert "JJW Product ID" not in names
    assert names == set(PARAMS)


# ---------------------------------------------------------------------------
# vendor code + forward fill
# ---------------------------------------------------------------------------

def test_vendor_code_is_taken_off_the_front_of_the_cell():
    assert _vendor_code_from("JJW捷捷微") == "JJW"
    assert _vendor_code_from("XRW祥瑞微") == "XRW"
    assert _vendor_code_from("  dbh 東部高科 ") == "DBH"
    assert _vendor_code_from("JJW") == "JJW"


def test_the_vendor_carries_down_its_group():
    """Written once per group and blank below — a merged cell to the reader.
    Dropping rows with a blank first column threw away 20 of 徐州's 22
    products in silence."""
    rows = _rows(MOS_FIXED, [
        ("JJW捷捷微", "J001A", "JMT3401LJ"),
        (None, "J006A", "JMT3401AJ"),
        (None, "A033A", "JMT3404LJ"),
        ("XRW祥瑞微", "X001A", "CRMTL136SKY"),
        (None, "X002A", "CRMTL137SKY"),
    ])

    rules = _parse_sheet(rows, "MOS")

    by_product = {r["product_code"]: r["vendor_code"] for r in rules}
    assert by_product == {
        "J001A": "JJW", "J006A": "JJW", "A033A": "JJW",
        "X001A": "XRW", "X002A": "XRW",
    }
    assert "MOS" not in by_product.values(), "sheet name leaked in as a vendor"


def test_every_product_row_survives():
    """The count is the point: five products in, five products out."""
    rows = _rows(MOS_FIXED, [
        ("JJW捷捷微", "J001A", "a"), (None, "J006A", "b"), (None, "A033A", "c"),
        (None, "A050A", "d"), (None, "J018A", "e"),
    ])

    rules = _parse_sheet(rows, "MOS")

    assert len({r["product_code"] for r in rules}) == 5


def test_a_package_variant_sharing_a_product_id_is_skipped():
    """PJA65P03 shares J001A with PJA3401 — a merged Product ID cell. Its
    limits are already carried by the row above, so it must not produce a
    second, keyless rule."""
    rows = _rows(EXPORTER_HEADERS, [
        ("PJA3401_R1_005A1", "J001A", "JMT3401LJ"),
        ("PJA65P03_R1_005A1", None, None),
    ])

    rules = _parse_sheet(rows, "JJW")

    assert {r["product_code"] for r in rules} == {"J001A"}
    assert len(rules) == len(PARAMS)


def test_the_sheet_name_is_still_the_vendor_when_there_is_no_vendor_column():
    rows = _rows(EXPORTER_HEADERS, [("PJA3401", "J001A", "JMT3401LJ")])

    rules = _parse_sheet(rows, "DBH")

    assert {r["vendor_code"] for r in rules} == {"DBH"}
