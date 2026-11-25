"""Entering limits by hand, and putting a ruleset back.

徐州 asked for two things after living with the 審核規則 screen for a quarter:

  1. Stop making Excel the only way in. Their words were "直接在系統上更正或者
     新增" — and the half they were actually blocked on was *新增*, because the
     list is built by grouping the rules, so a 型號 with no rule yet never
     appears and there is no row to add one to. Nothing could create a product
     either: that only ever happened as a side effect of a CP upload or a rules
     import.

  2. Keep every correction on the record. It was already kept — every manual
     edit writes both a rule revision and an audit row — but "kept" was only
     ever readable, never undoable. `changes` is a diff written for a person,
     and the import branch records the limits it wrote and never the ones it
     replaced, so walking history backwards cannot recover them. Hence the
     snapshot per revision, and a restore that copies rather than replays.

Both are write paths with 廠區 rules attached, which is the part worth nailing
down: a product created without a site is invisible to every site user, and a
restore that crossed sites would rewrite another plant's limits.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import (
    Vendor, VendorDomain, VendorFormat, VendorFormatSample,
)
from app.models.die_data import DieData, ElectricalValue
from app.models.lot import Lot
from app.models.wafer import Wafer
from app.routers.rules import (
    create_rule, delete_rule, restore_rule_revision, update_rule,
    list_all_product_params, list_vendor_template_params,
)
from app.routers.vendors import create_product
from app.schemas.rules import ReviewRuleCreate, ReviewRuleUpdate
from app.schemas.vendor import ProductCreate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add_all([
        Vendor(code="JJW", name="金氏芯"),
        Vendor(code="XRW", name="芯世微"),
    ])
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain}-{role}", name="測試員", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _product(db, code, domain, vendor_id=1):
    p = Product(product_code=code, vendor_id=vendor_id, domain=domain)
    db.add(p)
    db.flush()
    return p


def _rule(db, product, param, **limits):
    r = ReviewRule(product_id=product.id, param_name=param, **limits)
    db.add(r)
    db.flush()
    return r


def _rules_at(db, domain):
    """The site's limits as a comparable dict, keyed the way a person reads."""
    rows = (db.query(ReviewRule, Product.product_code)
            .join(Product, ReviewRule.product_id == Product.id)
            .filter(Product.domain == domain).all())
    return {(code, r.param_name): (r.q1_lower, r.q1_upper) for r, code in rows}


# ---------------------------------------------------------------------------
# creating a 型號 by hand
# ---------------------------------------------------------------------------

def test_a_site_users_product_lands_in_their_own_site(db):
    xz = _user(db, "PJXZ")

    out = create_product(ProductCreate(product_code="J018A", vendor_id=1), db, xz)

    assert out.domain == "PJXZ"
    assert out.product_code == "J018A"


def test_a_site_user_cannot_create_into_another_site(db):
    xz = _user(db, "PJXZ")

    with pytest.raises(HTTPException) as e:
        create_product(
            ProductCreate(product_code="J018A", vendor_id=1, domain="WXPJ"), db, xz)

    assert e.value.status_code == 403


def test_an_admin_must_name_the_site(db):
    """The guard that exists because of PJ0074N600F1R3.

    An admin has no 廠區 of their own, so there is nothing to fall back to.
    Letting the field default would file the product under NULL, which is not
    "shared" — it is invisible to every site user, limits and all.
    """
    boss = _user(db, None, role="admin")

    with pytest.raises(HTTPException) as e:
        create_product(ProductCreate(product_code="J018A", vendor_id=1), db, boss)

    assert e.value.status_code == 400
    assert "廠區" in e.value.detail


def test_an_admin_who_names_the_site_is_fine(db):
    boss = _user(db, None, role="admin")

    out = create_product(
        ProductCreate(product_code="J018A", vendor_id=1, domain="WXPJ"), db, boss)

    assert out.domain == "WXPJ"


