# -*- coding: utf-8 -*-
"""Reading the wafer number out of the file name, without anyone writing a regex.

XSW ships one wafer per file and never writes its number inside:
S1XK101-AM267444M_02.xls is wafer 02. Detection found no wafer source in the
sheet and left it blank, the user picked 「数据列」 with no column, and the
template read no wafers. Detection now proposes the file name, and the wizard
lists ready-made readings to click.

What must not change: a source found inside the file is never overridden, and
a name with no wafer number still leaves the choice to the user.
"""
import re

from app.routers.format_wizard import FilenameInferRequest, _wafer_from_filename, infer_filename
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.infer import infer_wafer_from_filename
from app.services.parser.layout_detect import Candidate, LayoutDetection

XSW = "S1XK101-AM267444M_02.xls"


def _best(name):
    return next((o for o in infer_wafer_from_filename(name) if o.recommended), None)


def _reads(name):
    """What an upload of `name` gets as its wafer id — the parser's own path."""
    best = _best(name)
    parser = DynamicParser.__new__(DynamicParser)
    parser.WAFER_ID_SOURCE = best.fields["wafer_id_source"]
    parser.WAFER_ID_PATTERN = best.fields["wafer_id_pattern"]
    return parser._file_wafer_id(None, "/uploads/" + name)


# ---------------------------------------------------------------------------
# The options
# ---------------------------------------------------------------------------

def test_xsw_reads_the_number_at_the_end():
    best = _best(XSW)
    assert best.preview == "02"
    assert best.fields["wafer_id_source"] == "filename"
    assert best.fields["wafer_id_pattern"] == r"_(\d+)"
    assert _reads(XSW) == "02"


def test_every_wafer_of_the_lot_reads_its_own_number():
    for n in ("01", "02", "25"):
        assert _reads("S1XK101-AM267444M_%s.xls" % n) == n


def test_a_browser_copy_suffix_is_not_the_wafer():
    """Downloaded twice, the sample became S1XK101-AM267444M_02(1).XLS."""
    assert _best("S1XK101-AM267444M_02(1).XLS").preview == "02"
    assert _reads("S1XK101-AM267444M_02(1).XLS") == "02"
    assert _reads("S1XK101-AM267444M_03 (2).xls") == "03"


def test_an_earlier_underscore_number_gets_an_anchored_rule():
    """`_(\\d+)` would take 123 here; the rule must reach the end instead."""
    best = _best("ABC_123-X_02.xls")
    assert best.preview == "02"
    assert best.fields["wafer_id_pattern"] != r"_(\d+)"
    assert _reads("ABC_123-X_02.xls") == "02"


def test_a_number_before_a_fixed_word():
    """N84263-002-Data.xls: wafer 002, followed by a word every file carries."""
    best = _best("N84263-002-Data.xls")
    assert best.preview == "002"
    assert _reads("N84263-002-Data.xls") == "002"
    assert _reads("N84263-015-Data.xls") == "015"
    assert _reads("N84263-002-Data(1).xls") == "002"


def test_the_model_code_is_not_the_wafer():
    """N84263 carries digits but is not a numeric segment."""
    assert _best("N84263-Data.xls") is None


def test_a_hyphen_works_like_an_underscore():
    assert _reads("H2XR46.1-07.csv") == "07"


def test_a_labelled_wafer_number_wins():
    """無錫's names label every part: …批号FA5Z-3372，号001."""
    name = "供应商：新洁能，型号NCETSG340KAA, 批号FA5Z-3372，号001.TXT"
    assert _best(name).preview == "001"
    assert _reads(name) == "001"


def test_the_lot_number_is_not_taken_for_the_wafer():
    """号 after 批 is the lot's; 批号123 alone says nothing of the wafer."""
    assert infer_wafer_from_filename("批号123.xls") == []


def test_a_name_with_no_wafer_number_offers_nothing():
    assert infer_wafer_from_filename("AM267444M.xls") == []
    # A date is not a wafer number.
    assert infer_wafer_from_filename("CP_20261126.xls") == []


def test_rules_stay_usable_in_the_browser_preview():
    """The wizard previews a rule with JavaScript's RegExp: no inline flags."""
    for name in (XSW, "ABC_123-X_02.xls", "S1XK101-AM267444M_02(1).XLS",
                 "供应商：新洁能，型号X, 批号Y，号001.TXT"):
        for o in infer_wafer_from_filename(name):
            rule = o.fields["wafer_id_pattern"]
            for allowed in ("(?:", "(?<!", "(?="):
                rule = rule.replace(allowed, "")
            assert "(?" not in rule


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def _nothing_found():
    det = LayoutDetection()
    det.fields["wafer_id_source"] = Candidate(None, 0.0, "檔案內找不到任何片號來源")
    det.warnings.append("檔案中找不到片號（Wafer ID）。請選擇來源：從檔名擷取、指定儲存格，或將整份檔案視為單一片。")
    det.missing.append("wafer_id_source")
    return det


