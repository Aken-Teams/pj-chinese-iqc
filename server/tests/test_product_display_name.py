# -*- coding: utf-8 -*-
"""A product name people can change, beside the code they cannot.

徐州 asked for 型號 names that can be edited — "4845" means nothing to an
operator, and not recognising it is how a rule ended up filed under a
template's name instead. The code itself cannot be what changes: each CP
upload finds its product by the Product ID in the file, so a renamed code
would send the next 4845 file to a new product with no rules.

So the name is separate, and every lookup keeps using the code.
"""

import importlib.util
import os

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.audit import AuditLog
from app.models.lot import Lot
from app.models.product import Product
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.history import lot_filter_options
from app.routers.vendors import list_products, update_product_display_name
from app.schemas.vendor import ProductDisplayNameUpdate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="XRW", name="祥瑞微"))
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain}-{role}", name="測試員", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _product(db, code="4845", domain="PJXZ", name=None):
    p = Product(product_code=code, vendor_id=1, domain=domain, display_name=name)
    db.add(p)
    db.flush()
    return p


def _rename(db, p, name, user):
    return update_product_display_name(
        p.id, ProductDisplayNameUpdate(display_name=name), db=db, user=user)


# ---------------------------------------------------------------------------
# Renaming
# ---------------------------------------------------------------------------

def test_a_product_can_be_given_a_name(db):
    p = _product(db)

    out = _rename(db, p, "CRMTL136SKY", _user(db, "PJXZ"))

    assert out.display_name == "CRMTL136SKY"


def test_the_code_is_never_changed(db):
    """What the next upload of this Product ID will look for."""
    p = _product(db)

    _rename(db, p, "CRMTL136SKY", _user(db, "PJXZ"))

    found = (db.query(Product)
             .filter(Product.product_code == "4845", Product.domain == "PJXZ").one())
    assert found.id == p.id


@pytest.mark.parametrize("name", ["", "   ", None, "4845"])
def test_an_empty_name_or_the_code_itself_goes_back_to_the_code(db, name):
    p = _product(db, name="舊名稱")

    assert _rename(db, p, name, _user(db, "PJXZ")).display_name is None


def test_a_rename_is_on_the_audit_trail(db):
    p = _product(db)

    _rename(db, p, "CRMTL136SKY", _user(db, "PJXZ"))

    row = db.query(AuditLog).filter(AuditLog.action == "rename_product").one()
    assert "4845" in row.summary and "CRMTL136SKY" in row.summary


@pytest.mark.parametrize("taken", ["CRMTL136SKY", "crmtl136sky", "4746"])
def test_a_name_cannot_repeat_another_products_name_or_code(db, taken):
    """The dropdowns show them side by side; two reading the same is the
    confusion this exists to remove."""
    _product(db, "4746", name="CRMTL136SKY")
    p = _product(db)

    with pytest.raises(HTTPException) as e:
        _rename(db, p, taken, _user(db, "PJXZ"))
    assert e.value.status_code == 400
    assert p.display_name is None


def test_another_site_may_use_the_same_name(db):
    _product(db, "4746", domain="WXPJ", name="CRMTL136SKY")
    p = _product(db)

    assert _rename(db, p, "CRMTL136SKY", _user(db, "PJXZ")).display_name == "CRMTL136SKY"


def test_a_site_cannot_rename_another_sites_product(db):
    p = _product(db, domain="WXPJ")

    with pytest.raises(HTTPException) as e:
        _rename(db, p, "X", _user(db, "PJXZ"))
    assert e.value.status_code == 404


# ---------------------------------------------------------------------------
# Where the name is read
# ---------------------------------------------------------------------------

def test_the_product_list_carries_the_name(db):
    _product(db, name="CRMTL136SKY")

    [row] = list_products(site="", db=db, user=_user(db, "PJXZ"))

    assert (row.product_code, row.display_name) == ("4845", "CRMTL136SKY")


def test_cp_review_filters_keep_codes_and_add_names(db):
    """The value stays the code — it is what matches the lots."""
    p = _product(db, name="CRMTL136SKY")
    q = _product(db, "4746")
    db.add_all([Lot(lot_id="APAJ98", product_id=p.id, domain="PJXZ"),
                Lot(lot_id="AQS221", product_id=q.id, domain="PJXZ")])
    db.flush()

    out = lot_filter_options(vendor="", product="", site="", db=db,
                             user=_user(db, "PJXZ"))

    assert out["products"] == ["4746", "4845"]
    assert out["productLabels"] == {"4845": "CRMTL136SKY"}


# ---------------------------------------------------------------------------
# Migration 031
# ---------------------------------------------------------------------------

def test_the_migration_adds_the_column_once():
    path = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions",
                        "031_product_display_name.py")
    spec = importlib.util.spec_from_file_location("m031", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, product_code VARCHAR(50))"))
    for _ in range(2):   # the second run must be a no-op
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()

    cols = {c["name"] for c in inspect(engine).get_columns("products")}
    assert "display_name" in cols