def test_typing_a_code_that_already_exists_means_that_one(db):
    """The caller is a form. Someone typing a code that is already taken means
    "this product", not "make me a second one" — and the table could not hold
    a second anyway."""
    xz = _user(db, "PJXZ")
    existing = _product(db, "J018A", "PJXZ")

    out = create_product(ProductCreate(product_code=" J018A ", vendor_id=1), db, xz)

    assert out.id == existing.id
    assert db.query(Product).filter(Product.product_code == "J018A").count() == 1


def test_the_same_code_under_another_vendor_is_refused_not_hijacked(db):
    xz = _user(db, "PJXZ")
    _product(db, "J018A", "PJXZ", vendor_id=1)

    with pytest.raises(HTTPException) as e:
        create_product(ProductCreate(product_code="J018A", vendor_id=2), db, xz)

    assert e.value.status_code == 400
    assert "JJW" in e.value.detail


def test_two_sites_may_each_hold_the_same_code(db):
    """product_code is unique per 廠區, not globally — each site keeps its own
    copy of a part, which is the whole reason the column exists."""
    xz = _user(db, "PJXZ")
    wx = _user(db, "WXPJ")

    a = create_product(ProductCreate(product_code="J018A", vendor_id=1), db, xz)
    b = create_product(ProductCreate(product_code="J018A", vendor_id=1), db, wx)

    assert a.id != b.id
    assert {a.domain, b.domain} == {"PJXZ", "WXPJ"}


def test_a_site_user_cannot_hang_a_product_off_another_sites_vendor(db):
    db.add(VendorDomain(vendor_id=2, domain="WXPJ"))
    db.flush()
    xz = _user(db, "PJXZ")

    with pytest.raises(HTTPException) as e:
        create_product(ProductCreate(product_code="C338", vendor_id=2), db, xz)

    assert e.value.status_code == 404


# ---------------------------------------------------------------------------
# every revision carries the ruleset it leaves behind
# ---------------------------------------------------------------------------

def _latest(db, domain):
    return (db.query(RuleRevision)
            .filter(RuleRevision.domain == domain)
            .order_by(RuleRevision.version.desc()).first())


def test_creating_a_rule_snapshots_the_ruleset_including_it(db):
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")

    create_rule(ReviewRuleCreate(product_id=p.id, param_name="RDS1", q1_upper=50),
                db, xz)

    snap = _latest(db, "PJXZ").snapshot
    assert [(r["product_code"], r["param_name"]) for r in snap] == [("J018A", "RDS1")]


def test_deleting_a_rule_snapshots_the_ruleset_without_it(db):
    """The ordering trap: the revision is written by the same call that does
    the delete, and the session does not autoflush. Taken a line too early, the
    snapshot would still contain the rule being removed — and restoring to that
    revision would hand it straight back."""
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    keep = _rule(db, p, "RDS1", q1_upper=50)
    doomed = _rule(db, p, "VTH1", q1_upper=-1)

    delete_rule(doomed.id, db, xz)

    snap = _latest(db, "PJXZ").snapshot
    assert [r["param_name"] for r in snap] == ["RDS1"]
    assert keep.id  # untouched


# ---------------------------------------------------------------------------
# restoring
# ---------------------------------------------------------------------------

def test_restore_puts_back_a_changed_limit(db):
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    r = _rule(db, p, "RDS1", q1_upper=50)

    update_rule(r.id, ReviewRuleUpdate(q1_upper=50), db, xz)   # no-op, no version
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH1", q1_upper=-1),
                db, xz)
    good = _latest(db, "PJXZ")                                  # the state to come back to

    update_rule(r.id, ReviewRuleUpdate(q1_upper=999), db, xz)
    assert _rules_at(db, "PJXZ")[("J018A", "RDS1")] == (None, 999)

    out = restore_rule_revision(good.id, db, xz)

    assert _rules_at(db, "PJXZ")[("J018A", "RDS1")] == (None, 50)
    assert out["updated"] == 1


