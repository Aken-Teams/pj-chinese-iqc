"""Which template an upload parses with, and what it is allowed to claim it read.

Auto-detection ranked candidate templates on _preview_quality, but the two
paths that run when a vendor is chosen by hand — the preview and the confirm
step — each kept their own "most data rows" copy. 無錫's 9/21 test is what that
split looks like from the floor: picking 東部高科 by hand landed on a DBH
template without the 型號/批號 metadata cells, so a file carrying
"DEVICE NAME: PJ0120N600G1 / LOT ID: 1B4G01" imported as DBH_default with no
lot, and a 世界先進 file previewed its product as "End Time:".
"""

import pytest

from app.routers import upload as up


class _StubParser:
    """Stands in for a DynamicParser built from one template."""

    def __init__(self, fmt):
        self.fmt = fmt

    def preview(self, _path):
        if isinstance(self.fmt.pv, Exception):
            raise self.fmt.pv
        return self.fmt.pv


class _Fmt:
    """A template plus the reading it produces for the file under test."""

    def __init__(self, name, pv, domain=None):
        self.name = name
        self.pv = pv
        self.domain = domain
        self.id = id(self)


def _pv(rows, wafers=0, params=0, product=None, lot=None, junk=0):
    return {
        "dataRows": rows,
        "wafersDetected": wafers,
        "paramNames": ["p%d" % i for i in range(params)],
        "productId": product,
        "lotId": lot,
        "junkRows": junk,
    }


@pytest.fixture(autouse=True)
def _stub_parser(monkeypatch):
    monkeypatch.setattr(
        up.DynamicParser, "from_vendor_format",
        staticmethod(lambda vendor_code, fmt: _StubParser(fmt)),
    )


# ---------------------------------------------------------------------------
# A — one ranking for every path
# ---------------------------------------------------------------------------

def test_explicit_vendor_does_not_fall_for_row_count():
    """The 無錫 regression. Two 東部高科 templates read the same sheet; the one
    without the metadata cells counts six more rows and reads no identifiers.
    Row count used to pick it, which is how the lot became DBH_default."""
    bare = _Fmt("DBH legacy", _pv(5556, wafers=25, params=16))
    full = _Fmt("DBH PJ0120N600G1",
                _pv(5550, wafers=25, params=16, product="PJ0120N600G1", lot="1B4G01"))

    picked = up._best_format_parser("DBH", [bare, full], "irrelevant.xlsx")

    assert picked.fmt is full


def test_a_single_template_is_used_as_is():
    only = _Fmt("DBH", _pv(0))
    assert up._best_format_parser("DBH", [only], "f.xlsx").fmt is only


def test_templates_that_blow_up_are_skipped():
    broken = _Fmt("broken", ValueError("bad header"))
    good = _Fmt("good", _pv(100, wafers=1, params=5, product="RDWF0DAS5", lot="H2XN15.1-01"))

    assert up._best_format_parser("VIS", [broken, good], "f.csv").fmt is good


def test_templates_reading_no_rows_are_skipped():
    empty = _Fmt("empty", _pv(0, wafers=9, params=9, product="X", lot="Y"))
    thin = _Fmt("thin", _pv(3))

    assert up._best_format_parser("VIS", [empty, thin], "f.csv").fmt is thin


def test_first_template_is_the_last_resort():
    """Nothing read a row: hand back a real parser so the caller reports a
    parse failure on an actual attempt rather than 'no parser'."""
    a = _Fmt("a", ValueError("nope"))
    b = _Fmt("b", _pv(0))

    assert up._best_format_parser("VIS", [a, b], "f.csv").fmt is a


def test_preview_and_confirm_agree():
    """Confirm imports what the preview showed. These were separate copies of
    the selection, so a file could preview under one template and import under
    another."""
    fmts = [
        _Fmt("wrong", _pv(5556, wafers=25, params=16)),
        _Fmt("right", _pv(5550, wafers=25, params=16, product="PJ0120N600G1", lot="1B4G01")),
    ]
    first = up._best_format_parser("DBH", fmts, "f.xlsx")
    second = up._best_format_parser("DBH", list(reversed(fmts)), "f.xlsx")

    assert first.fmt is second.fmt
    assert first.fmt.name == "right"


# ---------------------------------------------------------------------------
# B — a misaimed template may not claim an identifier it did not read
# ---------------------------------------------------------------------------

def test_clean_id_keeps_real_codes():
    assert up._clean_id("1B4G01") == "1B4G01"
    assert up._clean_id("  PJ0120N600G1  ") == "PJ0120N600G1"
    assert up._clean_id("H2XN15.1-01") == "H2XN15.1-01"


def test_clean_id_drops_what_the_wrong_template_scraped():
    """Straight off 無錫 p7: a 世界先進 file read under 祥微's template previewed
    its product as the label "End Time:" and its lot as that label's value."""
    assert up._clean_id("End Time:") is None
    assert up._clean_id("10/06/2022, 11:30:35 PM") is None
    assert up._clean_id("PROBE CARD ID:") is None


def test_clean_id_drops_empty_and_overlong():
    assert up._clean_id(None) is None
    assert up._clean_id("") is None
    assert up._clean_id("   ") is None
    assert up._clean_id("X" * 41) is None
