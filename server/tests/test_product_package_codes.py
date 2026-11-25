# -*- coding: utf-8 -*-
"""Every 封裝型號 a chip is sold under, not only the first.

In 徐州's control standard, 6 of 15 Product IDs carry two or three package
codes, all with the same limits — J007A ships as PJA3405, PJA3407 and
PJA3407E. Import kept the first and dropped the rest. A sheet keyed on one of
the dropped names (the 電性管控表 is keyed on 強茂型號) could not find its
chip and was rejected as "找不到 Product ID".

Today's 電性管控表 happens to name only the first package of each chip, which
is why nothing has failed yet. These tests drive the real import-confirm path,
which the older tests never did: their helper did not record package codes.
"""

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product, ProductPackageCode
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.rules import import_confirm
from app.schemas.rules import RuleImportItem, RulesImportConfirmRequest
from app.services.rules_import_parser import build_import_preview, parse_review_rules_excel
from app.services.site_copy import copy_product_to_site

STANDARD = os.path.join(os.path.dirname(__file__), "..", "..",
                        "data", "徐州", "PJXZ晶片CP data审核管控标准.xlsx")
DOMAIN = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add_all([Vendor(code="JJW", name="捷捷微"), Vendor(code="XRW", name="祥瑞微")])
    session.flush()
    yield session
    session.close()


def _user(db):
    u = User(employee_id="xz", name="測試員", password_hash="x", role="user",
             domain=DOMAIN)
    db.add(u)
    db.flush()
    return u


def _confirm(db, user, rows):
    """Apply preview rows through the real import-confirm, as the screen does."""
    fields = RuleImportItem.model_fields
    items = [RuleImportItem(**{k: r.get(k) for k in fields if k in r and k != "param_name"},
                            param_name=r.get("param_name_matched") or r["param_name_excel"])
             for r in rows]
    import_confirm(RulesImportConfirmRequest(file_path="", rules=items, site=DOMAIN),
                   lang="zh-TW", db=db, user=user)


def _import_standard(db, user):
    if not os.path.exists(STANDARD):
        pytest.skip("控管標準檔不在 data/徐州/")
    rows = build_import_preview(db, parse_review_rules_excel(STANDARD)["rules"], DOMAIN)
    _confirm(db, user, rows)


def _codes(db, product_code):
    p = db.query(Product).filter(Product.product_code == product_code).one()
    return sorted(c.package_code for c in p.package_codes)


def _sheet_row(model, pjxz):
    """A 電性管控表 row: keyed on model number and package code, no Product ID."""
    return {"product_code": "", "product_code_pjxz": pjxz, "external_code": model,
            "vendor_code": "JJW", "param_name_excel": "VTH",
            "q1_lower": 0.5, "q1_upper": 1.4, "q2_lower": None, "q2_upper": None,
            "q3_lower": 0.53, "q3_upper": 1.1}


# ---------------------------------------------------------------------------

def test_every_package_code_is_recorded(db):
    _import_standard(db, _user(db))

    assert _codes(db, "J007A") == ["PJA3405_R1_005A1", "PJA3407E_R1_005A1",
                                   "PJA3407_R1_005A1"]
    assert _codes(db, "4746") == ["PJA138KA_R1_005A2", "PJT138KA_R1_005A3"]


def test_the_original_column_keeps_the_first_one(db):
    """Left as it was, so nothing reading it changes."""
    _import_standard(db, _user(db))

    j007a = db.query(Product).filter(Product.product_code == "J007A").one()
    assert j007a.package_code == "PJA3405_R1_005A1"


def test_importing_again_does_not_duplicate_them(db):
    user = _user(db)
    _import_standard(db, user)
    _import_standard(db, user)

    assert len(_codes(db, "J007A")) == 3


@pytest.mark.parametrize("pjxz", ["PJA3407_R1_005A1", "PJA3407E_R1_005A1"])
def test_a_sheet_naming_a_later_package_finds_its_chip(db, pjxz):
    """The failure this fixes: these were dropped, so the row was rejected."""
    _import_standard(db, _user(db))

    [row] = build_import_preview(db, [_sheet_row("JMT3407AJ", pjxz)], DOMAIN)

    assert row["status"] != "no_product_id"
    assert row["product_code"] == "J007A"


def test_an_unknown_package_is_still_reported_not_guessed(db):
    """A model number covers several packages; a package nobody recorded must
    not be filed under the model number's chip on a guess."""
    _import_standard(db, _user(db))

    [row] = build_import_preview(db, [_sheet_row("JMT3407AJ", "PJA9999_R1_005A1")], DOMAIN)

    assert row["status"] == "no_product_id"


def test_the_real_control_table_still_resolves_the_same(db, tmp_path):
    """Both real files, through the real confirm path. Only JMT3400LJ — absent
    from the standard altogether — is unresolved, as before."""
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    import test_xuzhou_control_tables as T

    _import_standard(db, _user(db))
    table = T._embedded_control_table(tmp_path)
    rows = build_import_preview(db, parse_review_rules_excel(table)["rules"], DOMAIN)

    assert {r["product_code"] for r in rows if r["status"] == "no_product_id"} == {"JMT3400LJ"}


def test_a_copy_to_another_site_carries_its_package_codes(db):
    _import_standard(db, _user(db))
    j007a = db.query(Product).filter(Product.product_code == "J007A").one()

    source = sorted(c.package_code for c in j007a.package_codes)

    result = copy_product_to_site(db, j007a.id, "WXPJ", actor_id=None)

    copy = db.query(Product).filter(Product.id == result.new_id).one()
    assert copy.domain == "WXPJ"
    assert sorted(c.package_code for c in copy.package_codes) == source
    assert len(source) == 3


def test_deleting_a_product_takes_its_package_codes_with_it(db):
    _import_standard(db, _user(db))
    j007a = db.query(Product).filter(Product.product_code == "J007A").one()
    for r in list(j007a.review_rules):
        db.delete(r)
    db.flush()

    pid = j007a.id
    db.delete(j007a)
    db.flush()

    assert db.query(ProductPackageCode).filter(
        ProductPackageCode.product_id == pid).count() == 0
