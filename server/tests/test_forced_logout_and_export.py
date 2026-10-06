# -*- coding: utf-8 -*-
"""Two consequences of one site working under the shared admin account.

無錫 stayed signed in as ADMIN for months. The password had been changed, but
tokens carry no expiry, so the browser never asked again — and every file they
uploaded was tagged with the admin's site instead of 無錫's. That is why their
uploads "did not match" and why 徐州's data kept appearing as theirs.

The first half here is the way out: a token is stamped with the auth epoch in
force when it was issued, and raising the epoch on deploy ends every session at
once.

The second is the damage one of those failed uploads left. 無錫 entered 16
rules for PJ0074N600F1R3 by hand; the upload that would have given it CP data
went in under the wrong account and failed. The product therefore had rules but
no lot, and the exporter — which took its parameter names from the most recent
lot — dropped it from the site's own round-trip file. The limits they had just
typed in were missing from the one file they edit limits in.
"""

import io

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.app_setting import AppSetting
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.spec import CpSpec
from app.models.vendor import Vendor
from app.services import auth_epoch
from app.services.rules_export import build_rules_workbook

WX = "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="DBH", name="東部高科"))
    session.flush()
    yield session
    session.close()


class TestAuthEpoch:
    def test_missing_row_is_one_not_anything_goes(self, db):
        """A database predating migration 023 has no row. Reading that as
        'accept any token' would quietly disable the whole mechanism."""
        assert auth_epoch.current(db) == 1

    def test_a_corrupt_value_also_falls_back_to_one(self, db):
        db.add(AppSetting(key=auth_epoch.KEY, value="not a number"))
        db.flush()
        assert auth_epoch.current(db) == 1

    def test_bump_invalidates_every_earlier_token(self, db):
        issued_at = auth_epoch.current(db)
        auth_epoch.bump(db, actor_id=9, note="部署")
        db.flush()
        # This is the comparison get_current_user makes.
        assert issued_at < auth_epoch.current(db)

    def test_bump_records_who_and_why(self, db):
        auth_epoch.bump(db, actor_id=9, note="2026-10 部署")
        db.flush()
        row = db.query(AppSetting).filter(AppSetting.key == auth_epoch.KEY).one()
        assert row.updated_by == 9
        assert row.note == "2026-10 部署"


def _product(db, code, *, rules=0, params=("BVDSS_Pre1", "IDSS_OS"), lot=False):
    p = Product(vendor_id=1, product_code=code, domain=WX)
    db.add(p)
    db.flush()
    for name in params[:rules]:
        db.add(ReviewRule(product_id=p.id, param_name=name, q1_lower=0.3, q1_upper=5.4))
    if lot:
        line = Lot(lot_id=code + "-01", product_id=p.id, domain=WX)
        db.add(line)
        db.flush()
        for name in params:
            db.add(CpSpec(lot_id=line.id, param_name=name, lower_limit=0.3, upper_limit=5.4))
    db.flush()
    return p


def _codes(data: bytes, sheet: str) -> list[str]:
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb[sheet]
    return [ws.cell(r, 1).value for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value]


class TestExportKeepsConfiguredProducts:
    def test_a_product_with_rules_but_no_data_is_still_exported(self, db):
        """The PJ0074N600F1R3 case. The sheet is what the site edits its limits
        in; a product whose limits they just entered cannot be missing from it."""
        _product(db, "PJ0074N600F1R3", rules=2)
        _product(db, "PJ0120N600G1", rules=2, lot=True)

        data, _ = build_rules_workbook(db, WX)
        assert _codes(data, "DBH") == ["PJ0074N600F1R3", "PJ0120N600G1"]

    def test_its_columns_come_from_the_rules_it_has(self, db):
        """With no CP file there is nothing else to name the columns after, and
        a row with no columns would round-trip as an empty product."""
        _product(db, "PJ0074N600F1R3", rules=2)

        wb = openpyxl.load_workbook(io.BytesIO(build_rules_workbook(db, WX)[0]))
        ws = wb["DBH"]
        params = [ws.cell(2, c).value for c in range(4, ws.max_column + 1)
                  if ws.cell(2, c).value]
        assert params == ["BVDSS_Pre1", "IDSS_OS"]

    def test_a_product_with_neither_is_still_skipped(self, db):
        """The case the original rule was written for: a row that is a limit
        nothing can ever be checked against."""
        _product(db, "EMPTY_ONE")
        _product(db, "PJ0120N600G1", rules=2, lot=True)

        data, _ = build_rules_workbook(db, WX)
        assert _codes(data, "DBH") == ["PJ0120N600G1"]

    def test_cp_names_still_win_over_rule_names(self, db):
        """A fab that renames a parameter between programs should have the sheet
        follow the file, not the older rule — the fallback must stay a fallback.
        """
        p = _product(db, "PJ0120N600G1", lot=True, params=("VTH3",))
        db.add(ReviewRule(product_id=p.id, param_name="VTH1"))
        db.flush()

        wb = openpyxl.load_workbook(io.BytesIO(build_rules_workbook(db, WX)[0]))
        ws = wb["DBH"]
        params = [ws.cell(2, c).value for c in range(4, ws.max_column + 1)
                  if ws.cell(2, c).value]
        assert params == ["VTH3"]
