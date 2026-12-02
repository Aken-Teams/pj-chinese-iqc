# -*- coding: utf-8 -*-
"""Layout detection on 無錫's 2026-12 batch, after it was made to read them.

Three of the nine files were read wrong by detection and had to be fixed by
hand in the wizard:

  天狼芯 SI-SGPS12N120  dies start at row 167, after 140-odd rows of site and
                       bin statistics; detection looked at 120 rows and took
                       the 13-row bin table for the data.
  莫迅 RDWK1DAAM       limits written "LowLimit"/"UpLimit" were not known, so
                       the Min/Max statistics rows below were taken instead;
                       and its "Product | … | Lot Number | L03499" metadata
                       rows were read as column headers, naming column 6 the
                       wafer and the lot.
  绿星 TG041A-P060M    (regression guard) an unmeasured die writes "Untest"
                       across its row and cut the die block in two once the
                       scan reached past it.

Each case asserts what the parser then reads, not just the row numbers.
"""
import os

import pytest

from app.routers.format_wizard import _draft_parser, _template_from
from app.services.parser.grid import open_grid
from app.services.parser.layout_detect import detect_layout

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "無錫",
                   "CP data 模板--无锡", "CP data 模板--无锡")


def _file(key):
    if not os.path.isdir(DIR):
        pytest.skip("無錫 2026-12 samples not available")
    hit = next((n for n in os.listdir(DIR) if key in n), None)
    if not hit:
        pytest.skip("%s sample not available" % key)
    return os.path.join(DIR, hit)


def _detect(key):
    path = _file(key)
    grid = open_grid(path)
    det = detect_layout(grid)
    tpl = _template_from(det, grid, os.path.basename(path))
    return tpl, _draft_parser("T", tpl).parse(path)


def _dies(res):
    return sum(len(w.dies) for w in res.wafers)


def test_dies_after_a_long_summary_are_found():
    tpl, res = _detect("SGPS12N120")
    assert (tpl["header_row"], tpl["data_start_row"]) == (149, 167)
    assert (tpl["lower_limit_row"], tpl["upper_limit_row"]) == (151, 152)
    assert (len(res.wafers), _dies(res), len(res.param_names)) == (1, 1011, 14)


def test_uplimit_lowlimit_beat_min_max_statistics():
    tpl, _ = _detect("RDWK1DAAM")
    assert (tpl["lower_limit_row"], tpl["upper_limit_row"]) == (17, 18)


def test_metadata_pairs_are_not_column_headers():
    tpl, res = _detect("RDWK1DAAM")
    assert tpl["electrical_start_col"] == 6
    assert "wafer_id_col" not in tpl and "lot_id_col" not in tpl
    assert (len(res.wafers), _dies(res), res.lot_id) == (1, 1240, "L03499")


def test_an_unmeasured_die_does_not_split_the_block():
    tpl, res = _detect("TG041A-P060M")
    assert (tpl["header_row"], tpl["data_start_row"]) == (19, 30)
    assert (_dies(res), res.lot_id) == (960, "CGMAB1")


@pytest.mark.parametrize("key, wafers, dies", [
    ("PM003B-NFVS", 1, 680),
    ("PMW60R1908N", 1, 1714),
    ("SI-SDQE05B12B", 1, 4899),
    ("CRMBL06V012AY", 22, 4576),
])
def test_the_rest_of_the_batch_still_reads(key, wafers, dies):
    _, res = _detect(key)
    assert (len(res.wafers), _dies(res)) == (wafers, dies)