def test_restore_removes_what_was_added_afterwards(db):
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="RDS1", q1_upper=50),
                db, xz)
    good = _latest(db, "PJXZ")

    create_rule(ReviewRuleCreate(product_id=p.id, param_name="OOPS", q1_upper=7),
                db, xz)

    out = restore_rule_revision(good.id, db, xz)

    assert set(_rules_at(db, "PJXZ")) == {("J018A", "RDS1")}
    assert out["deleted"] == 1


def test_restore_brings_back_a_deleted_rule(db):
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="RDS1", q1_upper=50),
                db, xz)
    good = _latest(db, "PJXZ")

    victim = db.query(ReviewRule).filter(ReviewRule.param_name == "RDS1").one()
    delete_rule(victim.id, db, xz)
    assert _rules_at(db, "PJXZ") == {}

    out = restore_rule_revision(good.id, db, xz)

    assert _rules_at(db, "PJXZ") == {("J018A", "RDS1"): (None, 50)}
    assert out["created"] == 1


def test_a_restore_is_itself_a_version_so_it_can_be_undone(db):
    """History is never rewritten. The thing being undone stays on the record,
    and the restore gets a version of its own — otherwise two lots judged
    either side of it would both claim the same V."""
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="RDS1", q1_upper=50),
                db, xz)
    good = _latest(db, "PJXZ")
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="OOPS", q1_upper=7),
                db, xz)
    added = _latest(db, "PJXZ")

    restore_rule_revision(good.id, db, xz)
    assert set(_rules_at(db, "PJXZ")) == {("J018A", "RDS1")}

    # and back again, from the version the restore undid
    restore_rule_revision(added.id, db, xz)

    assert set(_rules_at(db, "PJXZ")) == {("J018A", "RDS1"), ("J018A", "OOPS")}
    versions = [r.version for r in db.query(RuleRevision)
                .filter(RuleRevision.domain == "PJXZ")
                .order_by(RuleRevision.version).all()]
    assert versions == [1, 2, 3, 4]


def test_a_revision_with_no_snapshot_refuses_rather_than_guesses(db):
    """Everything written before migration 029. Approximating the old ruleset
    and calling it a restore would be worse than saying no."""
    xz = _user(db, "PJXZ")
    old = RuleRevision(domain="PJXZ", version=1, action="import",
                       rules_before=0, rules_after=64, changes=[], snapshot=None)
    db.add(old)
    db.flush()

    with pytest.raises(HTTPException) as e:
        restore_rule_revision(old.id, db, xz)

    assert e.value.status_code == 400
    assert "無法還原" in e.value.detail


def test_another_sites_revision_is_not_even_visible(db):
    """404 rather than 403, matching every other 廠區 check here: a site should
    not be able to probe which versions exist elsewhere, let alone roll one
    back."""
    wx = _user(db, "WXPJ")
    xz = _user(db, "PJXZ")
    p = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="RDS1", q1_upper=50),
                db, xz)
    theirs = _latest(db, "PJXZ")

    with pytest.raises(HTTPException) as e:
        restore_rule_revision(theirs.id, db, wx)

    assert e.value.status_code == 404


def test_restore_leaves_other_sites_alone(db):
    xz = _user(db, "PJXZ")
    wx = _user(db, "WXPJ")
    xz_p = _product(db, "J018A", "PJXZ")
    wx_p = _product(db, "PJ0074", "WXPJ")
    create_rule(ReviewRuleCreate(product_id=xz_p.id, param_name="RDS1", q1_upper=50),
                db, xz)
    good = _latest(db, "PJXZ")
    create_rule(ReviewRuleCreate(product_id=wx_p.id, param_name="BVDSS1", q1_upper=612),
                db, wx)
    create_rule(ReviewRuleCreate(product_id=xz_p.id, param_name="OOPS", q1_upper=7),
                db, xz)

    restore_rule_revision(good.id, db, xz)

    assert set(_rules_at(db, "PJXZ")) == {("J018A", "RDS1")}
    assert set(_rules_at(db, "WXPJ")) == {("PJ0074", "BVDSS1")}