def test_detection_proposes_the_file_name():
    det = _nothing_found()
    _wafer_from_filename(det, XSW)

    assert det.value("wafer_id_source") == "filename"
    assert det.value("wafer_id_pattern") == r"_(\d+)"
    assert "wafer_id_source" not in det.missing
    assert not any("請選擇來源" in w for w in det.warnings)
    assert any("02" in w for w in det.warnings)


def test_detection_never_overrides_a_source_in_the_file():
    det = LayoutDetection()
    det.fields["wafer_id_source"] = Candidate("column", 0.95, "資料列中有片號欄位")
    det.fields["wafer_id_col"] = Candidate(1, 0.95, "")
    _wafer_from_filename(det, XSW)

    assert det.value("wafer_id_source") == "column"
    assert det.fields.get("wafer_id_pattern") is None


def test_no_number_anywhere_falls_back_to_one_wafer_per_file():
    # Users do not come back to fill an empty wafer source (杰利, 2026-12), so
    # rather than a template that parses nothing, the file is taken as one
    # wafer - with a warning saying so.
    det = _nothing_found()
    _wafer_from_filename(det, "AM267444M.xls")

    assert det.value("wafer_id_source") == "single"
    assert det.fields["wafer_id_source"].confidence < 0.5
    assert "wafer_id_source" not in det.missing
    assert any("當作整份檔案是一片" in w for w in det.warnings)
    assert not any("請選擇來源" in w for w in det.warnings)


def test_the_endpoint_answers_for_the_wafer():
    out = infer_filename(FilenameInferRequest(file_name=XSW, role="wafer"), user=None)
    assert out[0]["preview"] == "02"
    assert out[0]["recommended"] is True
    assert re.search(out[0]["fields"]["wafer_id_pattern"], "S1XK101-AM267444M_02").group(1) == "02"


# ---------------------------------------------------------------------------
# The lot ahead of the wafer: 广闳's CGNFP7-01_1992_9960_1341.xls
# ---------------------------------------------------------------------------

GH = "CGNFP7-01_1992_9960_1341.xls"


def _lot_best(name):
    from app.services.parser.infer import infer_from_filename
    return next((o for o in infer_from_filename(name, "lot") if o.recommended), None)


def test_the_lot_is_what_comes_before_the_wafer():
    best = _lot_best(GH)
    assert best.preview == "CGNFP7"
    # A rule, not the literal: the next lot must read too.
    assert "CGNFP7" not in best.fields["lot_id_filename_pattern"]
    pattern = best.fields["lot_id_filename_pattern"]
    for name, lot in ((GH, "CGNFP7"), ("CGNFP8-12_2001_9960_1402.xls", "CGNFP8"),
                      ("H2XR46.1-03.csv", "H2XR46.1")):
        stem = name.rsplit(".", 1)[0]
        assert re.search(pattern, stem).group(1) == lot


def test_the_parser_reads_lot_and_wafer_from_the_name(tmp_path):
    from app.routers.format_wizard import _draft_parser
    p = tmp_path / GH.replace(".xls", ".csv")   # CSV text; the stem is what the rules read
    rows = ["SITE_NO,DUT_NO,DUT_PASS,SW_BIN,T_TIME,X,Y,DATA_NUM,VGS(TH),IGSSF", ""]
    rows += ["%d,%d,True,1,600,%d,1,10,1.85,1.2" % (i % 4 + 1, i, i) for i in range(1, 11)]
    p.write_text("\n".join(rows), encoding="utf-8")
    res = _draft_parser("GH", dict(
        header_row=1, data_start_row=3, electrical_start_col=9, bin_col=4, x_coord_col=6,
        y_coord_col=7, wafer_id_source="filename", wafer_id_pattern=r"-(\d+)",
        lot_id_filename_pattern=_lot_best(GH).fields["lot_id_filename_pattern"])).parse(str(p))
    assert res.lot_id == "CGNFP7"
    assert [w.wafer_id for w in res.wafers] == ["01"]


def test_a_labelled_lot_still_wins():
    """無錫's own naming states it: …批号FA5Z-3372，号001."""
    assert _lot_best("供应商：新洁能，型号NCETSG340KAA, 批号FA5Z-3372，号001.TXT").preview == "FA5Z-3372"


def test_a_name_without_lot_and_wafer_offers_no_rule():
    assert _lot_best("AM267444M.xls") is None
    assert _lot_best("S1XK101-AM267444M_02.xls") is None   # XSW: no "-NN" after the first token


def test_detection_takes_the_lot_from_the_name_only_when_the_file_has_none():
    from app.routers.format_wizard import _lot_from_filename
    det = LayoutDetection()
    _lot_from_filename(det, GH)
    assert re.search(det.value("lot_id_filename_pattern"), "CGNFP7-01_1992_9960_1341").group(1) == "CGNFP7"

    found = LayoutDetection()
    found.fields["lot_id_cell"] = Candidate("4,2", 0.9, "")
    _lot_from_filename(found, GH)
    assert found.fields.get("lot_id_filename_pattern") is None
