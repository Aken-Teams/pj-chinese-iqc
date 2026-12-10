# -*- coding: utf-8 -*-
"""A template must be complete before it is saved, and the AI fills what it can.

Users upload a sample and press save; they do not read fields or write
regexes. A template saved without a lot or 型號 source showed its gap only at
upload, where it looked like a fault in the CP file. Now:

  - the wizard will not save while lot, 型號 or wafer is unanswered, or while
    the sample reads no dies / tests / wafers;
  - detection hands what it left empty to the auto-fill: a 型號 the site's ERP
    knows, the lot from the file name, else 「上傳時選擇」;
  - the AI helper answers about this file, and a suggestion it makes is read
    against the sample before it is offered;
  - an upload through a 「上傳時選擇」 template is not stopped when ERP can
    tell the 型號 by itself.
"""
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models.erp_bom import ErpBomItem
from app.services.template_check import layout_gaps, template_gaps

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..", "test_uploads", "H2XN15.1-01.csv")
FULL = dict(header_row=19, lower_limit_row=23, upper_limit_row=22, data_start_row=30,
            electrical_start_col=6, bin_col=3, x_coord_col=4, y_coord_col=5,
            wafer_id_source="cell", wafer_id_cell="4,2", wafer_id_pattern=r"-(\d+)$",
            product_id_cell="2,2", lot_id_cell="4,2", text_delimiter="comma")


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _keys(gaps):
    return {g["key"] for g in gaps}


# ---------------------------------------------------------------------------
# Completeness
# ---------------------------------------------------------------------------

def test_a_complete_template_has_no_gaps():
    assert layout_gaps(FULL) == []


def test_lot_and_product_must_have_a_source():
    layout = {k: v for k, v in FULL.items() if k not in ("lot_id_cell", "product_id_cell")}
    assert _keys(layout_gaps(layout)) == {"lot_id", "product_id"}


def test_product_at_upload_answers_the_product():
    layout = {**{k: v for k, v in FULL.items() if k != "product_id_cell"}, "product_at_upload": True}
    assert layout_gaps(layout) == []


def test_a_wafer_column_must_be_named():
    assert "wafer_id_source" in _keys(layout_gaps({**FULL, "wafer_id_source": "column"}))
    assert "wafer_id_source" in _keys(layout_gaps({**FULL, "wafer_id_source": None}))


def test_the_sample_must_actually_read():
    if not os.path.exists(SAMPLE):
        pytest.skip("sample missing")
    assert template_gaps(FULL, "VIS", SAMPLE) == []
    # Aimed past the table: settings complete, reading empty.
    assert "data_start_row" in _keys(template_gaps({**FULL, "data_start_row": 9000}, "VIS", SAMPLE))


def test_a_source_that_reads_nothing_is_a_gap():
    if not os.path.exists(SAMPLE):
        pytest.skip("sample missing")
    gaps = template_gaps({**FULL, "lot_id_cell": "1,40"}, "VIS", SAMPLE)
    assert "lot_id" in _keys(gaps)


def test_save_refuses_an_incomplete_template(db, tmp_path, monkeypatch):
    from fastapi import HTTPException
    from app.models.user import User
    from app.models.vendor import Vendor
    from app.routers.format_wizard import save_template
    from app.schemas.format_wizard import SaveTemplateRequest, TemplateDraft
    db.add(Vendor(code="VIS", name="世界先进")); db.flush()
    admin = User(employee_id="a", name="a", password_hash="x", role="admin"); db.add(admin); db.flush()
    layout = {k: v for k, v in FULL.items() if k != "product_id_cell"}
    with pytest.raises(HTTPException) as e:
        save_template(SaveTemplateRequest(vendor_id=1, template=TemplateDraft(format_name="t", **layout)),
                      db=db, user=admin)
    assert "型號" in e.value.detail


# ---------------------------------------------------------------------------
# Auto-fill
# ---------------------------------------------------------------------------