def test_a_product_the_site_no_longer_has_is_reported_not_recreated(db):
    """A snapshot holds limits, not products. Rebuilding a 型號 from its limits
    would invent a vendor and a 廠區, so the restore says which ones it could
    not place and leaves them out."""
    xz = _user(db, "PJXZ")
    gone = _product(db, "GONE", "PJXZ")
    kept = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=gone.id, param_name="RDS1", q1_upper=50),
                db, xz)
    create_rule(ReviewRuleCreate(product_id=kept.id, param_name="VTH1", q1_upper=-1),
                db, xz)
    good = _latest(db, "PJXZ")

    db.query(ReviewRule).filter(ReviewRule.product_id == gone.id).delete()
    db.delete(gone)
    db.flush()

    out = restore_rule_revision(good.id, db, xz)

    assert out["missingProducts"] == ["GONE"]
    assert set(_rules_at(db, "PJXZ")) == {("J018A", "VTH1")}


def test_copying_a_product_to_a_site_versions_that_sites_ruleset(db):
    """The one path that used to move rules with no revision behind it.

    A copy adds limits to the receiving site, so it changes that site's ruleset
    exactly as much as an import does. Leaving it unversioned meant the newest
    revision's snapshot described a ruleset that no longer existed — and a
    restore to it would have quietly deleted the rules the copy brought in.
    """
    from app.routers.rules import ProductCopyRequest, copy_product

    boss = _user(db, None, role="admin")
    xz = _user(db, "PJXZ")
    src = _product(db, "J018A", "PJXZ")
    create_rule(ReviewRuleCreate(product_id=src.id, param_name="RDS1", q1_upper=50),
                db, xz)

    copy_product(src.id, ProductCopyRequest(domain="WXPJ"), db, boss)

    rev = _latest(db, "WXPJ")
    assert rev is not None and rev.action == "copy"
    assert [(r["product_code"], r["param_name"]) for r in rev.snapshot] \
        == [("J018A", "RDS1")]


# ---------------------------------------------------------------------------
# which parameters a product measures, for every product at once
# ---------------------------------------------------------------------------

def _measured(db, product, *params):
    """Give a product CP data reporting these test names."""
    lot = Lot(lot_id=f"L{product.id}", product_id=product.id, domain=product.domain)
    db.add(lot)
    db.flush()
    wafer = Wafer(lot_id=lot.id, wafer_id="01")
    db.add(wafer)
    db.flush()
    # Ids given by hand: die_data and electrical_values use BigInteger keys,
    # which SQLite does not treat as its auto-incrementing rowid alias.
    die_id = (db.query(DieData).count() or 0) + 1
    db.add(DieData(id=die_id, wafer_id=wafer.id, bin=1))
    db.flush()
    next_ev = (db.query(ElectricalValue).count() or 0) + 1
    for i, name in enumerate(params):
        db.add(ElectricalValue(id=next_ev + i, die_id=die_id,
                               param_name=name, value=1.0))
    db.flush()


def test_the_bulk_param_list_covers_every_product_in_one_call(db):
    """The badge is read before anything is opened, so one request has to
    answer for the whole page."""
    user = _user(db, "PJXZ")
    a = _product(db, "A033A", "PJXZ")
    b = _product(db, "A040A", "PJXZ")
    _measured(db, a, "VTH1", "BVDSS")
    _measured(db, b, "RDSON")

    out = list_all_product_params(db=db, user=user)

    assert out[str(a.id)] == ["BVDSS", "VTH1"]   # sorted
    assert out[str(b.id)] == ["RDSON"]


def test_a_product_with_no_cp_data_is_simply_absent(db):
    """Absent rather than an empty list: the page treats "no key" and "no
    names" the same, and an empty entry would only be noise."""
    user = _user(db, "PJXZ")
    p = _product(db, "A061A", "PJXZ")
    _rule(db, p, "VTH1", q1_lower=0.75)

    assert str(p.id) not in list_all_product_params(db=db, user=user)


