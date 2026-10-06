# -*- coding: utf-8 -*-
"""Reading the sheet a plant already maintains, without making them retype it.

Both plants keep their limits in a workbook headed 晶片供應商 / 晶片型號 /
強茂型號, and neither has a Product ID column — so neither could be imported.
The customer's expectation is reasonable: this is their working file, and
rekeying it into our template is the manual step a system is supposed to remove.

The same column means different things at each plant, which is the whole
difficulty:

    無錫   晶片型號 PJ0120N600G1   is the Product ID; their CP files report it
    徐州   晶片型號 JMT3401AJ      is the vendor's model number, and their CP
                                  files report J006A instead

So a name is tried as a Product ID first — which settles 無錫 with no setup —
and only then as the alternate keys recorded from 徐州's control standard,
which is the only thing that can settle 徐州.

The second half is parameter names: "RDSON  @10V" is a datasheet heading and
"RDS1_-10V&Bin7" is a test, and no amount of string similarity bridges them.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.models.die_data import DieData, ElectricalValue
from app.services.rules_import_parser import (
    build_import_preview, match_datasheet_heading)

XZ, WX = "PJXZ", "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add_all([Vendor(code="JJW", name="捷捷微"), Vendor(code="DBH", name="東部高科")])
    s.flush()
    yield s
    s.close()


def _product(db, code, domain, vendor_id=1, cp_params=(), **kw):
    p = Product(product_code=code, domain=domain, vendor_id=vendor_id, **kw)
    db.add(p)
    db.flush()
    if cp_params:
        lot = Lot(lot_id=code + "-01", product_id=p.id, domain=domain)
        db.add(lot)
        db.flush()
        w = Wafer(lot_id=lot.id, wafer_id=code + "-01-1")
        db.add(w)
        db.flush()
        # Explicit id: die_data.id is a BigInteger primary key, which SQLite
        # does not autoincrement the way MySQL does.
        d = DieData(id=w.id * 1000, wafer_id=w.id, x_coord=1, y_coord=1, bin=1)
        db.add(d)
        db.flush()
        for i, name in enumerate(cp_params):
            db.add(ElectricalValue(id=d.id + i, die_id=d.id,
                                   param_name=name, value=1.0))
        db.flush()
    return p


def _row(**kw):
    base = dict(vendor_code="JJW", product_code="", product_code_pjxz="",
                external_code="", param_name_excel="VTH1_250uA&Bin6",
                q1_lower=None, q1_upper=None, q2_lower=None, q2_upper=None,
                q3_lower=None, q3_upper=None)
    base.update(kw)
    return base


class TestWuxiSheetNeedsNoSetup:
    """無錫's 晶片型號 is the Product ID, so their file must simply work."""

    def test_the_model_column_is_tried_as_a_product_id(self, db):
        _product(db, "PJ0120N600G1", WX, vendor_id=2,
                 cp_params=["VTH1_250uA&Bin6"])
        out = build_import_preview(db, [_row(
            vendor_code="DBH",
            external_code="PJ0120N600G1",      # 晶片型號
            product_code_pjxz="PJMH120N60EC",  # 強茂型號
        )], domain=WX)
        assert out[0]["status"] != "no_product_id"
        assert out[0]["product_code"] == "PJ0120N600G1"

    def test_another_site_s_product_is_not_borrowed(self, db):
        """The same code exists at both plants; a 無錫 import must not resolve
        to 徐州's row."""
        _product(db, "PJ0120N600G1", XZ, vendor_id=2, cp_params=["VTH1_250uA&Bin6"])
        out = build_import_preview(db, [_row(
            vendor_code="DBH", external_code="PJ0120N600G1")], domain=WX)
        assert out[0]["status"] == "no_product_id"


