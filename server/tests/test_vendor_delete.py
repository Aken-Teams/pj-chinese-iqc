# -*- coding: utf-8 -*-
"""Deleting a vendor with nothing shipped: its computed scores and per-vendor
judging bars go with it (they used to block the delete with a bare 500)."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewThreshold
from app.models.vendor import Vendor, VendorDomain
from app.models.vendor_score import VendorScore


class _Admin:
    id = 1
    name = "admin"
    role = "admin"
    domain = None


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Vendor(id=16, code="DB", name="DB Hitek"))
    s.add(VendorDomain(vendor_id=16, domain="PANJIT"))
    s.add(VendorScore(vendor_id=16, period="2026-09", score=0))
    s.add(ReviewThreshold(domain="PANJIT", vendor_id=16, level="q3", pass_min=0.95, warn_min=0.9))
    s.commit()
    yield s
    s.close()


def test_scores_and_bars_go_with_the_vendor(db):
    from app.routers.vendors import delete_vendor
    assert delete_vendor(16, db, _Admin())["success"]
    assert db.query(Vendor).count() == 0
    assert db.query(VendorScore).count() == 0 and db.query(ReviewThreshold).count() == 0


def test_a_vendor_with_lots_is_still_refused(db):
    from app.routers.vendors import delete_vendor
    db.add(Product(id=1, product_code="X", vendor_id=16, domain="PANJIT"))
    db.add(Lot(lot_id="L1", product_id=1, domain="PANJIT"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        delete_vendor(16, db, _Admin())
    assert e.value.status_code == 400
    assert db.query(VendorScore).count() == 1
