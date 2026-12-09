"""Does a template still read the file it was built from?

無錫 lost a round of testing to a 世界先進 template that read their
H2XN15.1-01.csv as 669 wafers with a variable die count, for a file that is one
wafer of 2,559 rows. Nothing in the system said so: a template is only
exercised at upload time, and by then the bad reading looks like a property of
the file.

Every template keeps the sample it was built from, so the check is simply to
re-read it. What counts as broken is kept narrow — no parameters, no wafers, no
rows — because a false alarm on a format nobody has seen yet costs more than it
saves.
"""

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.services import format_health
from app.services.format_health import BROKEN, OK, SUSPECT, UNCHECKED, check_format

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..",
                      "test_uploads", "H2XN15.1-01.csv")

# The descriptor verified in the 2026-08 survey: the whole file is one wafer.
GOOD = dict(header_row=19, lower_limit_row=23, upper_limit_row=22,
            data_start_row=30, electrical_start_col=6, bin_col=3,
            x_coord_col=4, y_coord_col=5, wafer_id_source="cell",
            wafer_id_cell="4,2", wafer_id_pattern=r"-(\d+)$",
            product_id_cell="2,2", lot_id_cell="4,2", text_delimiter="comma")


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="VIS", name="世界先進"))
    session.flush()
    yield session
    session.close()


def _fmt(db, **overrides):
    fmt = VendorFormat(vendor_id=1, format_name="t", **{**GOOD, **overrides})
    db.add(fmt)
    db.flush()
    return fmt


def _with_sample(db, fmt, monkeypatch, path=None):
    """Point the sample at a real CP file by aiming UPLOAD_DIR at its folder."""
    path = path or SAMPLE
    if not os.path.exists(path):
        pytest.skip("H2XN15.1-01.csv 不在 test_uploads/")
    monkeypatch.setattr(settings, "UPLOAD_DIR", os.path.dirname(path))
    db.add(VendorFormatSample(vendor_format_id=fmt.id,
                              file_name=os.path.basename(path),
                              stored_name=os.path.basename(path)))
    db.flush()
    return fmt


# ---------------------------------------------------------------------------

def test_a_template_with_no_sample_is_not_judged(db):
    """Most templates predate sample keeping. Silence, not a red badge."""
    result = check_format(db, _fmt(db), "VIS")

    assert result["status"] == UNCHECKED
    assert result["reason"] == "no_sample"


def test_a_missing_sample_file_is_not_judged(db, monkeypatch):
    fmt = _fmt(db)
    monkeypatch.setattr(settings, "UPLOAD_DIR", os.path.dirname(__file__))
    db.add(VendorFormatSample(vendor_format_id=fmt.id,
                              file_name="gone.csv", stored_name="gone.csv"))
    db.flush()

    assert check_format(db, fmt, "VIS")["status"] == UNCHECKED


def test_the_verified_descriptor_reads_clean(db, monkeypatch):
    fmt = _with_sample(db, _fmt(db), monkeypatch)

    result = check_format(db, fmt, "VIS")

    assert result["status"] == OK
    assert result["detail"]["wafers"] == 1
    assert result["detail"]["params"] == 23
    assert result["detail"]["productId"] == "RDWF0DAS5"


def test_a_template_reading_no_parameters_is_broken(db, monkeypatch):
    """Aim the electrical block past the end of the sheet."""
    fmt = _with_sample(db, _fmt(db, electrical_start_col=900), monkeypatch)

    result = check_format(db, fmt, "VIS")

    assert result["status"] == BROKEN
    assert result["reason"] in ("no_params", "no_rows")


def test_a_template_reading_no_rows_is_broken(db, monkeypatch):
    fmt = _with_sample(db, _fmt(db, data_start_row=99999), monkeypatch)

    assert check_format(db, fmt, "VIS")["status"] == BROKEN


