# -*- coding: utf-8 -*-
"""Statistics a tester writes under the dies are not dies.

廣閎's pass sheet ends with "Pass 2738", "Yiled 99.92701" (sic), Max, Min,
Mean and Stdv. Counted as dies they made 2,740 dies 2,746 and the yield
99.71% for the file's own 99.93%; 創圓 ends with AVE: / MAX: / MIN: / STDEV:.
"""
from app.services.parser.dynamic_parser import DynamicParser


def _csv(tmp_path, rows):
    p = tmp_path / "f.csv"
    p.write_text("\n".join(",".join(map(str, r)) for r in rows) + "\n", encoding="utf-8")
    return str(p)


HEAD = ["SITE", "BIN", "X", "Y", "VF", "IR"]
DIES = [[1, 1, 10, 1, 0.70, 0.01], [2, 1, 11, 1, 0.71, 0.02], [3, 5, 12, 1, 0.90, 0.03]]


def _parser(**kw):
    base = dict(header_row=1, data_start_row=2, electrical_start_col=5, bin_col=2,
                x_coord_col=3, y_coord_col=4, wafer_id_source="single")
    base.update(kw)
    return DynamicParser(vendor_code="GH", **base)


def test_gh_summary_rows_are_not_dies(tmp_path):
    path = _csv(tmp_path, [HEAD, *DIES,
                           ["Pass", 2, "", "", "", ""], ["Yiled", 66.67, "", "", "", ""],
                           ["Max", "", "", "", 0.90, 0.03], ["Min", "", "", "", 0.70, 0.01],
                           ["Mean", "", "", "", 0.77, 0.02], ["Stdv", "", "", "", 0.1, 0.01]])
    w = _parser().parse(path).wafers[0]
    assert (w.gross_die, w.bin1_count) == (3, 2)
    assert _parser().preview(path)["junkRows"] == 0


def test_a_die_with_coordinates_is_kept_whatever_its_first_cell_says(tmp_path):
    path = _csv(tmp_path, [HEAD, *DIES, ["Pass", 1, 13, 1, 0.72, 0.01]])
    assert _parser().parse(path).wafers[0].gross_die == 4


def test_without_coordinates_pass_in_the_first_column_is_a_die(tmp_path):
    head = ["RESULT", "BIN", "VF", "IR"]
    path = _csv(tmp_path, [head, ["PASS", 1, 0.7, 0.01], ["PASS", 1, 0.7, 0.01], ["FAIL", 5, 0.9, 0.3],
                           ["AVE:", 0, 0.77, 0.1], ["STDEV:", 0, 0.1, 0.1]])
    p = DynamicParser(vendor_code="CY", header_row=1, data_start_row=2, electrical_start_col=3,
                      bin_col=2, wafer_id_source="single")
    w = p.parse(path).wafers[0]
    assert (w.gross_die, w.bin1_count) == (3, 2)
