# -*- coding: utf-8 -*-
"""Who changed this, and what was it judged against.

Two gaps, one cause: writes left no trace. A lot's verdict could be recomputed
any number of times and only the newest survived, so widening a limit and
re-judging looked, afterwards, exactly like a lot that had always passed. And
the rule-editing endpoints took no user at all — no login, no site check, no
record — so there was nothing to read even if someone thought to look.

These cover the parts that decide whether a trail is worth having: that a
re-judge adds rather than replaces, that it names the ruleset version behind
each verdict, that a confirmed lot cannot be quietly re-judged, and that a site
cannot reach another site's limits.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.audit import AuditLog, LotJudgement
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule, ReviewThreshold, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.routers import rules as rules_router
from app.routers import review as review_router
from app.schemas.review import ConfirmJudgementRequest, ReviewExecuteRequest
from app.schemas.rules import ReviewRuleUpdate
from app.services import audit
from app.services.judgement import judge_lot

XZ, WX = "PJXZ", "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="DBH", name="東部高科"))
    session.add_all([
        User(id=1, employee_id="wx01", name="無錫工程師",
             password_hash="x", role="user", domain=WX),
        User(id=2, employee_id="xz01", name="徐州工程師",
             password_hash="x", role="user", domain=XZ),
        User(id=9, employee_id="admin", name="系統管理者",
             password_hash="x", role="admin", domain=None),
    ])
    # 90 / 80 on bin1, the pair both plants actually judge on.
    session.add(ReviewThreshold(domain=WX, pass_min=0.90, warn_min=0.80, basis="bin1"))
    session.flush()
    yield session
    session.close()


def _user(db, uid):
    return db.query(User).filter(User.id == uid).first()


def _lot(db, domain=WX, bin1=0.83):
    product = Product(vendor_id=1, product_code="PJ0120N600G1", domain=domain)
    db.add(product)
    db.flush()
    lot = Lot(lot_id="1B4G01", product_id=product.id, domain=domain)
    db.add(lot)
    db.flush()
    db.add(Wafer(lot_id=lot.id, wafer_id="1B4G01-01", gross_die=2559,
                 bin1_count=int(2559 * bin1), bin1_yield=bin1))
    db.flush()
    return product, lot


class TestJudgementHistoryAccumulates:
    """A re-judge must add to the record, not overwrite it."""

    def test_two_runs_leave_two_rows(self, db):
        _, lot = _lot(db)
        judge_lot(db, lot, user=_user(db, 1))
        judge_lot(db, lot, user=_user(db, 1), note="重新審核")
        db.flush()

        rows = db.query(LotJudgement).filter(LotJudgement.lot_id == lot.id).all()
        assert len(rows) == 2
        assert rows[1].note == "重新審核"

    def test_each_row_names_the_ruleset_it_used(self, db):
        """The whole point: 'V1 judged HOLD, V2 judges PASS' has to be sayable.

        Without the version stamp the two rows say only that someone re-ran the
        review, which is the uninteresting half of what happened.
        """
        _, lot = _lot(db)
        db.add(RuleRevision(domain=WX, version=1, action="import", rules_before=0,
                            rules_after=5))
        db.flush()
        judge_lot(db, lot, user=_user(db, 1))

        db.add(RuleRevision(domain=WX, version=2, action="edit", rules_before=5,
                            rules_after=5))
        db.flush()
        judge_lot(db, lot, user=_user(db, 1))
        db.flush()

        versions = [r.rule_version for r in
                    db.query(LotJudgement).order_by(LotJudgement.id).all()]
        assert versions == [1, 2]

    def test_the_bands_are_recorded_not_just_the_verdict(self, db):
        """A threshold can move too. A verdict with no bands beside it cannot be
        checked later against the numbers that produced it."""
        _, lot = _lot(db)
        judge_lot(db, lot, user=_user(db, 1))
        db.flush()

        row = db.query(LotJudgement).first()
        # DOUBLE comes back as Decimal — the endpoint casts before serialising.
        assert (float(row.pass_min), float(row.warn_min), row.basis) == (0.90, 0.80, "bin1")
        assert row.judged_by_name == "無錫工程師"


class TestConfirmedLotCannotBeRejudgedQuietly:
    """Policy B: re-judging is allowed, doing it invisibly is not."""

    def test_refused_without_force(self, db):
        _, lot = _lot(db)
        lot.confirmed_judgement = "PASS"
        lot.confirmed_by = 1
        db.flush()

        with pytest.raises(HTTPException) as e:
            review_router.run_review(
                ReviewExecuteRequest(lot_id=lot.id), db=db, user=_user(db, 1))
        assert e.value.status_code == 409
        assert e.value.detail["code"] == "confirmed_lot_rejudge"
        # The body has to carry what would be undone, or the dialog cannot say it.
        assert e.value.detail["confirmedJudgement"] == "PASS"

    def test_force_withdraws_the_confirmation_and_says_so(self, db):
        _, lot = _lot(db)
        lot.confirmed_judgement = "PASS"
        lot.confirmed_by = 1
        db.flush()

        res = review_router.run_review(
            ReviewExecuteRequest(lot_id=lot.id, force=True,
                                 reason="IDSS_Post_H 上限原本讀錯"),
            db=db, user=_user(db, 1))

        assert res["withdrewConfirmation"] == "PASS"
        # Left standing, the signature would sit on top of a recomputed verdict
        # and the list would keep showing the old one indefinitely.
        assert lot.confirmed_judgement is None
        assert lot.confirmed_by is None

        latest = db.query(LotJudgement).order_by(LotJudgement.id.desc()).first()
        assert "撤銷" in latest.note
        assert "IDSS_Post_H" in latest.note

    def test_an_unconfirmed_lot_rejudges_freely(self, db):
        """Correcting a limit and re-running is ordinary work; it must not need
        a dialog."""
        _, lot = _lot(db)
        res = review_router.run_review(
            ReviewExecuteRequest(lot_id=lot.id), db=db, user=_user(db, 1))
        assert res["success"] is True
        assert res["withdrewConfirmation"] is None


class TestRuleEditingIsScopedAndRecorded:
    """The endpoints that took no user at all."""

    def test_another_site_cannot_touch_these_limits(self, db):
        product, _ = _lot(db, domain=WX)
        rule = ReviewRule(product_id=product.id, param_name="IDSS_Post_H", q1_upper=1.0)
        db.add(rule)
        db.flush()

        with pytest.raises(HTTPException) as e:
            rules_router.update_rule(rule.id, ReviewRuleUpdate(q1_upper=99.0),
                                     db=db, user=_user(db, 2))
        # 404, not 403: 徐州 has no business learning this rule exists.
        assert e.value.status_code == 404
        assert rule.q1_upper == 1.0

    def test_an_edit_records_the_old_value_and_the_new(self, db):
        product, _ = _lot(db, domain=WX)
        rule = ReviewRule(product_id=product.id, param_name="IDSS_Post_H", q1_upper=1.0)
        db.add(rule)
        db.flush()

        rules_router.update_rule(rule.id, ReviewRuleUpdate(q1_upper=99.0),
                                 db=db, user=_user(db, 1))

        log = db.query(AuditLog).filter(AuditLog.action == "update_rule").one()
        assert log.user_name == "無錫工程師"
        assert log.domain == WX
        # "12 rules changed" is not an answer to "why did this lot start passing".
        assert log.detail["changes"]["q1_upper"] == [1.0, 99.0]

    def test_an_edit_bumps_the_ruleset_version(self, db):
        """Otherwise two lots judged either side of a hand edit both claim the
        same V, and the history column stops meaning anything."""
        product, _ = _lot(db, domain=WX)
        rule = ReviewRule(product_id=product.id, param_name="IDSS_Post_H", q1_upper=1.0)
        db.add(rule)
        db.add(RuleRevision(domain=WX, version=1, action="import",
                            rules_before=0, rules_after=1))
        db.flush()

        rules_router.update_rule(rule.id, ReviewRuleUpdate(q1_upper=99.0),
                                 db=db, user=_user(db, 1))

        latest = (db.query(RuleRevision).filter(RuleRevision.domain == WX)
                  .order_by(RuleRevision.version.desc()).first())
        assert latest.version == 2
        assert latest.action == "edit"
        assert latest.changed_by == 1

    def test_a_no_op_edit_records_nothing(self, db):
        """Opening a form and saving it unchanged is not an event. Logging it
        pads the trail with rows that mean nothing happened."""
        product, _ = _lot(db, domain=WX)
        rule = ReviewRule(product_id=product.id, param_name="IDSS_Post_H", q1_upper=1.0)
        db.add(rule)
        db.flush()

        rules_router.update_rule(rule.id, ReviewRuleUpdate(q1_upper=1.0),
                                 db=db, user=_user(db, 1))

        assert db.query(AuditLog).count() == 0
        assert db.query(RuleRevision).count() == 0


class TestConfirmationIsRecorded:
    def test_disagreeing_with_the_system_is_stated(self, db):
        """An override is the row most worth finding later, so the summary says
        it rather than burying it in the detail blob."""
        _, lot = _lot(db)
        lot.judgement = "HOLD"
        db.flush()

        review_router.confirm_judgement(
            ConfirmJudgementRequest(lot_id=lot.id, judgement="PASS", note="重測後正常"),
            db=db, user=_user(db, 1))

        log = db.query(AuditLog).filter(AuditLog.action == "confirm_judgement").one()
        assert "不同" in log.summary
        assert log.detail["systemJudgement"] == "HOLD"


class TestAuditHelpers:
    def test_diff_keeps_only_what_moved(self, db):
        changed = audit.diff({"a": 1, "b": 2}, {"a": 1, "b": 3}, ["a", "b"])
        assert changed == {"b": [2, 3]}

    def test_describe_reads_as_a_sentence(self, db):
        assert audit.describe({"q1_upper": [1.0, 99.0]}) == "q1_upper 1 → 99"
        assert audit.describe({"q1_lower": [None, 0.5]}) == "q1_lower — → 0.5"


class TestDetailSurvivesTheJsonColumn:
    """The audit row must not be able to take the operation down with it.

    Values read back from the database are not plain Python — a DOUBLE comes
    back as Decimal — and `json.dumps` refuses them. Deleting a rule recorded
    its limits, so the first such delete failed at commit with "Object of type
    Decimal is not JSON serializable" and the rule stayed.
    """

    def test_a_rule_carrying_decimal_limits_can_be_deleted(self, db):
        product, _ = _lot(db, domain=WX)
        rule = ReviewRule(product_id=product.id, param_name="BVDSS @250uA",
                          q1_lower=30.0, q1_upper=None)
        db.add(rule)
        db.commit()
        # Re-read so the limits come back as the database's own type.
        rule = db.query(ReviewRule).filter(ReviewRule.id == rule.id).one()

        rules_router.delete_rule(rule.id, db=db, user=_user(db, 1))

        assert db.query(ReviewRule).filter(ReviewRule.id == rule.id).first() is None
        log = db.query(AuditLog).filter(AuditLog.action == "delete_rule").one()
        import json
        json.dumps(log.detail)          # the column's own serialiser would too
        assert log.detail["limits"]["q1_lower"] == 30.0

    def test_every_awkward_type_is_coerced(self, db):
        import datetime
        import decimal
        import json
        from app.services.audit import jsonable as _jsonable
        out = _jsonable({"d": decimal.Decimal("1.25"),
                         "t": datetime.datetime(2026, 10, 7, 14, 58),
                         "nested": [{"x": decimal.Decimal("2")}]})
        assert json.loads(json.dumps(out)) == {
            "d": 1.25, "t": "2026-10-07T14:58:00", "nested": [{"x": 2.0}]}
