# -*- coding: utf-8 -*-
"""The 型號 decides the vendor; a template only says how to read (2026-12-08).

無錫's 世界先进, 绿星 and 大中 ship one tester format. 大中's HBR553 file read
identically under all three templates, and 世界先进's won on six extra rows -
so LV-WMP0007A was created under VIS. Once moved to 大中, the next upload read
with VIS's template was refused outright as belonging to another vendor.
Templates can also be moved to the vendor they belong to.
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
from app.models.user import User
from app.models.vendor import Vendor, VendorDomain, VendorFormat
from app.routers.upload import _ERR, _persist_result, _product_vendor
from app.routers.vendors import update_format
from app.schemas.vendor import VendorFormatUpdate
from app.services.parser.base import ParsedWafer, ParseResult

SITE = "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add_all([Vendor(id=1, code="VIS", name="世界先进"), Vendor(id=2, code="WMP", name="大中"),
               Vendor(id=3, code="JJW", name="捷捷微")])
    s.add(VendorDomain(vendor_id=3, domain="PJXZ"))
    s.add(Product(id=10, product_code="LV-WMP0007A", vendor_id=2, domain=SITE))
    s.add(User(id=1, employee_id="wx", name="無錫", password_hash="x", role="user", domain=SITE))
    s.commit()
    yield s
    s.close()


def _result(vendor="VIS", product="LV-WMP0007A"):
    return ParseResult(product_id=product, lot_id="HBR553", mark_lot_id=None, test_program=None,
                       vendor_code=vendor, wafers=[ParsedWafer(wafer_id="01", gross_die=5,
                                                               bin1_count=5, dies=[])],
                       cp_specs=[], param_names=["VTH1"], total_rows=5)


def test_a_known_product_files_the_lot_under_its_own_vendor(db):
    out = _persist_result(_result("VIS"), db, _ERR["zh-TW"], domain=SITE, user=db.get(User, 1))
    assert (out["vendor"], out["readWith"]) == ("WMP", "VIS")
    lot = db.query(Lot).filter(Lot.lot_id == "HBR553").one()
    assert lot.product_id == 10
    assert db.get(Product, 10).vendor_id == 2           # the product is not moved back
    log = db.query(AuditLog).filter(AuditLog.action == "create_upload").one()
    assert log.summary.startswith("WMP /") and "以 VIS 模板讀取" in log.summary


def test_a_new_product_still_takes_the_templates_vendor(db):
    out = _persist_result(_result("VIS", "RDWF0DAS9"), db, _ERR["zh-TW"], domain=SITE)
    assert (out["vendor"], out["readWith"]) == ("VIS", None)


def test_preview_names_the_products_vendor(db):
    assert _product_vendor(db, "LV-WMP0007A", SITE).code == "WMP"
    assert _product_vendor(db, "LV-WMP0007A", "PJXZ") is None   # another site's product
    assert _product_vendor(db, "NOPE", SITE) is None


def _fmt(db, domain=SITE, vendor_id=1):
    f = VendorFormat(vendor_id=vendor_id, format_name="HBR553-01", domain=domain, header_row=19,
                     data_start_row=30, electrical_start_col=6, bin_col=3)
    db.add(f)
    db.commit()
    return f


def test_a_template_moves_to_its_vendor(db):
    f = _fmt(db)
    update_format(1, f.id, VendorFormatUpdate(vendor_id=2), db=db, user=db.get(User, 1))
    assert db.get(VendorFormat, f.id).vendor_id == 2
    log = db.query(AuditLog).filter(AuditLog.action == "update_format").one()
    assert "VIS" in log.summary and "WMP" in log.summary


def test_not_to_a_vendor_the_site_cannot_see(db):
    f = _fmt(db)
    with pytest.raises(HTTPException) as e:
        update_format(1, f.id, VendorFormatUpdate(vendor_id=3), db=db, user=db.get(User, 1))
    assert e.value.status_code == 404


def test_a_shared_site_cannot_move_it(db):
    f = _fmt(db, domain="PJXZ")
    f.shares = []
    from app.models.vendor import VendorFormatDomain
    db.add(VendorFormatDomain(vendor_format_id=f.id, domain=SITE))
    db.commit()
    with pytest.raises(HTTPException) as e:
        update_format(1, f.id, VendorFormatUpdate(vendor_id=2), db=db, user=db.get(User, 1))
    assert e.value.status_code == 403
