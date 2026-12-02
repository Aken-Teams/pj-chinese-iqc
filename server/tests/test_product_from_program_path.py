# -*- coding: utf-8 -*-
"""Reading the 型號 out of a test-program path or name, without the version.

Four of 無錫's 2026-12 files carry their model only inside a program path or
name, whose last part changes with every program release:

  天狼芯  …\\TESTFILE\\SI-SGPS12N120_CDZ26100001\\SGPS12N120-4DXXX-VDMOS-V1T.pgs
  天狼芯  …\\SIS\\S0809NA\\S0809NA-1200V-V3.tst
  博盛    …\\PM003B_60V_N_NGD_V01\\Debug\\PM003B_60V_N_NGD_V01.dll
  美格纳  P63C1060R19AQ8_08R_R04

Clicking such a cell offered only "the last part", version and all — a model
that becomes a new product at the next release. The stable parts are offered
now, best first, as rules counted from the end so another model reads too.
"""
import re

import pytest

from app.routers.format_wizard import _draft_parser
from app.services.parser.grid import Grid
from app.services.parser.infer import infer_metadata

SGPS = r"C:\AccoTest\STS8202\TESTFILE\SI-SGPS12N120_CDZ26100001\SGPS12N120-4DXXX-VDMOS-V1T.pgs"
SDQE = r"C:\431TT\TEST\SIS\S0809NA\S0809NA-1200V-V3.tst"
BS = r"F:\DDC1020XLS\PM003B_60V_N_NGD_V01\Debug\PM003B_60V_N_NGD_V01.dll"
MGN = "P63C1060R19AQ8_08R_R04"


def _grid(value):
    return Grid([["Program:", value]], ["-"], "-", None, None)


def _options(value, role="product"):
    return infer_metadata(_grid(value), 1, 2, role, data_start_row=99).options


def _best(value):
    return next(o for o in _options(value) if o.recommended)


def _reads(pattern, value):
    m = re.search(pattern, value)
    return m.group(1) if m else None


@pytest.mark.parametrize("value, model", [
    (SGPS, "SI-SGPS12N120"),     # 無錫's own 型號, in the folder name
    (SDQE, "S0809NA"),           # 天狼芯's chip code
    (BS, "PM003B"),              # past the "Debug" folder
    (MGN, "P63C1060R19AQ8"),     # without the _08R_R04 revision
])
def test_the_stable_part_is_recommended(value, model):
    best = _best(value)
    assert best.preview == model
    assert _reads(best.fields["product_id_pattern"], value) == model


@pytest.mark.parametrize("value, other, model", [
    (SGPS, r"C:\AccoTest\STS8202\TESTFILE\SI-SGPS20N065_CDZ27000003\SGPS20N065-4DXXX-VDMOS-V2.pgs",
     "SI-SGPS20N065"),
    (SDQE, r"C:\431TT\TEST\SIS\S0804NA\S0804NA-650V(P)-V4.tst", "S0804NA"),
    (MGN, "P63C1060R19AQ8_09R_R05", "P63C1060R19AQ8"),
])
def test_the_rule_reads_the_next_model_or_revision(value, other, model):
    assert _reads(_best(value).fields["product_id_pattern"], other) == model


def test_the_old_leaf_reading_is_still_offered_but_not_first():
    leaf = next(o for o in _options(SDQE) if o.key == "leaf")
    assert leaf.preview == "S0809NA-1200V-V3" and not leaf.recommended


def test_drives_and_plain_words_are_not_models():
    previews = {o.preview for o in _options(BS)}
    assert "Debug" not in previews and "F:" not in previews


def test_a_plain_product_cell_is_left_alone():
    """莫迅's "MMP7205R" and 绿星's "LV-TG041A-P060M": the whole cell."""
    for value in ("MMP7205R", "LV-TG041A-P060M"):
        assert _best(value).key == "whole"


def test_lot_cells_are_not_given_model_readings():
    assert not any(o.key.startswith("path_") for o in _options(SDQE, role="lot"))


def test_the_parser_reads_what_the_wizard_showed(tmp_path):
    """End to end: the suggested rule on a product cell, through the parser."""
    p = tmp_path / "f.csv"
    rows = ["Program:," + SGPS, "", "SITE,BIN,X,Y,VTH,IGSS", "Lower,,,,1.0,0", "Upper,,,,2.0,80"]
    rows += ["1,1,%d,1,1.5,10" % i for i in range(10)]
    p.write_text("\n".join(rows), encoding="utf-8")
    rule = _best(SGPS).fields["product_id_pattern"]
    res = _draft_parser("T", dict(
        header_row=3, lower_limit_row=4, upper_limit_row=5, data_start_row=6,
        electrical_start_col=5, bin_col=2, x_coord_col=3, y_coord_col=4,
        wafer_id_source="single", product_id_cell="1,2", product_id_pattern=rule)).parse(str(p))
    assert res.product_id == "SI-SGPS12N120"
