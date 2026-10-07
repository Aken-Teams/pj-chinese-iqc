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


def _attach_cp(db, product, names):
    """Give a product CP data after the fact, as a first delivery would."""
    lot = Lot(lot_id=product.product_code + "-L", product_id=product.id,
              domain=product.domain)
    db.add(lot)
    db.flush()
    w = Wafer(lot_id=lot.id, wafer_id=product.product_code + "-L-1")
    db.add(w)
    db.flush()
    d = DieData(id=w.id * 1000, wafer_id=w.id, x_coord=1, y_coord=1, bin=1)
    db.add(d)
    db.flush()
    for i, name in enumerate(names):
        db.add(ElectricalValue(id=d.id + i, die_id=d.id, param_name=name, value=1.0))
    db.flush()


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
            product_code_pjxz="PJA3415A_R1_005A1", param_name_excel="VTH2_1mA&Bin6",
        )], domain=XZ)
        assert out[0]["status"] == "new_param"

    def test_a_heading_with_no_cp_data_is_imported_but_flagged(self, db):
        """Two different futures that looked identical. A proper test name with
        no data yet starts working the day the data arrives; a datasheet heading
        never does, and 徐州 took 32 of those in one import under a label that
        read as "fine, just early"."""
        p = _product(db, "J003A", XZ, package_code="PJA3415A_R1_005A1")
        db.add(ReviewRule(product_id=p.id, param_name="VTH1_250uA&Bin6"))
        db.flush()
        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3415A_R1_005A1", param_name_excel="RDSON  @4.5V",
        )], domain=XZ)
        # Still imported — losing the limits would be worse than storing them
        # under a name that needs correcting.
        assert out[0]["status"] == "new_param_heading"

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


class TestRememberedParameterAnswers:
    """無錫 head columns by bias; their tester reports VTH1 / VTH2 / VTH3."""

    def test_an_ambiguous_heading_is_not_guessed(self, db):
        """"IDSS" is contained in IDSS1, IDSS_OS, IDSS_Pre_H and IDSS_Post_H
        alike. Taking the first was how a limit landed on the wrong test and
        looked exactly like a correct one."""
        _product(db, "RDWF0DAS5", WX, vendor_id=2, cp_params=[
            "IDSS1", "IDSS_OS", "IDSS_Pre_H", "IDSS_Post_H"])
        out = build_import_preview(db, [_row(
            vendor_code="DBH", external_code="RDWF0DAS5",
            param_name_excel="IDSS")], domain=WX)
        assert out[0]["param_name_matched"] is None

    def test_a_recorded_answer_is_used_and_outranks_everything(self, db):
        from app.models.param_alias import ParamAlias
        p = _product(db, "PJ0120N600G1", WX, vendor_id=2,
                     cp_params=["VTH1", "VTH2", "VTH3"])
        db.add(ParamAlias(product_id=p.id, sheet_name="VTH  @250uA",
                          param_name="VTH2"))
        db.flush()
        out = build_import_preview(db, [_row(
            vendor_code="DBH", external_code="PJ0120N600G1",
            param_name_excel="VTH  @250uA")], domain=WX)
        assert out[0]["param_name_matched"] == "VTH2"
        assert out[0]["match_confidence"] == 1.0

    def test_without_an_answer_the_same_heading_is_refused(self, db):
        _product(db, "PJ0120N600G1", WX, vendor_id=2,
                 cp_params=["VTH1", "VTH2", "VTH3"])
        out = build_import_preview(db, [_row(
            vendor_code="DBH", external_code="PJ0120N600G1",
            param_name_excel="VTH  @250uA")], domain=WX)
        assert out[0]["status"] == "no_cp_param"


class TestStaleRuleIsRenamedNotDuplicated:
    """A spec sheet usually arrives before the first delivery.

    That first import has no CP parameter names to correct itself against, so
    the rule is created under whatever the sheet called it. When the data
    finally arrives under the real name, nothing used to go back — the next
    import found the right name, saw no rule under it, and created a second one
    beside the first. 徐州 ended up holding VTH1_250uA&Bin6 and
    VTH1_-250uA&Bin6 on one product: the same test, one of them never measured.
    """

    def test_the_stale_rule_is_reused(self, db):
        p = _product(db, "J006A", XZ, package_code="PJA3401A_R1_005A1",
                     cp_params=["VTH1_-250uA&Bin6"])
        # Created before the CP data, from a control standard that omits the
        # P-channel minus.
        db.add(ReviewRule(product_id=p.id, param_name="VTH1_250uA&Bin6",
                          q1_lower=-1.2, q1_upper=-0.75))
        db.flush()

        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3401A_R1_005A1",
            param_name_excel="VTH  @250uA")], domain=XZ)

        assert out[0]["param_name_matched"] == "VTH1_-250uA&Bin6"
        assert out[0]["rename_from"] == "VTH1_250uA&Bin6"
        # Not "ready": nothing new is being created, an existing limit moves.
        assert out[0]["status"] == "update_existing"

    def test_a_rule_the_cp_files_do_report_is_left_alone(self, db):
        """Only a name no CP file reports is a candidate. A live rule under a
        different name is a different test, not a misspelling."""
        p = _product(db, "J006A", XZ, package_code="PJA3401A_R1_005A1",
                     cp_params=["VTH1_-250uA&Bin6", "VTH2_-1mA&Bin6"])
        db.add(ReviewRule(product_id=p.id, param_name="VTH2_-1mA&Bin6"))
        db.flush()

        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3401A_R1_005A1",
            param_name_excel="VTH  @250uA")], domain=XZ)
        assert out[0]["rename_from"] is None
        assert out[0]["status"] == "ready"

    def test_two_candidates_is_not_renamed(self, db):
        """Two stale rules that both look like this column is a question about
        which one, and renaming either would silently merge two limits."""
        p = _product(db, "J006A", XZ, package_code="PJA3401A_R1_005A1",
                     cp_params=["VTH1_-250uA&Bin6"])
        db.add(ReviewRule(product_id=p.id, param_name="VTH1_250uA&Bin6"))
        db.add(ReviewRule(product_id=p.id, param_name="VTH1_250uA&BIN6"))
        db.flush()

        out = build_import_preview(db, [_row(
            product_code_pjxz="PJA3401A_R1_005A1",
            param_name_excel="VTH  @250uA")], domain=XZ)
        assert out[0]["rename_from"] is None


