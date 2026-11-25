# -*- coding: utf-8 -*-
"""What a rule version changed, readable from the history.

The history listed a version, a time and two counts. 徐州 made four manual
changes in an afternoon and could not tell them apart — not who made them,
not what they were — so could not tell which one to restore.

Each version now opens onto its changes: every rule it added, removed or
moved, before and after. Read as the difference between this version's
snapshot and the previous one's, so an import shows the values it replaced
as well as the ones it wrote, which it never recorded itself.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from app.models.review import RuleRevision
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.rules import (
    create_rule, delete_rule, get_rule_revision, list_rule_revisions, update_rule,
)
from app.schemas.rules import ReviewRuleCreate, ReviewRuleUpdate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="XRW", name="祥瑞微"))
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user", name="戚邦杰"):
    u = User(employee_id=f"{domain}-{role}", name=name, password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _product(db, code="4746", domain="PJXZ"):
    p = Product(product_code=code, vendor_id=1, domain=domain)
    db.add(p)
    db.flush()
    return p


def _latest(db):
    return db.query(RuleRevision).order_by(RuleRevision.id.desc()).first()


def _detail(db, user):
    return get_rule_revision(_latest(db).id, db=db, user=user)


# ---------------------------------------------------------------------------
# Manual edits
# ---------------------------------------------------------------------------

def test_a_new_rule_shows_as_added(db):
    xz = _user(db, "PJXZ")
    p = _product(db)

    create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH1_250UA",
                                 q1_lower=0.8, q1_upper=1.5), db=db, user=xz)

    out = _detail(db, xz)
    assert out["changedByName"] == "戚邦杰"
    assert out["diffSource"] == "snapshot"
    [c] = out["changes"]
    assert (c["product"], c["param"], c["kind"]) == ("4746", "VTH1_250UA", "added")
    assert c["before"] is None
    assert c["after"]["q1_lower"] == 0.8


def test_an_edited_rule_shows_before_and_after(db):
    xz = _user(db, "PJXZ")
    p = _product(db)
    rule = create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH1_250UA",
                                        q1_lower=0.8, q1_upper=1.5), db=db, user=xz)

    update_rule(rule.id, ReviewRuleUpdate(q3_upper=1.08), db=db, user=xz)

    [c] = _detail(db, xz)["changes"]
    assert c["kind"] == "changed"
    assert c["before"]["q3_upper"] is None
    assert c["after"]["q3_upper"] == 1.08
    # Unchanged values are carried on both sides, so the row reads whole.
    assert c["before"]["q1_lower"] == c["after"]["q1_lower"] == 0.8


def test_a_deleted_rule_shows_what_was_lost(db):
    xz = _user(db, "PJXZ")
    p = _product(db)
    rule = create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH1_250UA",
                                        q1_lower=0.8), db=db, user=xz)

    delete_rule(rule.id, db=db, user=xz)

    [c] = _detail(db, xz)["changes"]
    assert c["kind"] == "removed"
    assert c["before"]["q1_lower"] == 0.8
    assert c["after"] is None


def test_each_version_shows_only_its_own_change(db):
    """Four changes in an afternoon must read as four different things."""
    xz = _user(db, "PJXZ")
    p = _product(db)
    for name in ("A", "B", "C"):
        create_rule(ReviewRuleCreate(product_id=p.id, param_name=name), db=db, user=xz)

    params = [get_rule_revision(r.id, db=db, user=xz)["changes"][0]["param"]
              for r in db.query(RuleRevision).order_by(RuleRevision.version).all()]
    assert params == ["A", "B", "C"]


# ---------------------------------------------------------------------------
# Imports, and versions from before snapshots
# ---------------------------------------------------------------------------

def _rev(db, version, snapshot, **kw):
    r = RuleRevision(domain="PJXZ", version=version, action=kw.pop("action", "import"),
                     snapshot=snapshot, **kw)
    db.add(r)
    db.flush()
    return r


def _row(param, q1_lower):
    return {"product_code": "4746", "param_name": param, "q1_lower": q1_lower,
            "q1_upper": None, "q2_lower": None, "q2_upper": None,
            "q3_lower": None, "q3_upper": None}


def test_an_import_shows_the_values_it_replaced(db):
    """It never recorded them itself; the previous snapshot has them."""
    xz = _user(db, "PJXZ")
    _rev(db, 1, [_row("VTH", 0.5)])
    rev = _rev(db, 2, [_row("VTH", 0.8)], file_name="管控標準.xlsx",
               changes=[{"product": "4746", "param": "VTH", "q1": [0.8, None]}])

    [c] = get_rule_revision(rev.id, db=db, user=xz)["changes"]
    assert c["kind"] == "changed"
    assert (c["before"]["q1_lower"], c["after"]["q1_lower"]) == (0.5, 0.8)


def test_the_first_version_shows_everything_as_added(db):
    xz = _user(db, "PJXZ")
    rev = _rev(db, 1, [_row("VTH", 0.5), _row("BVDS", 1.0)])

    out = get_rule_revision(rev.id, db=db, user=xz)
    assert out["previousVersion"] is None
    assert [c["kind"] for c in out["changes"]] == ["added", "added"]


def test_a_version_from_before_snapshots_falls_back_to_what_it_recorded(db):
    xz = _user(db, "PJXZ")
    _rev(db, 1, None)
    rev = _rev(db, 2, None,
               changes=[{"product": "4746", "param": "VTH", "q1": [0.8, 1.5]}])

    out = get_rule_revision(rev.id, db=db, user=xz)
    assert out["diffSource"] == "recorded"
    [c] = out["changes"]
    assert c["kind"] == "written"        # what it wrote; what it replaced is lost
    assert c["before"] is None
    assert c["after"]["q1_upper"] == 1.5


def test_a_previous_version_without_a_snapshot_also_falls_back(db):
    """Diffing against nothing would call every rule new."""
    xz = _user(db, "PJXZ")
    _rev(db, 1, None)
    rev = _rev(db, 2, [_row("VTH", 0.8)], action="edit",
               changes=[{"product": "4746", "param": "VTH", "action": "create",
                         "limits": {"q1_lower": 0.8}}])

    out = get_rule_revision(rev.id, db=db, user=xz)
    assert out["diffSource"] == "recorded"
    assert out["changes"][0]["kind"] == "added"


# ---------------------------------------------------------------------------
# Who may read it
# ---------------------------------------------------------------------------

def test_a_site_cannot_read_another_sites_version(db):
    rev = _rev(db, 1, [_row("VTH", 0.5)])

    with pytest.raises(HTTPException) as e:
        get_rule_revision(rev.id, db=db, user=_user(db, "WXPJ"))
    assert e.value.status_code == 404


def test_an_admin_can_read_any_sites_version(db):
    rev = _rev(db, 1, [_row("VTH", 0.5)])

    out = get_rule_revision(rev.id, db=db, user=_user(db, None, role="admin"))
    assert out["version"] == 1


def test_the_list_names_who_made_each_version(db):
    xz = _user(db, "PJXZ")
    p = _product(db)
    create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH"), db=db, user=xz)

    [row] = list_rule_revisions(site="", limit=50, db=db, user=xz)
    assert row["changedByName"] == "戚邦杰"