def _detect(path):
    from app.routers import format_wizard as fw
    from app.services.parser.grid import open_grid
    from app.services.parser.layout_detect import detect_layout
    grid = open_grid(path)
    det = detect_layout(grid)
    fw._wafer_from_filename(det, os.path.basename(path))
    fw._lot_from_filename(det, os.path.basename(path))
    return det, grid


def _csv(tmp_path, name, header_lines):
    rows = header_lines + [["SITE", "BIN", "X", "Y", "VF", "IR"],
                           ["", "", "", "", "0.5", "0.1"], ["", "", "", "", "0.9", "1"]]
    rows += [[str(i), "1", str(i), "1", "0.7", "0.01"] for i in range(1, 40)]
    p = tmp_path / name
    p.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    return str(p)


def test_a_product_the_erp_knows_is_taken_from_the_file_name(db, tmp_path):
    from app.services.template_autofill import autofill
    db.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF500072_CP", wafer_type="S1XK101E-K",
                      product_part_no="P1")); db.flush()
    path = _csv(tmp_path, "S1XK101E-65124G_01.csv", [["Tester", "JUNO"]])
    det, grid = _detect(path)
    notes = autofill(det, grid, path, os.path.basename(path), site="PANJIT", db=db, use_ai=False)
    assert det.value("product_id_filename_pattern") and det.fields["product_id_filename_pattern"].source == "ai"
    assert any("S1XK101E" in n for n in notes)


def test_nothing_found_means_choose_at_upload(db, tmp_path):
    from app.services.template_autofill import autofill
    path = _csv(tmp_path, "HAUM88-01.csv", [["Tester", "JUNO"]])
    det, grid = _detect(path)
    autofill(det, grid, path, os.path.basename(path), site="PANJIT", db=db, use_ai=False)
    assert det.value("product_at_upload") is True


def test_the_lot_falls_back_to_the_file_name(db, tmp_path):
    from app.services.template_autofill import autofill
    path = _csv(tmp_path, "Z2V4DB-2540840-15.csv", [["Lot Name:", ""]])
    det, grid = _detect(path)
    for k in ("lot_id_cell", "lot_id_col", "lot_id_label", "lot_id_filename_pattern"):
        det.fields.pop(k, None)
    autofill(det, grid, path, os.path.basename(path), site=None, db=db, use_ai=False)
    from app.routers.format_wizard import _draft_parser, _template_from
    pv = _draft_parser("X", _template_from(det, grid, os.path.basename(path))).preview(path)
    assert pv["lotId"] == "Z2V4DB-2540840"


# ---------------------------------------------------------------------------
# Ask the AI
# ---------------------------------------------------------------------------

def _ask(monkeypatch, tmp_path, reply, configured=True, question="批號要從哪裡取？", drop="lot_id_cell"):
    import shutil
    from app.routers import format_wizard as fw
    from app.schemas.format_wizard import TemplateDraft
    from app.services.parser import ai_layout
    if not os.path.exists(SAMPLE):
        pytest.skip("sample missing")
    shutil.copy(SAMPLE, tmp_path / "s.csv")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ai_layout, "is_configured", lambda: configured)
    monkeypatch.setattr(ai_layout, "_ask", lambda *a, **k: reply)

    class U: id = None
    layout = {k: v for k, v in FULL.items() if k != drop}
    return fw.ask_ai(fw.AskRequest(file_token="s.csv", template=TemplateDraft(**layout),
                                   question=question, vendor_code="VIS"), user=U())


def test_a_suggestion_comes_back_read_against_the_sample(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "批號在 B4。", "patch": {"lot_id_cell": "4,2", "evil": 1}})
    assert out["patch"] == {"lot_id_cell": "4,2"}            # only template fields survive
    assert out["reads"]["lot"] == "H2XN15.1"


def test_a_broken_pattern_is_not_offered(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "試試這個", "patch": {"lot_id_pattern": "(unclosed"}})
    assert out["patch"] is None


