"""無錫 2026-09-21 回饋，重跑在正式區拿回來的原始檔上。

test_uploads/ holds the files 無錫 actually uploaded during that test, so the
two symptoms in the deck can be reproduced exactly rather than argued about:

  p3/p4  1B4G01_raw.xlsx   uploaded as 東部高科, imported as "DBH_default"
                           with a blank lot — the file plainly carries
                           DEVICE NAME: PJ0120N600G1 / LOT ID: 1B4G01
  p7     H2XN15.1-01.csv   a 世界先進 file auto-detected as 祥微, previewing
                           69 wafers, product "End Time:" and lot
                           "10/06/2022, 11:30:35 PM"

The directory is large and not part of the repo proper, so every test skips
when it is absent.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app.routers.upload import (  # noqa: E402
    _best_format_parser, _clean_id, _preview_quality,
)
from app.services.parser.dynamic_parser import DynamicParser  # noqa: E402
# The hand-verified descriptors from the 2026-08 site survey, reused rather
# than restated so the two files cannot drift apart.
from test_real_formats import VENDORS  # noqa: E402

UPLOADS = os.path.join(os.path.dirname(__file__), "..", "..", "test_uploads")


def _file(name: str) -> str:
    path = os.path.join(UPLOADS, name)
    if not os.path.exists(path):
        pytest.skip("%s not available" % name)
    return path


class _Fmt:
    """A VendorFormat stand-in carrying one descriptor."""

    def __init__(self, name, descriptor):
        self.name = name
        self.descriptor = descriptor


@pytest.fixture(autouse=True)
def _build_from_descriptor(monkeypatch):
    monkeypatch.setattr(
        DynamicParser, "from_vendor_format",
        staticmethod(lambda code, fmt: DynamicParser(vendor_code=code, **fmt.descriptor)),
    )


# ---------------------------------------------------------------------------
# p3 / p4 — 識別不了型號
# ---------------------------------------------------------------------------

def test_the_two_dbh_templates_tie_on_row_count():
    """Why row count could never have decided this. Both 東部高科 templates read
    the same 5,550 rows, 25 wafers and 16 parameters off 1B4G01; they differ
    only in whether they pick up the 型號/批號 metadata cells. The old rule was
    `rows > best_rows`, so on an exact tie the first template out of the
    database won — which made the import non-deterministic, not merely wrong.
    """
    path = _file("1B4G01_raw.xlsx")
    full = dict(VENDORS["东部高科"])
    bare = dict(full, product_id_cell=None, lot_id_cell=None)

    pv_full = DynamicParser(vendor_code="DBH", **full).preview(path)
    pv_bare = DynamicParser(vendor_code="DBH", **bare).preview(path)

    assert pv_full["dataRows"] == pv_bare["dataRows"] == 5550
    assert pv_full["wafersDetected"] == pv_bare["wafersDetected"] == 25
    assert (pv_full["productId"], pv_full["lotId"]) == ("PJ0120N600G1", "1B4G01")
    assert (pv_bare["productId"], pv_bare["lotId"]) == (None, None)


@pytest.mark.parametrize("order", [("bare", "full"), ("full", "bare")])
def test_the_template_carrying_the_identifiers_now_wins(order):
    """Whichever order the templates arrive in."""
    path = _file("1B4G01_raw.xlsx")
    full = _Fmt("full", dict(VENDORS["东部高科"]))
    bare = _Fmt("bare", dict(VENDORS["东部高科"], product_id_cell=None, lot_id_cell=None))
    by_name = {"full": full, "bare": bare}

    picked = _best_format_parser("DBH", [by_name[o] for o in order], path)

    pv = picked.preview(path)
    assert pv["productId"] == "PJ0120N600G1"
    assert pv["lotId"] == "1B4G01"


def test_the_lot_no_longer_imports_as_dbh_default():
    """The end state 無錫 reported: 型號 DBH_default, 批號 blank."""
    path = _file("1B4G01_raw.xlsx")
    fmts = [
        _Fmt("bare", dict(VENDORS["东部高科"], product_id_cell=None, lot_id_cell=None)),
        _Fmt("full", dict(VENDORS["东部高科"])),
    ]

    pv = _best_format_parser("DBH", fmts, path).preview(path)

    assert _clean_id(pv["productId"]) == "PJ0120N600G1", "would have become DBH_default"
    assert _clean_id(pv["lotId"]) == "1B4G01"


def test_dbh_file_is_not_mistaken_for_xrw():
    """祥微's template reads six more rows off this 東部高科 file (5,556 v 5,550)
    while extracting no parameters and a product id of "PROBE CARD ID:"."""
    path = _file("1B4G01_raw.xlsx")
    dbh = DynamicParser(vendor_code="DBH", **VENDORS["东部高科"]).preview(path)
    xrw = DynamicParser(vendor_code="XRW", **VENDORS["祥微"]).preview(path)

    assert xrw["dataRows"] > dbh["dataRows"]          # row count says XRW
    assert _preview_quality(dbh) > _preview_quality(xrw)   # quality says DBH
    assert _clean_id(xrw["productId"]) is None        # "PROBE CARD ID:" is a label


# ---------------------------------------------------------------------------
# p7 / p8 — 識別錯誤（VIS 讀成 XRW）
# ---------------------------------------------------------------------------

def test_the_xrw_misreading_is_exactly_what_the_deck_showed():
    """Pinning the numbers off 無錫 p7, so this misreading cannot come back
    unnoticed: 69 wafers, 2,572 rows, no parameters, and two identifiers
    scraped out of the wrong cells."""
    path = _file("H2XN15.1-01.csv")

    xrw = DynamicParser(vendor_code="XRW", **dict(VENDORS["祥微"], text_delimiter="comma")).preview(path)

    assert xrw["wafersDetected"] == 69
    assert xrw["dataRows"] == 2572
    assert xrw["paramNames"] == []
    assert xrw["productId"] == "End Time:"
    assert xrw["lotId"] == "10/06/2022, 11:30:35 PM"


def test_neither_scraped_identifier_survives_to_the_user():
    """Both lose to _clean_id, so the preview shows blank and the import does
    not create a product named after a label."""
    path = _file("H2XN15.1-01.csv")
    xrw = DynamicParser(vendor_code="XRW", **dict(VENDORS["祥微"], text_delimiter="comma")).preview(path)

    assert _clean_id(xrw["productId"]) is None
    assert _clean_id(xrw["lotId"]) is None


def test_a_correct_vis_template_outranks_the_xrw_misreading():
    """祥微 wins on row count (2,572 v 2,559). Ranked on what was actually
    extracted, 世界先進 wins: 23 parameters, product RDWF0DAS5, lot
    H2XN15.1-01 — the reading 無錫's own 智能模板識別 produced on p6.
    """
    path = _file("H2XN15.1-01.csv")
    vis = DynamicParser(vendor_code="VIS", **dict(VENDORS["世界先进"], text_delimiter="comma")).preview(path)
    xrw = DynamicParser(vendor_code="XRW", **dict(VENDORS["祥微"], text_delimiter="comma")).preview(path)

    assert xrw["dataRows"] > vis["dataRows"]
    # The lot drops its own wafer's suffix since 2026-12-07 (it split one lot
    # into one-wafer lots); see test_lot_wafer_suffix.
    assert (vis["productId"], vis["lotId"]) == ("RDWF0DAS5", "H2XN15.1")
    assert len(vis["paramNames"]) == 23
    assert _preview_quality(vis) > _preview_quality(xrw)
