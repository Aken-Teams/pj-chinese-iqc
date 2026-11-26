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


def test_detection_still_asks_when_the_name_has_no_number():
    det = _nothing_found()
    _wafer_from_filename(det, "AM267444M.xls")

    assert det.value("wafer_id_source") is None
    assert "wafer_id_source" in det.missing


def test_the_endpoint_answers_for_the_wafer():
    out = infer_filename(FilenameInferRequest(file_name=XSW, role="wafer"), user=None)
    assert out[0]["preview"] == "02"
    assert out[0]["recommended"] is True
    assert re.search(out[0]["fields"]["wafer_id_pattern"], "S1XK101-AM267444M_02").group(1) == "02"