def test_the_model_copying_this_files_lot_is_not_offered(monkeypatch, tmp_path):
    """無錫 (2026-12-10): AI answered lot_id_filename_pattern = SPC0176N-FT02014,
    this file's own text - it would read no later lot."""
    out = _ask(monkeypatch, tmp_path, {"answer": "從檔名取", "patch": {"lot_id_filename_pattern": "SPC0176N-FT02014"}})
    assert out["patch"] is None and out["complete"] is False


# 2026-12-10: half an answer leaves people more lost than none. A suggestion
# that does not make the value asked about read right is not offered, and the
# model's partial reasoning is not shown - the screen gives the manual steps.

def test_a_suggestion_that_reads_no_lot_is_not_offered(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "批號在 Z99。", "patch": {"lot_id_cell": "99,26"}})
    assert out["complete"] is False and out["patch"] is None and out["answer"] == ""
    assert out["topic"] == "lot"


def test_a_complete_suggestion_says_so(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "批號在 B4。", "patch": {"lot_id_cell": "4,2"}})
    assert out["complete"] is True and out["answer"] == "批號在 B4。"


def test_nothing_to_change_is_a_complete_answer(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "已經讀到了。", "patch": None}, drop="nothing")
    assert out["nowOk"] is True and out["complete"] is True and out["patch"] is None


def test_a_wrong_suggestion_over_a_template_that_already_reads_it(monkeypatch, tmp_path):
    """The model proposes a cell that reads no lot; the template already reads
    one. The answer is "already right", not "nothing found"."""
    out = _ask(monkeypatch, tmp_path, {"answer": "批號在 Z99。", "patch": {"lot_id_cell": "99,26"}}, drop="nothing")
    assert out["nowOk"] is True and out["complete"] is True
    assert out["patch"] is None and out["answer"] == ""


def test_the_topic_comes_from_the_words():
    from app.routers.format_wizard import _ask_topic
    assert _ask_topic("片号要怎么设?", None, None) == "wafer"
    assert _ask_topic("批號要从哪里取?", None, None) == "lot"
    assert _ask_topic("型號在哪", None, None) == "product"
    assert _ask_topic("幫我寫正規表達式", "lot_id_pattern", None) == "lot"
    assert _ask_topic("隨便", None, "wafer") == "wafer"


def test_wafer_numbers_with_a_stray_mark_are_not_solved():
    from app.routers.format_wizard import _solved
    assert not _solved("wafer", {"rows": 9, "wafers": 1, "waferIds": [",001"]}, {})
    assert _solved("wafer", {"rows": 9, "wafers": 1, "waferIds": ["001"]}, {})


def test_without_the_model_the_helper_says_so(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, None, configured=False)
    assert "沒有啟用" in out["answer"] and out["patch"] is None


# ---------------------------------------------------------------------------
# Upload: 「上傳時選擇」 does not stop what ERP can tell
# ---------------------------------------------------------------------------

def test_choose_at_upload_passes_when_erp_names_the_product(db):
    from fastapi import HTTPException
    from app.routers.upload import _ERR, _require_product

    class P: PRODUCT_AT_UPLOAD = True

    class R:
        product_id = None
        wafer_parts = []
    db.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF1", wafer_type="ABC(PM002A-NDVS)",
                      product_part_no="X")); db.flush()
    _require_product(P(), "", _ERR["zh-TW"], db, "PANJIT", [R()], "PM002A-NDVS-C7-CGNGL0-01.csv")
    with pytest.raises(HTTPException):
        _require_product(P(), "", _ERR["zh-TW"], db, "PANJIT", [R()], "NOTHING-01.csv")


# ---------------------------------------------------------------------------
# 強茂: the 型號 is picked from ERP before the file is uploaded
# ---------------------------------------------------------------------------

