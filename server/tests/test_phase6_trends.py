# -*- coding: utf-8 -*-
"""三廠整合 phase 6: CP / 內規 / QC / PAT yields per lot and per wafer, box
plots per wafer with the PAT / 內規 / QC lines, raw data export, spec lookup."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.die_data import DieData, ElectricalValue
from app.models.erp_bom import ErpBomItem
from app.models.lot import Lot
from app.models.pat import PatVersion
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.vendor import Vendor
from app.models.wafer import Wafer

SITE = "PANJIT"


class _Admin:
    id = 1
    name = "admin"
    role = "admin"
    domain = None


@pytest.fixture
def db():
    from sqlalchemy.pool import StaticPool
    # The raw export streams from a worker thread: one shared connection.
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Vendor(id=1, code="MX", name="莫迅"))
    p = Product(id=1, product_code="MMN4569M", domain=SITE, vendor_id=1, wafer_part_no="WAF004698")
    s.add(p)
    s.flush()
    die = 0
    for li, code in enumerate(("L1", "L2"), start=1):
        lot = Lot(id=li, lot_id=code, product_id=1, domain=SITE, status="reviewed",
                  pat_result=json.dumps({"status": "judged", "wafers": [
                      {"waferId": "01", "yield": 0.98, "syl": "PASS", "sbl": "PASS"},
                      {"waferId": "02", "yield": 0.90, "syl": "FAIL", "sbl": "PASS"}]}))
        s.add(lot)
        s.flush()
        for wi, wid in enumerate(("01", "02")):
            w = Wafer(lot_id=lot.id, wafer_id=wid, gross_die=4, bin1_count=4, bin1_yield=1,
                      q1_combined=1, q2_combined=0.75, q3_combined=0.5)
            s.add(w)
            s.flush()
            for k in range(4):
                die += 1
                s.add(DieData(id=die, wafer_id=w.id, bin=1, x_coord=k, y_coord=wi))
                s.flush()
                s.add(ElectricalValue(id=die, die_id=die, param_name="8 Vth_250", value=1.0 + 0.1 * k))
    s.add(ReviewRule(product_id=1, param_name="8 Vth_250", q2_lower=0.9, q2_upper=1.4,
                     q3_lower=0.8, q3_upper=1.5))
    s.add(PatVersion(product_id=1, version=1, limits=json.dumps(
        {"8 Vth_250": {"lower": 0.95, "upper": 1.35, "category": "Vth", "n": 8}}), sbl="{}"))
    s.add(ErpBomItem(domain=SITE, wafer_part_no="WAF004698", wafer_type="MMN4569M-K",
                     product_part_no="PJA3440_R1_00001", pj_type="PJA3440"))
    s.commit()
    yield s
    s.close()


def test_trend_carries_inner_qc_and_pat(db):
    from app.routers.analytics import cross_lot_analysis
    out = cross_lot_analysis(lot_ids="1,2", param_name="8 Vth_250", box_by="lot", db=db, user=_Admin())
    t = out["trend"][0]
    assert (t["q1Yield"], t["q2Yield"], t["q3Yield"], t["patYield"]) == (100.0, 75.0, 50.0, 94.0)
    w = out["waferTrend"]
    assert len(w) == 4 and w[1]["wafer"] == "02" and w[1]["patYield"] == 90.0 and w[1]["patSyl"] == "FAIL"


def test_boxes_per_wafer_with_control_lines(db):
    from app.routers.analytics import cross_lot_analysis
    out = cross_lot_analysis(lot_ids="1,2", param_name="8 Vth_250", box_by="wafer", db=db, user=_Admin())
    assert [b["lot"] for b in out["boxes"]] == ["L1#01", "L1#02", "L2#01", "L2#02"]
    b = out["boxes"][0]
    assert (b["patLower"], b["patUpper"]) == (0.95, 1.35)
    assert (b["inLower"], b["inUpper"], b["qcLower"], b["qcUpper"]) == (0.9, 1.4, 0.8, 1.5)
    per_lot = cross_lot_analysis(lot_ids="1,2", param_name="8 Vth_250", box_by="lot", db=db, user=_Admin())
    assert [b["lot"] for b in per_lot["boxes"]] == ["L1", "L2"]


def test_control_lines_are_scaled_to_the_file(db):
    from app.services.spec_limits import control_limits
    r = db.query(ReviewRule).one()
    r.scale = -1          # P-channel: the 測規 says 0.9~1.4, the file reads negative
    db.commit()
    lines = control_limits(db, 1, "8 Vth_250")
    assert (lines["inLower"], lines["inUpper"]) == (-1.4, -0.9)


def test_raw_export_has_every_die(db):
    from app.routers.analytics import cross_lot_raw

    async def body(resp):
        return "".join([c async for c in resp.body_iterator])

    import asyncio
    import app.routers.analytics as an
    an._TEST_SESSION[:] = [db]          # the stream's own session, in tests
    try:
        resp = cross_lot_raw(lot_ids="1,2", db=db, user=_Admin())
        db.expunge_all()                 # as the closed request session leaves it
        text = asyncio.run(body(resp))
    finally:
        an._TEST_SESSION.clear()
    lines = text.lstrip("﻿").strip().splitlines()
    assert lines[0] == "Lot,Product,Wafer,Die,X,Y,Bin,8 Vth_250"
    assert len(lines) == 1 + 16
    assert lines[1].startswith("L1,MMN4569M,01,1,0,0,1,1.0")


def test_spec_lookup_by_waf_and_model(db):
    from app.routers.spec_lookup import lookup
    for q in ("WAF904698", "MMN4569M", "4569"):          # k number folds to pcs
        res = lookup(q=q, site="", db=db, user=_Admin())["results"]
        assert len(res) == 1 and res[0]["productCode"] == "MMN4569M", q
    r = lookup(q="WAF004698", site="", db=db, user=_Admin())["results"][0]
    assert r["rules"][0]["inner"] == [0.9, 1.4] and r["pat"][0]["version"] == 1
    assert r["erp"][0]["pjType"] == "PJA3440" and r["lots"] == 2
    assert lookup(q="NOPE99", site="", db=db, user=_Admin())["results"] == []