class TestTheSpecIsNotRewrittenByAnUpload:
    """The customer's heading is correct in the customer's document.

    A spec sheet usually lands before the first delivery, so the import that
    reads it stores "BVDSS @250uA" — what their document says. The tester
    reports BVDS1_250uA&Bin5, and the engine's exact lookup matched neither to
    the other: a limit they had set went unchecked, and nothing said so.

    An earlier attempt fixed it by renaming the rule when the CP file arrived.
    That had a CP upload rewriting the specification it is judged against, which
    is backwards — the data must not edit the setting. So the matching happens
    at review time instead, and the stored rule keeps its name forever.
    """

    def test_a_heading_rule_is_applied_to_the_test_it_means(self, db):
        from app.services.review_engine import execute_review
        p = _product(db, "A033A", XZ, cp_params=["RDS1_10V&Bin7"])
        db.add(ReviewRule(product_id=p.id, param_name="RDSON  @10V",
                          q1_lower=0, q1_upper=25))
        db.flush()
        lot = db.query(Lot).filter(Lot.product_id == p.id).one()

        execute_review(db, lot.id)
        db.flush()

        from app.models.review import ReviewResult
        res = db.query(ReviewResult).filter(
            ReviewResult.param_name == "RDS1_10V&Bin7").one()
        # The limit was applied: a die at 1.0 is inside [0, 25], so the yield is
        # a real number rather than the null a missing rule produces.
        assert res.q1_yield is not None

    def test_the_rule_keeps_the_name_the_customer_wrote(self, db):
        from app.services.review_engine import execute_review
        p = _product(db, "A033A", XZ, cp_params=["RDS1_10V&Bin7"])
        db.add(ReviewRule(product_id=p.id, param_name="RDSON  @10V", q1_upper=25))
        db.flush()
        execute_review(db, db.query(Lot).filter(Lot.product_id == p.id).one().id)
        db.flush()
        assert db.query(ReviewRule).filter(
            ReviewRule.product_id == p.id).one().param_name == "RDSON  @10V"

    def test_two_rules_that_could_both_mean_it_are_not_guessed(self, db):
        """Two headings fitting one test is a question about which limit was
        meant, and answering it by picking the first is a coin toss."""
        from app.services.review_engine import execute_review
        from app.models.review import ReviewResult
        p = _product(db, "A033A", XZ, cp_params=["RDS1_4.5V&Bin7"])
        db.add(ReviewRule(product_id=p.id, param_name="RDSON  @4.5V", q1_upper=25))
        db.add(ReviewRule(product_id=p.id, param_name="RDSON @4.5V", q1_upper=40))
        db.flush()
        execute_review(db, db.query(Lot).filter(Lot.product_id == p.id).one().id)
        db.flush()
        res = db.query(ReviewResult).filter(
            ReviewResult.param_name == "RDS1_4.5V&Bin7").one()
        assert res.q1_yield is None


class TestAPackageWrittenTwoWays:
    """祥瑞微's handling note folds two packages into one cell.

    It writes 強茂型號 as "PJA/PJT138KA" for a row covering both, and without
    the revision suffix the system keeps — so it can never equal the
    PJA138KA_R1_005A2 on file. The row asked to be identified by hand on every
    import, against a product already carrying its 對外型號.

    The model number alone must not settle it: JMT3401LJ covers PJA3401 and
    PJA65P03, and taking the model number would write one package's limits onto
    the other. It settles only where the row's package is the one on file,
    written differently.
    """

    def test_a_folded_package_unfolds(self):
        from app.services.rules_import_parser import package_aliases
        assert package_aliases('PJA/PJT138KA') == ['PJA138KA', 'PJT138KA']
        assert package_aliases('PJA3401_R1_005A1') == ['PJA3401_R1_005A1']
        assert package_aliases('') == []

    def test_the_suffix_may_be_missing(self):
        from app.services.rules_import_parser import package_matches
        assert package_matches('PJA/PJT138KA', 'PJA138KA_R1_005A2')
        assert package_matches('PJA3401', 'PJA3401_R1_005A1')

    def test_a_longer_name_is_a_different_part(self):
        """PJA3401A is not PJA3401 with a suffix; it is another part."""
        from app.services.rules_import_parser import package_matches
        assert not package_matches('PJA3401', 'PJA3401A_R1_005A1')
        assert not package_matches('PJA65P03_R1_005A1', 'PJA3401_R1_005A1')

    def test_the_row_resolves_without_asking(self, db):
        _product(db, '4746', XZ, external_code='CRMTL136SKY',
                 package_code='PJA138KA_R1_005A2', cp_params=['VTH1_250uA&Bin6'])
        out = build_import_preview(db, [_row(
            external_code='CRMTL136SKY', product_code_pjxz='PJA/PJT138KA',
            param_name_excel='VTH  @250uA',
        )], domain=XZ)
        assert out[0]['product_code'] == '4746'
        assert out[0]['status'] != 'no_product_id'
