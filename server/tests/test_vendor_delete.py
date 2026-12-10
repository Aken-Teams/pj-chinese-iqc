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


# 2026-12-10: specs are never deleted with a vendor - 璟茂 had 2,787 VBA rules
# and no lots, and one click would have taken them. Such a vendor is switched
# off instead, per 廠區.

class _Site:
    id = 2
    name = "wx"
    employee_id = "wx"
    role = "user"
    domain = "PANJIT"


def test_a_vendor_with_specs_is_refused_and_keeps_them(db):
    from app.models.review import ReviewRule
    from app.routers.vendors import delete_vendor
    db.add(Product(id=1, product_code="WAF1", vendor_id=16, domain="PANJIT"))
    db.add(ReviewRule(product_id=1, param_name="VF"))
    db.commit()
    with pytest.raises(HTTPException) as e:
        delete_vendor(16, db, _Admin())
    assert e.value.status_code == 400 and "停用" in e.value.detail and "1 條規格" in e.value.detail
    assert db.query(ReviewRule).count() == 1 and db.query(Vendor).count() == 1


def test_switching_off_keeps_everything_and_stops_that_site_only(db):
    from app.models.review import ReviewRule
    from app.routers.upload import _ERR, _refuse_disabled
    from app.routers.vendors import VendorSiteRequest, disable_vendor, enable_vendor, list_vendors
    db.add(Product(id=1, product_code="WAF1", vendor_id=16, domain="PANJIT"))
    db.add(ReviewRule(product_id=1, param_name="VF"))
    db.add(Lot(lot_id="L1", product_id=1, domain="PANJIT"))
    db.commit()
    assert disable_vendor(16, VendorSiteRequest(), db, _Site())["site"] == "PANJIT"
    v = db.get(Vendor, 16)
    with pytest.raises(HTTPException) as e:
        _refuse_disabled(db, v, "PANJIT", _ERR["zh-TW"])
    assert "停用" in e.value.detail
    _refuse_disabled(db, v, "WXPJ", _ERR["zh-TW"])           # another site: unaffected
    assert db.query(ReviewRule).count() == 1 and db.query(Lot).count() == 1
    assert [x.disabledSites for x in list_vendors(site="", db=db, user=_Site(), q="") if x.id == 16] == [["PANJIT"]]
    enable_vendor(16, VendorSiteRequest(), db, _Site())
    _refuse_disabled(db, v, "PANJIT", _ERR["zh-TW"])


def test_an_admin_names_the_site_when_the_vendor_has_several(db):
    from app.routers.vendors import VendorSiteRequest, disable_vendor
    db.add(VendorDomain(vendor_id=16, domain="WXPJ"))
    db.commit()
    with pytest.raises(HTTPException):
        disable_vendor(16, VendorSiteRequest(), db, _Admin())
    assert disable_vendor(16, VendorSiteRequest(site="WXPJ"), db, _Admin())["site"] == "WXPJ"


def test_detection_skips_a_vendor_switched_off_here(db):
    from app.models.vendor import VendorSiteDisabled
    from app.services.vendor_status import disabled_vendor_ids
    db.add(VendorSiteDisabled(vendor_id=16, domain="PANJIT"))
    db.commit()
    assert disabled_vendor_ids(db, "PANJIT") == {16}
    assert disabled_vendor_ids(db, "WXPJ") == set() and disabled_vendor_ids(db, None) == set()
