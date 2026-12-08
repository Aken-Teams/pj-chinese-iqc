# -*- coding: utf-8 -*-
"""Phenitec (岡山's answer, 2026-12): bins "12P" / "23F" - the last letter
decides; one file is a day's delivery, several lots and models, each block of
the file with its own header and limits."""
import glob
import os

import pytest

from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.grid import open_grid
from app.services.parser.layout_detect import detect_layout

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data", "CP格式問題回覆",
                   "CP格式問題回覆", "Phenitec CP data")
TR = os.path.join(DIR, "20261127PJT_Tr----_O00001_5_ChipData.csv")
pytestmark = pytest.mark.skipif(not os.path.exists(TR), reason="samples missing")


def _template():
    det = detect_layout(open_grid(TR))
    f = {k: getattr(v, "value", v) for k, v in det.fields.items()}
    keep = DynamicParser.__init__.__code__.co_varnames
    return f, (lambda: DynamicParser("PHENITEC", **{k: v for k, v in f.items() if k in keep and v is not None}))


def test_detection():
    f, _ = _template()
    assert (f["pass_rule"], f["pass_col"], f["pass_value"]) == ("suffix", 7, "P")
    assert (f["lot_id_col"], f["product_id_col"], f["product_id_pattern"]) == (3, 2, r"^(\S+)")


def test_one_file_many_lots():
    _, make = _template()
    lots = {(r.product_id, r.lot_id): r for r in make().parse_all(TR)}
    assert len(lots) == 7
    r = lots[("C5955N23", "6ACW-9613-01")]
    assert (len(r.wafers), sum(w.gross_die for w in r.wafers), sum(w.bin1_count for w in r.wafers)) == (48, 1920, 1918)
    assert ("6B016A23-25", "6ADW-8863") in lots          # model = Device's first word


def test_each_block_keeps_its_own_tests_and_limits():
    _, make = _template()
    di = os.path.join(DIR, "20261204PJT_Di5---_O00003_5_ChipData.csv")
    lots = {(r.product_id, r.lot_id): r for r in make().parse_all(di)}
    a = {s.param_name: (s.lower_limit, s.upper_limit) for s in lots[("5DD36MGB", "6ACX-0056")].cp_specs}
    b = {s.param_name: (s.lower_limit, s.upper_limit) for s in lots[("5DD02MGB", "6ACX-0620")].cp_specs}
    assert a["VF 1"] == (200.0, 600.0) and b["VF1"] == (300.0, 670.0)
    assert len(a) == 7


def test_all_samples_read_with_one_template():
    _, make = _template()
    total = 0
    for path in glob.glob(os.path.join(DIR, "*.csv")):
        for r in make().parse_all(path):
            assert r.lot_id and r.lot_id != "LotNo" and r.product_id
            assert r.param_names and all(w.gross_die for w in r.wafers)
            total += 1
    assert total == 56


def test_failed_die_keeps_its_bin_code():
    _, make = _template()
    di = os.path.join(DIR, "20261204PJT_Di5---_O00003_5_ChipData.csv")
    bins = {d.bin for r in make().parse_all(di) for w in r.wafers for d in w.dies}
    assert 1 in bins and {3, 4, 5, 8} <= bins        # 03F / 04F / 05F / 08F
