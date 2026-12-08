# -*- coding: utf-8 -*-
"""CP 規格庫: CP limits per product across lots; a person adopts one."""

import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.spec import CpSpec
from app.models.user import User
from app.routers.cp_library import AdoptItem, AdoptRequest, adopt, library


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Product(id=1, product_code="MMP4569M", domain="PANJIT"))
    s.add(User(id=1, employee_id="pj", name="強茂", password_hash="x", role="user", domain="PANJIT"))
    for i, (lo, hi, day) in enumerate([(1.0, 2.5, 1), (1.0, 2.5, 2), (1.2, 2.4, 3)], start=1):
        s.add(Lot(id=i, lot_id=f"L{i}", product_id=1, domain="PANJIT",
                  test_date=dt.datetime(2026, 12, day)))
        s.add(CpSpec(lot_id=i, param_name="VTH", lower_limit=lo, upper_limit=hi, unit="V"))
        s.add(CpSpec(lot_id=i, param_name="IGSS", lower_limit=None, upper_limit=100, unit="nA"))
    s.commit()
    yield s
    s.close()


def test_variants_counted_and_conflicts_flagged(db):
    out = library(1, db=db, user=db.get(User, 1))
    vth = next(p for p in out["params"] if p["param"] == "VTH")
    assert vth["conflict"] is True
    assert [(v["lower"], v["upper"], v["lots"]) for v in vth["variants"]] == [(1.0, 2.5, 2), (1.2, 2.4, 1)]
    assert vth["variants"][1]["latest_lot"] == "L3"
    igss = next(p for p in out["params"] if p["param"] == "IGSS")
    assert igss["conflict"] is False and igss["current"] is None


def test_adopt_sets_the_cp_level_rule(db):
    out = adopt(1, AdoptRequest(items=[AdoptItem(param="VTH", lower=1.2, upper=2.4)]),
                db=db, user=db.get(User, 1))
    assert out["adopted"] == 1
    r = db.query(ReviewRule).one()
    assert (r.param_name, float(r.q1_lower), float(r.q1_upper), r.group_id) == ("VTH", 1.2, 2.4, None)
    vth = next(p for p in library(1, db=db, user=db.get(User, 1))["params"] if p["param"] == "VTH")
    assert vth["adopted"] is True and [float(x) for x in vth["current"]] == [1.2, 2.4]
