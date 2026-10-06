"""What a vendor row says about itself, and to whom.

The badges used to come from `vendor_domains` — a row written only when the
person who created the vendor had a 廠區 of their own. So they described who
made it rather than what is in it:

  VIS-T  badged 台灣 while holding no template at all
  WMP    badged nothing while holding templates for 台灣 and 無錫

and the "no template, cannot upload" warning was computed against those
declared sites, so it fired for a site that may not even buy from the supplier
and stayed silent for 徐州 looking at WMP — visible, unusable, unflagged.

The badges now list the sites whose templates the viewer can actually use, and
the warning asks about the viewer. Visibility of the vendor itself is
deliberately unchanged: that is a separate decision, with a rollout cost.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorDomain, VendorFormat
from app.routers.vendors import list_vendors

XZ, WX, TW = "PJXZ", "WXPJ", "PANJIT"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _vendor(db, code, declared=(), templates=()):
    v = Vendor(code=code, name=code)
    db.add(v)
    db.flush()
    for d in declared:
        db.add(VendorDomain(vendor_id=v.id, domain=d))
    for d in templates:
        db.add(VendorFormat(vendor_id=v.id, format_name=f"{code}-{d or 'shared'}",
                            domain=d, header_row=1, data_start_row=2,
                            electrical_start_col=3, bin_col=2))
    db.flush()
    return v


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain or 'admin'}-{role}", name="t",
             password_hash="x", role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _by_code(rows):
    return {r.code: r for r in rows}


# ---------------------------------------------------------------------------

def test_badges_describe_the_contents_not_the_creator(db):
    """WMP declares nothing and holds templates for two sites. The old badges
    showed neither."""
    _vendor(db, "WMP", declared=(), templates=(TW, WX))
    admin = _user(db, None, role="admin")

    row = _by_code(list_vendors("", db, admin))["WMP"]

    assert row.templateSites == [TW, WX]


def test_a_vendor_with_nothing_in_it_is_badged_with_nothing(db):
    """VIS-T was badged 台灣 while holding no template at all."""
    _vendor(db, "VIS-T", declared=(TW,), templates=())
    admin = _user(db, None, role="admin")

    row = _by_code(list_vendors("", db, admin))["VIS-T"]

    assert row.templateSites == []


def test_a_site_sees_only_its_own_templates_in_the_badges(db):
    """東部高科 holds a template for each site. 無錫's badges must not reveal
    that 徐州 has one — the badges may say no more than the templates do."""
    _vendor(db, "DBH", declared=(XZ, WX), templates=(XZ, WX))
    wx = _user(db, WX)

    row = _by_code(list_vendors("", db, wx))["DBH"]

    assert row.templateSites == [WX]


def test_a_shared_template_shows_for_every_site(db):
    _vendor(db, "DBH", declared=(XZ, WX), templates=(None,))
    wx = _user(db, WX)

    row = _by_code(list_vendors("", db, wx))["DBH"]

    assert row.templateSites == [""]   # "" is the unassigned template


def test_the_warning_is_about_the_viewer(db):
    """徐州 could see WMP, had no usable template, and got no warning, because
    WMP declared no sites for the old check to compare against."""
    _vendor(db, "WMP", declared=(), templates=(TW, WX))
    xz = _user(db, XZ)

    row = _by_code(list_vendors("", db, xz))["WMP"]

    assert row.templateSites == [], "徐州 has nothing usable here"


def test_a_site_with_a_template_is_not_warned(db):
    _vendor(db, "WMP", declared=(), templates=(TW, WX))
    tw = _user(db, TW)

    assert _by_code(list_vendors("", db, tw))["WMP"].templateSites == [TW]


def test_visibility_is_unchanged(db):
    """Phase 1 touches the badges only. A vendor declared to 徐州 alone stays
    invisible to 無錫, exactly as before."""
    _vendor(db, "BS", declared=(XZ,), templates=(XZ,))
    _vendor(db, "DBH", declared=(XZ, WX), templates=(XZ, WX))
    _vendor(db, "WMP", declared=(), templates=(TW,))

    wx = _user(db, WX)
    codes = sorted(_by_code(list_vendors("", db, wx)))

    # 博盛 hidden; 東部高科 shared; 大中 declares nothing, so it is visible to all.
    assert codes == ["DBH", "WMP"]


def test_the_declared_sites_are_still_returned_for_the_visibility_rule(db):
    """`domains` keeps its meaning — it is what visibility is computed from.
    Only the UI stopped drawing it."""
    _vendor(db, "DBH", declared=(XZ, WX), templates=(WX,))
    admin = _user(db, None, role="admin")

    row = _by_code(list_vendors("", db, admin))["DBH"]

    assert row.domains == [XZ, WX]
    assert row.templateSites == [WX]