class TestXuzhouSheetNeedsTheControlStandard:
    """徐州's 晶片型號 is not the Product ID, so it needs the mapping first."""

    def test_without_the_mapping_it_says_so(self, db):
        _product(db, "J006A", XZ, cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            external_code="JMT3401AJ", product_code_pjxz="PJA3401A_R1_005A1",
        )], domain=XZ)
        assert out[0]["status"] == "no_product_id"

    def test_the_package_code_resolves_it(self, db):
        _product(db, "J006A", XZ, package_code="PJA3401A_R1_005A1",
                 external_code="JMT3401AJ", cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            external_code="JMT3401AJ", product_code_pjxz="PJA3401A_R1_005A1",
            param_name_excel="VTH  @250uA",
        )], domain=XZ)
        assert out[0]["product_code"] == "J006A"
        assert out[0]["param_name_matched"] == "VTH1_-250uA&Bin6"

    def test_the_package_code_wins_over_the_model_number(self, db):
        """One 對外型號 covers several packages and they do not share limits —
        resolving by model number alone hands one package's numbers to another.
        """
        _product(db, "J001A", XZ, package_code="PJA3401_R1_005A1",
                 external_code="JMT3401LJ", cp_params=["VTH1_-250uA&Bin6"])
        _product(db, "J006A", XZ, package_code="PJA65P03_R1_005A1",
                 external_code="JMT3401LJ", cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            external_code="JMT3401LJ", product_code_pjxz="PJA65P03_R1_005A1",
        )], domain=XZ)
        assert out[0]["product_code"] == "J006A"


class TestDatasheetHeadings:
    """"RDSON  @10V" is a heading; "RDS1_-10V&Bin7" is a test."""

    def test_the_sign_comes_from_the_product_not_the_value(self):
        """RDSON is a resistance and is quoted positive on P-channel parts too.
        Matching on the value's sign rejected every P-channel row."""
        assert match_datasheet_heading(
            "RDSON  @10V", ["RDS1_-10V&Bin7", "RDS2_-4.5V&Bin7"]) == "RDS1_-10V&Bin7"

    def test_vth_keeps_its_polarity(self):
        assert match_datasheet_heading(
            "VTH  @250uA", ["VTH1_-250uA&Bin6", "VTH0_-5uA&Bin6"]) == "VTH1_-250uA&Bin6"

    def test_a_different_bias_is_not_a_match(self):
        assert match_datasheet_heading("RDSON  @2.5V", ["RDS1_10V&Bin7"]) is None

    def test_two_candidates_is_not_a_match(self):
        """Two tests at the same bias means only the person reading the
        datasheet knows which the limit is for. A guess looks configured and
        measures the wrong thing."""
        assert match_datasheet_heading(
            "RDSON  @4.5V", ["RDS1_4.5V&Bin7", "RDS2_4.5V&Bin7"]) is None

    def test_an_ordinary_test_name_is_left_alone(self):
        assert match_datasheet_heading("VTH1_250uA&Bin6", ["VTH1_250uA&Bin6"]) is None


class TestHeadingsAreNeverInvented:
    def test_a_heading_the_product_cannot_measure_is_blocked(self, db):
        """Importing it would create a rule named "RDSON  @2.5V" that no CP file
        will ever report: configured on screen, measuring nothing."""
        _product(db, "J006A", XZ, package_code="PJA3401A_R1_005A1",
                 cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3401A_R1_005A1", param_name_excel="RDSON  @2.5V",
        )], domain=XZ)
        assert out[0]["status"] == "no_cp_param"

    def test_a_product_with_no_cp_data_still_takes_the_name(self, db):
        """Setting limits ahead of a first delivery is normal; there is nothing
        to match against and the sheet's name is the only name there is."""
        p = _product(db, "J003A", XZ, package_code="PJA3415A_R1_005A1")
        db.add(ReviewRule(product_id=p.id, param_name="VTH1_250uA&Bin6"))
        db.flush()
        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3415A_R1_005A1", param_name_excel="RDSON  @4.5V",
        )], domain=XZ)
        assert out[0]["status"] == "new_param"

    def test_an_unknown_package_does_not_borrow_by_model_number(self, db):
        """One 對外型號 covers several packages with different limits. Once the
        site has package codes recorded, a package that matches none of them is
        unknown — falling back to the model number would write PJA65P03's
        numbers onto PJA3401's product and report it as an update."""
        _product(db, "J001A", XZ, package_code="PJA3401_R1_005A1",
                 external_code="JMT3401LJ", cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            external_code="JMT3401LJ",
            product_code_pjxz="PJA65P03_R1_005A1",   # not in the control standard
        )], domain=XZ)
        assert out[0]["status"] == "no_product_id"

    def test_the_model_number_still_works_before_any_mapping_exists(self, db):
        """The guard must not block a site that has never imported a control
        standard — there, the model number is all there is."""
        _product(db, "J001A", XZ, external_code="JMT3401LJ",
                 cp_params=["VTH1_-250uA&Bin6"])
        out = build_import_preview(db, [_row(
            external_code="JMT3401LJ", product_code_pjxz="PJA3401_R1_005A1",
        )], domain=XZ)
        assert out[0]["product_code"] == "J001A"