def test_a_site_user_never_sees_another_sites_parameters(db):
    """Same scoping as every other product read. A parameter name is not
    secret, but a product code in the key is."""
    mine = _product(db, "A033A", "PJXZ")
    theirs = _product(db, "W001A", "WXPJ")
    _measured(db, mine, "VTH1")
    _measured(db, theirs, "RDSON")

    out = list_all_product_params(db=db, user=_user(db, "PJXZ"))

    assert str(mine.id) in out
    assert str(theirs.id) not in out


def test_an_admin_sees_every_site(db):
    mine = _product(db, "A033A", "PJXZ")
    theirs = _product(db, "W001A", "WXPJ")
    _measured(db, mine, "VTH1")
    _measured(db, theirs, "RDSON")

    out = list_all_product_params(db=db, user=_user(db, "PJXZ", role="admin"))

    assert str(mine.id) in out and str(theirs.id) in out


def test_a_name_reported_by_several_dies_is_listed_once(db):
    """DISTINCT, not a count: the page diffs these against the rule names."""
    user = _user(db, "PJXZ")
    p = _product(db, "A033A", "PJXZ")
    _measured(db, p, "VTH1")
    _measured(db, p, "VTH1", "RDSON")

    assert list_all_product_params(db=db, user=user)[str(p.id)] == ["RDSON", "VTH1"]

# ---------------------------------------------------------------------------
# the electrical items a vendor's CP template declares
# ---------------------------------------------------------------------------

def _template(db, vendor_id, domain, sample_name=None):
    """A saved CP template, optionally with a stored sample beside it."""
    fmt = VendorFormat(
        vendor_id=vendor_id, format_name="T", domain=domain,
        header_row=1, data_start_row=2, electrical_start_col=4, bin_col=2,
        wafer_id_source="single",
    )
    db.add(fmt)
    db.flush()
    if sample_name:
        db.add(VendorFormatSample(
            vendor_format_id=fmt.id, file_name=sample_name,
            stored_name=sample_name))
        db.flush()
    return fmt


def test_a_vendor_with_no_template_returns_nothing(db):
    """Not an error: the form asks on every 廠商 change, including ones that
    have no template yet."""
    user = _user(db, "PJXZ")
    assert list_vendor_template_params(vendor_id=1, site="PJXZ",
                                       db=db, user=user) == []


def test_a_template_with_no_sample_returns_nothing(db):
    """The names live in the sample, not in the template's own columns, so a
    template saved without one has nothing to offer."""
    user = _user(db, "PJXZ")
    _template(db, 1, "PJXZ")
    assert list_vendor_template_params(vendor_id=1, site="PJXZ",
                                       db=db, user=user) == []


def test_a_missing_sample_file_does_not_raise(db):
    """A sample row whose file is gone is skipped. 徐州 opened this form to be
    told nothing was pickable; failing outright would be worse."""
    user = _user(db, "PJXZ")
    _template(db, 1, "PJXZ", sample_name="gone-from-disk.xlsx")
    assert list_vendor_template_params(vendor_id=1, site="PJXZ",
                                       db=db, user=user) == []


def test_an_unknown_vendor_is_refused(db):
    user = _user(db, "PJXZ")
    with pytest.raises(HTTPException) as e:
        list_vendor_template_params(vendor_id=999, site="PJXZ",
                                    db=db, user=user)
    assert e.value.status_code == 404


def test_a_site_user_cannot_read_another_sites_template(db):
    """Templates are per site: the same supplier ships different formats to
    different sites, so another site's column names are not this one's."""
    _template(db, 1, "WXPJ", sample_name="wuxi.xlsx")
    user = _user(db, "PJXZ")
    # No PJXZ template exists, so nothing is returned even though the vendor
    # has one at 無錫.
    assert list_vendor_template_params(vendor_id=1, site="PJXZ",
                                       db=db, user=user) == []


def test_a_site_user_ignores_the_requested_site(db):
    """`site` is an administrator's filter. A site user always gets their own,
    whatever the query string says."""
    _template(db, 1, "WXPJ", sample_name="wuxi.xlsx")
    user = _user(db, "PJXZ")
    assert list_vendor_template_params(vendor_id=1, site="WXPJ",
                                       db=db, user=user) == []