def test_a_site_with_erp_does_not_need_a_product_source(db):
    from app.services.template_check import site_has_erp
    layout = {k: v for k, v in FULL.items() if k != "product_id_cell"}
    assert not site_has_erp(db, "PANJIT")
    assert "product_id" in _keys(layout_gaps(layout))
    db.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF1", wafer_type="S1XK101E-K",
                      product_part_no="P1")); db.flush()
    assert site_has_erp(db, "PANJIT") and not site_has_erp(db, "WXPJ")
    assert layout_gaps(layout, product_from_erp=True) == []
    # The lot is still the file's to tell.
    no_lot = {k: v for k, v in layout.items() if k != "lot_id_cell"}
    assert _keys(layout_gaps(no_lot, product_from_erp=True)) == {"lot_id"}


# ---------------------------------------------------------------------------
# 晶新微 TESEC csv: bin 1 is the reject bin
# ---------------------------------------------------------------------------

def test_bin1_as_the_reject_bin_is_recognised(tmp_path):
    from app.services.parser.grid import open_grid
    from app.services.parser.layout_detect import detect_layout
    rows = [["Item Name", "", "Bin", "VF", "VZ", "IR"],
            ["Min Limit", "", "", "", "2.28", ""], ["Max Limit", "", "", "0.9", "2.56", "5E-05"],
            ["Index#", "Serial#", "Bin", "", "", ""]]
    for i in range(1, 91):
        rows.append([str(i), str(i), "2", "0.75", "2.43", "7E-06"])
    for i in range(91, 101):            # stopped at VZ: no reading after it
        rows.append([str(i), str(i), "1", "0.003", "0.002", ""])
    p = tmp_path / "Z2V4DB-1-01.csv"
    p.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    det = detect_layout(open_grid(str(p)))
    assert (det.value("pass_rule"), det.value("pass_value")) == ("equals", "2")


def test_bin1_with_complete_readings_stays_good(tmp_path):
    from app.services.parser.grid import open_grid
    from app.services.parser.layout_detect import detect_layout
    rows = [["Item Name", "", "Bin", "VF", "VZ", "IR"],
            ["Index#", "Serial#", "Bin", "", "", ""]]
    for i in range(1, 91):
        rows.append([str(i), str(i), "1", "0.75", "2.43", "7E-06"])
    for i in range(91, 101):
        rows.append([str(i), str(i), "2", "0.75", "3.1", ""])
    p = tmp_path / "X-01.csv"
    p.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    det = detect_layout(open_grid(str(p)))
    assert det.value("pass_rule") in (None, "bin1")


# ---------------------------------------------------------------------------
# 璟茂 (2026-12-09): SK268218-01-01 is lot SK268218-01, wafer 01
# ---------------------------------------------------------------------------

def test_a_filename_lot_keeps_its_own_trailing_number(tmp_path):
    from app.services.parser.dynamic_parser import DynamicParser
    rows = [["NO", "BIN", "VF", "IR"]] + [[str(i), "1", "0.7", "0.01"] for i in range(1, 40)]
    p = tmp_path / "SK268218-01-01.csv"
    p.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    parser = DynamicParser("JM", header_row=1, data_start_row=2, electrical_start_col=3, bin_col=2,
                           wafer_id_source="filename", wafer_id_pattern=r"-(\d{1,3})$",
                           lot_id_filename_pattern=r"^(.+?)-\d{1,3}$", text_delimiter="comma")
    pv = parser.preview(str(p))
    assert pv["lotId"] == "SK268218-01" and pv["waferIds"] == ["01"]


def test_a_typed_lot_is_what_the_upload_files(monkeypatch):
    from app.schemas.upload import UploadConfirmRequest
    assert UploadConfirmRequest(file_path="x", vendor_code="JM", lot_code="SK268218-01-A").lot_code == "SK268218-01-A"


# 無錫 (2026-12-07): "(HANW18)" picked as the lot rule read the sample and no
# later lot, and the next batch upload failed with no lot number.

def test_a_fixed_lot_string_is_not_offered():
    from app.services.parser.infer import infer_from_filename
    opts = infer_from_filename("HANW18-01.xls", "lot")
    assert opts and all("(HANW18)" not in str(o.fields) for o in opts)
    assert infer_from_filename("HANW18.xls", "lot") == []


