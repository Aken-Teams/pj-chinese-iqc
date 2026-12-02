# -*- coding: utf-8 -*-
"""Wafer ids written the way 無錫's newer vendors write them.

Detection knew "Wafer ID" / "Wafer number" / 片號 labels. Three 無錫 samples
(2026-12) carry the wafer under other names, and each fell through to "找不到
片號" for the user to click by hand:

  博盛    Serial ID:                 CGLRX0-01   (lot CGLRX0 on its own row)
  美格纳  Datalog for SubLot Number:  01
  绿星    LOT ID:                    CGMAB1-01   (lot and wafer in one cell)

The 绿星 case also needs the lot trimmed, or every wafer becomes its own lot.
"""
import pytest

from app.services.parser.grid import open_grid
from app.services.parser.layout_detect import detect_layout

# A die block big enough to read as data: a header, two limit rows, 40 dies.
DATA = (["TestNo,SiteNo,Bin,Time,X,Y,VTH,IGSS,IDSS,BVDSS,RDSON,VF",
         "Lower Limit,,,,,,1.0,0,0,600,10,0.5",
         "Upper Limit,,,,,,2.0,100,50,800,20,1.2"]
        + ["%d,%d,%d,10,%d,%d,%.3f,%.1f,%.1f,%.1f,%.2f,%.3f"
           % (i, i % 4 + 1, 1 if i % 9 else 3, i % 8, i // 8,
              1.5 + i / 1000, 10 + i % 7, 5 + i % 3, 700 + i, 15 + i / 100, 0.8 + i / 1000)
           for i in range(1, 41)])


def _grid(tmp_path, head, name="sample.csv"):
    p = tmp_path / name
    p.write_text("\n".join(head + [""] + DATA) + "\n", encoding="utf-8")
    return open_grid(str(p))


def _wafer(det):
    return (det.value("wafer_id_source"), det.value("wafer_id_label"), det.value("wafer_id_pattern"))


def test_bosheng_serial_id_tail_is_the_wafer(tmp_path):
    det = detect_layout(_grid(tmp_path, ["TestMachine:,STT-04", "Lot:,CGLRX0", "Serial ID:,CGLRX0-01"]))
    assert _wafer(det) == ("label", "Serial ID", r"-(\d+)$")
    assert "wafer_id_source" not in det.missing
    # Lot is on its own row: nothing to trim.
    assert det.value("lot_id_pattern") is None


def test_magnachip_sublot_number_is_the_wafer(tmp_path):
    det = detect_layout(_grid(tmp_path, ["Datalog for Lot Number,KQ09893",
                                         "Datalog for SubLot Number,01"]))
    assert _wafer(det) == ("label", "SubLot Number", None)


def test_lvxing_lot_id_carries_both(tmp_path):
    det = detect_layout(_grid(tmp_path, ["Device Name:,LV-TG041A-P060", "LOT ID:,CGMAB1-01"]))
    assert _wafer(det) == ("label", "LOT ID", r"-(\d+)$")
    assert det.value("lot_id_pattern") == r"^(.*)-\d+$"


def test_parsed_lot_and_wafer_come_apart(tmp_path):
    """End to end: the template detection proposes reads lot CGMAB1, wafer 01."""
    from app.routers.format_wizard import _draft_parser, _template_from
    grid = _grid(tmp_path, ["Device Name:,LV-TG041A-P060", "LOT ID:,CGMAB1-01"])
    det = detect_layout(grid)
    tpl = _template_from(det, grid, "sample.csv")
    # The die block's own layout is not what is under test here.
    tpl.update(header_row=4, lower_limit_row=5, upper_limit_row=6, data_start_row=7,
               electrical_start_col=7, bin_col=3, x_coord_col=5, y_coord_col=6)
    res = _draft_parser("TEST", tpl).parse(str(tmp_path / "sample.csv"))
    assert res.lot_id == "CGMAB1"
    assert [w.wafer_id for w in res.wafers] == ["01"]


def test_a_real_wafer_label_still_wins(tmp_path):
    det = detect_layout(_grid(tmp_path, ["LOT ID:,CGMAB1-01", "Wafer ID:,07"]))
    assert _wafer(det) == ("label", "Wafer ID", None)
    assert det.value("lot_id_pattern") is None


def test_a_lot_without_a_tail_is_not_a_wafer(tmp_path):
    """天狼芯's "Lot Name 12692701" says nothing of the wafer."""
    det = detect_layout(_grid(tmp_path, ["Lot:,CGLRX0"]))
    assert det.value("wafer_id_source") is None
    assert "wafer_id_source" in det.missing


@pytest.mark.parametrize("value", ["2026-11-03", "AB-1234"])
def test_dates_and_long_codes_are_not_wafer_tails(tmp_path, value):
    det = detect_layout(_grid(tmp_path, ["LOT ID:,%s" % value]))
    assert det.value("wafer_id_source") is None
