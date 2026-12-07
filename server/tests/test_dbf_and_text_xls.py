# -*- coding: utf-8 -*-
"""Two 岡山 file types the reader did not open.

璟茂 sends dBase tables (.dbf). 茂矽 sends tab-delimited text named .raw.xls,
which xlrd refuses because it is not a workbook at all.
"""

import os
import struct

import pytest

from app.services.parser.grid import is_supported, open_grid

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data",
                    "資料彙整", "1.供應商格式")
JM_DBF = os.path.join(ROOT, "01.璟茂", "SK268218-01-01.dbf")
MS_XLS = os.path.join(ROOT, "05.茂矽", "NP92384.raw.xls")


def test_dbf_is_an_accepted_upload():
    assert is_supported("SK268218-01-01.dbf")
    assert is_supported("X.DBF")


def _write_dbf(path, fields, records, deleted=()):
    """A minimal dBase III file: (name, type, length) fields."""
    header_len = 32 + 32 * len(fields) + 1
    record_len = 1 + sum(f[2] for f in fields)
    with open(path, "wb") as f:
        f.write(bytes([3, 126, 1, 1]) + struct.pack("<IHH", len(records), header_len, record_len)
                + bytes(20))
        for name, ftype, length in fields:
            f.write(name.encode().ljust(11, bytes(1)) + ftype.encode() + bytes(4)
                    + bytes([length, 0]) + bytes(14))
        f.write(bytes([13]))
        for i, rec in enumerate(records):
            f.write(b"*" if i in deleted else b" ")
            for (name, ftype, length), value in zip(fields, rec):
                text = str(value)
                f.write((text.rjust(length) if ftype == "N" else text.ljust(length)).encode())
        f.write(bytes([26]))


def test_dbf_reads_header_numbers_text_and_skips_deleted(tmp_path):
    p = str(tmp_path / "t.dbf")
    _write_dbf(p, [("BIN", "N", 3), ("VTH", "N", 8), ("WAFER", "C", 6)],
               [(1, "1.234", "01"), (2, "0.5", "01"), (1, "9.9", "02")], deleted={1})
    g = open_grid(p)
    assert g.cell(1, 1) == "BIN" and g.cell(1, 3) == "WAFER"
    assert g.cell(2, 1) == 1 and g.cell(2, 2) == pytest.approx(1.234) and g.cell(2, 3) == "01"
    # The deleted record is gone; the third becomes the second data row.
    assert g.cell(3, 2) == pytest.approx(9.9)


@pytest.mark.skipif(not os.path.exists(JM_DBF), reason="sample missing")
def test_real_jingmao_dbf_opens():
    g = open_grid(JM_DBF)
    header = [g.cell(1, c) for c in range(1, 6)]
    assert header[0] == "RECORDNO"
    # Thousands of dies, numbers read as numbers.
    assert g.cell(2, 1) == 1
    assert g.cell(500, 1) is not None


@pytest.mark.skipif(not os.path.exists(MS_XLS), reason="sample missing")
def test_text_file_named_xls_is_read_as_text():
    g = open_grid(MS_XLS)
    assert str(g.cell(1, 1)).strip() == "LOT_ID"
    assert str(g.cell(1, 2)).strip().startswith("CUSTOMER")