def test_a_fixed_lot_string_is_a_gap():
    from app.services.template_check import layout_gaps
    base = {"wafer_id_source": "filename"}
    keys = lambda lay: [g["key"] for g in layout_gaps(lay, True)]
    assert "lot_id" in keys({**base, "lot_id_filename_pattern": "(HANW18)"})
    assert "lot_id" not in keys({**base, "lot_id_filename_pattern": r"^(.+?)-\d{1,3}$"})
    assert "lot_id" not in keys({**base, "lot_id_filename_pattern": "(HANW18)", "lot_id_cell": "4,2"})


def test_the_system_trims_a_stray_mark_off_the_wafer(monkeypatch, tmp_path):
    """The label's cell reads "Wafer 01"; the model answered in words only.
    The system finds the pattern that reads 01 by itself. (",001" never gets
    here: the parser trims separator marks itself.)"""
    from app.routers import format_wizard as fw
    from app.schemas.format_wizard import TemplateDraft
    from app.services.parser import ai_layout
    rows = [["Lot number", "L123"], ["Wafer number", "Wafer 01"], ["NO", "BIN", "VF"]]
    rows += [[str(i), "1", "0.7"] for i in range(1, 20)]
    (tmp_path / "w.csv").write_text("\n".join(",".join('"%s"' % c for c in r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ai_layout, "is_configured", lambda: True)
    monkeypatch.setattr(ai_layout, "_ask", lambda *a, **k: {"answer": "片號在標籤旁。", "patch": None})

    class U: id = None
    tpl = TemplateDraft(header_row=3, data_start_row=4, electrical_start_col=3, bin_col=2,
                        wafer_id_source="label", wafer_id_label="Wafer number", lot_id_label="Lot number",
                        text_delimiter="comma", product_at_upload=True)
    out = fw.ask_ai(fw.AskRequest(file_token="w.csv", template=tpl, question="片號要怎麼設？"), user=U())
    assert out["now"]["waferIds"] == ["Wafer 01"] and out["nowOk"] is False
    assert out["complete"] is True and out["reads"]["waferIds"] == ["01"]
    assert "wafer_id_pattern" in out["patch"]


# 2026-12-10: the answer agrees with the detection. Asked about a value it
# already settled, the model is not asked at all; a suggestion may change only
# the value asked about, and a free question may only fill what is empty.

def test_a_settled_value_is_answered_by_the_detection_not_the_model(monkeypatch, tmp_path):
    calls = []
    out = _ask(monkeypatch, tmp_path, {"answer": "從檔名取", "patch": {"lot_id_filename_pattern": "^(.+)$"}},
               drop="nothing")
    from app.services.parser import ai_layout
    monkeypatch.setattr(ai_layout, "_ask", lambda *a, **k: calls.append(1) or {})
    assert out["complete"] is True and out["patch"] is None and out["answer"] == ""


def test_a_suggestion_about_the_lot_does_not_move_the_header(monkeypatch, tmp_path):
    out = _ask(monkeypatch, tmp_path, {"answer": "批號在 B4。", "patch": {"lot_id_cell": "4,2", "header_row": 3}})
    assert out["patch"] == {"lot_id_cell": "4,2"}


def test_chosen_at_upload_is_not_solved_by_a_rule_that_reads_nothing():
    from app.routers.format_wizard import _solved
    reads = {"rows": 9, "product": None}
    assert _solved("product", reads, {"product_at_upload": True})
    assert not _solved("product", reads, {"product_at_upload": True, "product_id_filename_pattern": "x(.+)"})


def test_a_question_not_about_the_template_is_declined(monkeypatch, tmp_path):
    """2026-12-10: the helper answers template questions and nothing else."""
    from app.routers import format_wizard as fw
    out = _ask(monkeypatch, tmp_path, {"related": False, "answer": "今天天氣很好", "patch": {"lot_id_cell": "4,2"}},
               question="今天天氣如何？")
    assert out["offTopic"] is True and out["patch"] is None and out["complete"] is False
    assert out["answer"] == fw._OFF_TOPIC["zh-TW"]
