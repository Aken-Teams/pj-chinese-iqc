# -*- coding: utf-8 -*-
"""Moving a 型號 to the vendor it really comes from (無錫, 2026-12-08).

LV-WMP0007A, a 大中 part, was read with 世界先进's template and filed under
VIS. Nothing could move it; it could not be deleted while it had lots; and
大中's own uploads of it were refused as belonging to another vendor.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.audit import AuditLog
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.user import User
from app.models.vendor import Vendor, VendorDomain
from app.routers.vendors import update_product_vendor
from app.schemas.vendor import ProductVendorUpdate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add_all([Vendor(id=1, code="VIS", name="世界先进"), Vendor(id=2, code="WMP", name="大中"),
               Vendor(id=3, code="JJW", name="捷捷微")])
    s.add_all([VendorDomain(vendor_id=1, domain="WXPJ"), VendorDomain(vendor_id=3, domain="PJXZ")])
    s.add(Product(id=10, product_code="LV-WMP0007A", vendor_id=1, domain="WXPJ"))
    s.add(ReviewRule(product_id=10, param_name="VTH", q1_lower=1, q1_upper=2))
    s.add(Lot(id=5, lot_id="HBH901", product_id=10, domain="WXPJ"))
    s.add(User(id=1, employee_id="wx", name="無錫", password_hash="x", role="user", domain="WXPJ"))
    s.commit()
    yield s
    s.close()


def test_the_product_moves_with_its_rules_and_lots(db):
    user = db.get(User, 1)
    out = update_product_vendor(10, ProductVendorUpdate(vendor_id=2), db=db, user=user)
    assert out.vendor_code == "WMP"
    assert db.get(Product, 10).vendor_id == 2
    # Rules and lots hang off the product: still there, now under 大中.
    assert db.query(ReviewRule).filter(ReviewRule.product_id == 10).count() == 1
    assert db.get(Lot, 5).product_id == 10
    log = db.query(AuditLog).filter(AuditLog.action == "move_product_vendor").one()
    assert "VIS" in log.summary and "WMP" in log.summary


def test_a_site_cannot_move_to_another_sites_vendor(db):
    with pytest.raises(HTTPException) as e:
        update_product_vendor(10, ProductVendorUpdate(vendor_id=3), db=db, user=db.get(User, 1))
    assert e.value.status_code == 404


def test_a_site_cannot_move_another_sites_product(db):
    db.add(User(id=2, employee_id="xz", name="徐州", password_hash="x", role="user", domain="PJXZ"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        update_product_vendor(10, ProductVendorUpdate(vendor_id=2), db=db, user=db.get(User, 2))
    assert e.value.status_code == 404