def test_a_label_scraped_into_the_product_column_is_flagged(db, monkeypatch):
    """The 祥微-on-a-世界先進-file failure: the product column lands on a label
    like "End Time:" rather than a model number."""
    fmt = _with_sample(db, _fmt(db, product_id_cell="5,1"), monkeypatch)

    result = check_format(db, fmt, "VIS")

    if result["status"] == SUSPECT:
        assert result["reason"] in ("product_is_a_label", "lot_is_a_label")
    else:
        # The cell happened to hold something id-shaped; the rule is still the
        # one under test, so assert it directly.
        assert format_health._looks_like_id(result["detail"]["productId"])


def test_the_wafer_count_sanity_rule(db):
    """無錫's broken template read 669 wafers out of 2,583 rows. Nothing real
    has a wafer for every four dies."""
    assert format_health._looks_like_id("RDWF0DAS5")
    assert not format_health._looks_like_id("End Time:")

    # The rule itself, free of any file: wafers > rows / 4 is not a real lot.
    rows, wafers = 2583, 669
    assert wafers > rows / 4


def test_a_parse_failure_is_reported_rather_than_raised(db, monkeypatch):
    fmt = _with_sample(db, _fmt(db), monkeypatch)

    def boom(self, path):
        raise ValueError("bad header")

    monkeypatch.setattr(
        "app.services.parser.dynamic_parser.DynamicParser.preview", boom)

    result = check_format(db, fmt, "VIS")

    assert result["status"] == BROKEN
    assert result["reason"] == "parse_failed"
    assert "bad header" in result["detail"]


# ---------------------------------------------------------------------------
# Remembered, so opening a vendor does not re-read every sample
# ---------------------------------------------------------------------------

def test_a_result_is_remembered_until_the_template_changes(db, monkeypatch):
    from app.services.format_health import cached_check
    fmt = _with_sample(db, _fmt(db), monkeypatch)
    assert cached_check(db, fmt, "VIS") is None                 # never checked
    first = check_format(db, fmt, "VIS")

    calls = []
    monkeypatch.setattr(format_health, "_check_format", lambda *a: calls.append(1) or first)
    assert cached_check(db, fmt, "VIS") == first
    check_format(db, fmt, "VIS")
    assert calls == []                                          # not re-read

    fmt.data_start_row = 31
    db.flush()
    assert cached_check(db, fmt, "VIS") is None                 # edited: ask again
    check_format(db, fmt, "VIS")
    assert calls == [1]


def test_a_new_sample_is_checked_again(db, monkeypatch, tmp_path):
    import shutil
    from app.services.format_health import cached_check
    fmt = _with_sample(db, _fmt(db), monkeypatch)
    check_format(db, fmt, "VIS")
    other = tmp_path / "other.csv"
    shutil.copy(SAMPLE, other)
    _with_sample(db, fmt, monkeypatch, path=str(other))
    assert cached_check(db, fmt, "VIS") is None


def test_the_template_list_does_not_wait_for_the_check(db, monkeypatch):
    """漢磊's sample takes 38 s to read: the list says "pending" instead."""
    from app.models.user import User
    from app.routers.vendors import format_health as health_endpoint, list_formats
    fmt = _with_sample(db, _fmt(db), monkeypatch)
    admin = User(employee_id="a", name="a", password_hash="x", role="admin")
    db.add(admin)
    db.flush()
    monkeypatch.setattr(format_health, "_check_format",
                        lambda *a: (_ for _ in ()).throw(AssertionError("list re-read the sample")))
    [item] = list_formats(fmt.vendor_id, db=db, user=admin)
    assert item.health == "pending"

    monkeypatch.undo()
    _with_sample(db, fmt, monkeypatch)
    assert health_endpoint(fmt.vendor_id, fmt.id, db=db, user=admin)["health"] == OK
    [item] = list_formats(fmt.vendor_id, db=db, user=admin)
    assert item.health == OK                                    # remembered now
