"""A product's 廠區: who may change it, and what a missing one actually means.

無錫's 審核規則 page showed PJ0074N600F1R3 with 16 rules and no site badge.
That is not "shared" — scope_products_by_domain matches on equality, so a
product with a null 廠區 is invisible to every site user and visible only to an
admin, who bypasses the filter. The product 無錫 were trying to set up could
not be seen by anyone at 無錫.

It got there because a product's site is decided at creation — from the
uploader, or from whoever ran the rules import — and an admin has no site of
their own. Nothing could change it afterwards either.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.dependencies import scope_products_by_domain
from app.models.product import Product
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.vendors import update_product_domain
from app.schemas.vendor import ProductDomainUpdate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="DBH", name="東部高科"))
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain}-{role}", name="t", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _product(db, code, domain):
    p = Product(product_code=code, vendor_id=1, domain=domain)
    db.add(p)
    db.flush()
    return p


# ---------------------------------------------------------------------------
# what a null 廠區 actually costs
# ---------------------------------------------------------------------------

def test_a_product_with_no_site_is_invisible_to_every_site(db):
    """The finding, stated as a test: null is not shared."""
    _product(db, "PJ0074N600F1R3", None)
    _product(db, "PJ0120N600G1", "WXPJ")

    wx = _user(db, "WXPJ")
    visible = scope_products_by_domain(db.query(Product), wx).all()

    assert [p.product_code for p in visible] == ["PJ0120N600G1"]


def test_an_admin_sees_it_which_is_why_it_went_unnoticed(db):
    _product(db, "PJ0074N600F1R3", None)

    admin = _user(db, None, role="admin")
    visible = scope_products_by_domain(db.query(Product), admin).all()

    assert [p.product_code for p in visible] == ["PJ0074N600F1R3"]


# ---------------------------------------------------------------------------
# reassigning
# ---------------------------------------------------------------------------

def test_an_admin_can_rescue_an_unassigned_product(db):
    product = _product(db, "PJ0074N600F1R3", None)
    admin = _user(db, None, role="admin")

    out = update_product_domain(product.id, ProductDomainUpdate(domain="WXPJ"), db, admin)

    assert out.domain == "WXPJ"
    wx = _user(db, "WXPJ")
    assert scope_products_by_domain(db.query(Product), wx).count() == 1


def test_a_site_user_cannot_touch_a_product_they_cannot_see(db):
    """Including the unassigned ones — which is why an admin has to do it."""
    product = _product(db, "PJ0074N600F1R3", None)
    wx = _user(db, "WXPJ")

    with pytest.raises(HTTPException) as exc:
        update_product_domain(product.id, ProductDomainUpdate(domain="WXPJ"), db, wx)

    assert exc.value.status_code == 404


def test_a_site_user_cannot_hand_a_product_to_a_third_site(db):
    product = _product(db, "PJ0120N600G1", "WXPJ")
    wx = _user(db, "WXPJ")

    with pytest.raises(HTTPException) as exc:
        update_product_domain(product.id, ProductDomainUpdate(domain="PJXZ"), db, wx)

    assert exc.value.status_code == 403


def test_a_site_user_may_unassign_their_own_product(db):
    """Giving it up is theirs to do; taking someone else's is not."""
    product = _product(db, "PJ0120N600G1", "WXPJ")
    wx = _user(db, "WXPJ")

    out = update_product_domain(product.id, ProductDomainUpdate(domain=None), db, wx)

    assert out.domain is None


def test_moving_into_a_site_that_already_has_the_code_is_refused(db):
    """product_code is unique per site. Better a clear message than a database
    integrity error surfacing as a 500."""
    _product(db, "PJ0120N600G1", "PJXZ")
    moving = _product(db, "PJ0120N600G1", "WXPJ")
    admin = _user(db, None, role="admin")

    with pytest.raises(HTTPException) as exc:
        update_product_domain(moving.id, ProductDomainUpdate(domain="PJXZ"), db, admin)

    assert exc.value.status_code == 400
    assert "PJ0120N600G1" in exc.value.detail
