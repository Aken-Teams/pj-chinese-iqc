# -*- coding: utf-8 -*-
"""Picking the right template when many could read a file (岡山, 2026-12).

With 岡山's 18 templates in, uploading the samples with no vendor chosen sent
five to the wrong vendor: 大中's template "read" 璟茂's .dbf as 1702 wafers
with lot 291.7712, and 绿星's template read 元隆's file perfectly well - the
two share a layout - filing it under the wrong supplier.
"""

import os

import pytest

from app.routers.upload import _looks_like_id, _preview_quality
from app.services.parser.dynamic_parser import DynamicParser


def test_a_reading_is_not_an_id():
    assert not _looks_like_id("291.7712")
    assert not _looks_like_id("0.0")
    assert not _looks_like_id("1.5e-08")
    assert _looks_like_id("H2XR46.1")       # a lot with a dot is still a lot
    assert _looks_like_id("64709223")


def _pv(**kw):
    base = dict(paramNames=["VF", "IR"], wafersDetected=1, dataRows=1700,
                lotId="ABC123", productId="P1", junkRows=0)
    base.update(kw)
    return base


def test_one_wafer_per_row_is_not_a_wafer_reading():
    real = _preview_quality(_pv())
    every_row = _preview_quality(_pv(wafersDetected=1700, lotId="291.7712"))
    assert real > every_row


def test_product_that_is_a_column_header_does_not_count():
    assert _preview_quality(_pv(productId="P1")) > _preview_quality(_pv(productId="VF"))


def test_blank_header_names_are_not_parameters():
    assert _preview_quality(_pv()) > _preview_quality(_pv(paramNames=["None", "None"]))


def test_same_vendor_sample_breaks_an_otherwise_equal_reading():
    pv = _pv()
    assert _preview_quality(pv, affinity=1.0) > _preview_quality(pv, affinity=0.2)


ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data",
                    "資料彙整", "1.供應商格式", "35.創圓")


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "EK59013-01.xls")), reason="sample missing")
def test_table_that_moved_down_a_row_is_followed():
    # Built on EK58962 (header row 13); EK59013 has one more limit-table row,
    # so its header is row 14. One template reads both.
    tpl = dict(header_row=13, data_start_row=14, electrical_start_col=4, bin_col=1,
               x_coord_col=11, y_coord_col=12, wafer_id_source="single",
               pass_rule="equals", pass_col=1, pass_value="81", sheet_selector="Data")
    a = DynamicParser("CY", **tpl).parse(os.path.join(ROOT, "EK58962-01.xls"))
    b = DynamicParser("CY", **tpl).parse(os.path.join(ROOT, "EK59013-01.xls"))
    assert a.param_names[:3] == b.param_names[:3] == ["IR1", "IR2", "VB1"]
    assert sum(len(w.dies) for w in b.wafers) == 1768
    assert sum(w.bin1_count for w in b.wafers) == 1700


def test_template_where_the_header_is_unchanged_is_not_moved(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("BIN,VF\n1,0.71\n1,0.72\n", encoding="utf-8")
    parser = DynamicParser("X", header_row=1, data_start_row=2, electrical_start_col=2,
                           bin_col=1, wafer_id_source="single", text_delimiter="comma")
    r = parser.parse(str(p))
    assert r.param_names == ["VF"] and sum(len(w.dies) for w in r.wafers) == 2
