# -*- coding: utf-8 -*-
"""三廠整合 phase 4 (PAT / SYL / SBL) and phase 5 (the yield report).

Method from 強茂's VBA (CP Data Analysis _莫迅_MMP3136E.xlsm) and the PPT:
PAT = median ± 6 × IQR / 1.35; SYL = mean − 4σ of the wafers' PAT yield;
SBL = (mean + 4σ of a category's PAT-failing dies) / total dies.
"""
import io
import json

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.die_data import DieData, ElectricalValue
from app.models.lot import Lot
from app.models.pat import PatSetting, PatVersion
from app.models.product import Product
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.services import pat

SITE = "PANJIT"


def test_category_by_family():
    assert pat.category("3 Igss_20") == "IGSS"
    assert pat.category("8 Vth_250") == "Vth"
    assert pat.category("VT(250uA)") == "Vth"
    assert pat.category("9 Idss_40") == "IDSS"
    assert pat.category("11 Bvds0_250") == "BVDSS"
    assert pat.category("16 Rds_4.5") == "RDSON"
    assert pat.category("18 Vdson") == "VFSD"
    assert pat.category("14 ABSDEL") is None


def test_pat_limits_are_median_and_iqr():
    vals = list(range(1, 101))
    lo, hi, basis = pat.pat_limits(vals, 6)
    assert basis == "iqr"
    q1, q2, q3 = np.percentile(vals, [25, 50, 75])
    assert lo == pytest.approx(q2 - 6 * (q3 - q1) / 1.35)
    assert hi == pytest.approx(q2 + 6 * (q3 - q1) / 1.35)


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Vendor(id=1, code="MX", name="莫迅"))
    s.add(PatSetting(domain=SITE, enabled=True, min_lots=3, min_wafers=6,
                     pat_sigma=6, limit_sigma=4))
    s.commit()
    yield s
    s.close()


_ids = {"die": 0}


def _lot(db, product, code, wafers):
    """wafers: {wafer_id: [(bin, vth, igss), ...]}"""
    lot = Lot(lot_id=code, product_id=product.id, domain=SITE, status="reviewed")
    db.add(lot)
    db.flush()
    for wid, dies in wafers.items():
        w = Wafer(lot_id=lot.id, wafer_id=wid, gross_die=len(dies),
                  bin1_count=sum(1 for b, *_ in dies if b == 1))
        db.add(w)
        db.flush()
        for b, vth, igss in dies:
            _ids["die"] += 1
            i = _ids["die"]
            db.add(DieData(id=i, wafer_id=w.id, bin=b))
            db.flush()
            db.add(ElectricalValue(id=2 * i, die_id=i, param_name="8 Vth_250", value=vth))
            db.add(ElectricalValue(id=2 * i + 1, die_id=i, param_name="3 Igss_20", value=igss))
    db.commit()
    return lot


def _normal_wafer(seed):
    rng = np.random.default_rng(seed)
    return [(1, float(v), float(g)) for v, g in zip(rng.normal(1.5, 0.01, 50), rng.normal(5e-9, 1e-10, 50))]


def _product(db):
    p = Product(product_code="MMN4569M", domain=SITE, vendor_id=1)
    db.add(p)
    db.commit()
    return p


def test_waits_for_the_base_then_calculates(db):
    p = _product(db)
    a = _lot(db, p, "L1", {"01": _normal_wafer(1), "02": _normal_wafer(2)})
    out = pat.run_for_lot(db, a)
    assert out["status"] == "waiting" and out["lots"] == 1 and out["needLots"] == 3
    _lot(db, p, "L2", {"01": _normal_wafer(3), "02": _normal_wafer(4)})
    c = _lot(db, p, "L3", {"01": _normal_wafer(5), "02": _normal_wafer(6)})
    out = pat.run_for_lot(db, c)                       # 3 lots, 6 wafers: the base
    assert out["status"] == "judged" and out["version"] == 1 and out["verdict"] == "PASS"
    v = db.query(PatVersion).one()
    assert (v.lots, v.wafers) == (3, 6)
    lim = json.loads(v.limits)
    assert set(lim) == {"8 Vth_250", "3 Igss_20"}
    assert lim["8 Vth_250"]["lower"] < 1.5 < lim["8 Vth_250"]["upper"]
    assert 0 < v.syl <= 1
    assert set(json.loads(v.sbl)) == {"Vth", "IGSS"}
    # The next lot does not recalculate (1 pending lot) but is judged on V1.
    d = _lot(db, p, "L4", {"01": _normal_wafer(7)})
    assert pat.run_for_lot(db, d)["version"] == 1
    assert db.query(PatVersion).count() == 1


def test_an_outlier_wafer_fails(db):
    p = _product(db)
    for i, code in enumerate(("L1", "L2", "L3")):
        _lot(db, p, code, {"01": _normal_wafer(10 + i), "02": _normal_wafer(20 + i)})
    pat.maybe_recalculate(db, p)
    bad = _normal_wafer(99)
    bad = [(1, 2.5, g) if k < 10 else (b, v, g) for k, (b, v, g) in enumerate(bad)]   # 10 Vth outliers
    lot = _lot(db, p, "L9", {"01": bad})
    out = pat.judge(db, lot)
    w = out["wafers"][0]
    assert w["patFail"] == 10 and w["categories"]["Vth"] == pytest.approx(0.2)
    assert out["sbl"] == "FAIL" and out["verdict"] == "FAIL"
    assert json.loads(lot.pat_result)["verdict"] == "FAIL"


def test_site_with_pat_off_is_untouched(db):
    p = Product(product_code="X", domain="PJXZ", vendor_id=1)
    db.add(p)
    db.commit()
    lot = _lot(db, p, "XZ1", {"01": _normal_wafer(1)})
    lot.domain = "PJXZ"
    db.commit()
    assert pat.run_for_lot(db, lot) is None and lot.pat_result is None


def test_manual_recalculate_uses_only_new_lots(db):
    p = _product(db)
    for i, code in enumerate(("L1", "L2", "L3")):
        _lot(db, p, code, {"01": _normal_wafer(30 + i), "02": _normal_wafer(40 + i)})
    pat.maybe_recalculate(db, p)
    assert pat.pending_lots(db, p) == []
    _lot(db, p, "L4", {"01": _normal_wafer(50)})
    v2 = pat.calculate(db, p, pat.pending_lots(db, p), trigger="manual")
    assert v2.version == 2 and v2.lots == 1


def test_yield_report_has_the_three_sheets(db):
    import openpyxl
    from app.services import report_excel
    p = _product(db)
    for i, code in enumerate(("L1", "L2", "L3")):
        last = _lot(db, p, code, {"01": _normal_wafer(60 + i), "02": _normal_wafer(70 + i)})
    pat.run_for_lot(db, last)
    db.commit()
    wb = openpyxl.load_workbook(io.BytesIO(report_excel.build(db, last)))
    assert wb.sheetnames == ["CP Yield", "CP ELEC Summary", "Yield Result"]
    cy = wb["CP Yield"]
    assert [cy.cell(2, c).value for c in range(3, 10)] == [
        "CP Yield", "Good Die", "Edge Die", "L3", "PAT_SYL", "PAT_SBL", "Yield"]
    assert cy.cell(3, 2).value == "L3-01" and cy.cell(3, 7).value == "PASS"
    es = wb["CP ELEC Summary"]
    assert [es.cell(2, c).value for c in range(2, 9)] == [
        "Average", "STDEV", "5%_Tile", "Q1_Tile", "Q2_Tile", "Q3_Tile", "95%_Tile"]
    assert es.cell(3, 1).value == "L3-01" and es.cell(3, 2).value is not None
    yr = wb["Yield Result"]
    assert (yr.cell(9, 1).value, yr.cell(9, 2).value) == ("Lot & file Name: ", "L3")
    assert report_excel.file_name(last) == "L3批良率結果.xlsx"


def test_migration_037_twice():
    import importlib.util
    import os
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text
    path = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions", "037_pat_syl_sbl.py")
    spec = importlib.util.spec_from_file_location("m037", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    e = create_engine("sqlite://")
    with e.begin() as c:
        c.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE lots (id INTEGER PRIMARY KEY, lot_id VARCHAR(50))"))
    for _ in range(2):
        with e.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()
    i = inspect(e)
    assert {"pat_settings", "pat_versions"} <= set(i.get_table_names())
    assert "pat_result" in {c["name"] for c in i.get_columns("lots")}
    with e.connect() as c:
        assert c.execute(text("SELECT domain, enabled FROM pat_settings")).fetchall() == [("PANJIT", 1)]


def test_no_spread_between_quartiles_uses_the_stdev():
    # 茂矽 IDSS: 0.705 on almost every die, one count of resolution above.
    vals = [0.705] * 1238 + [0.71] * 5 + [0.745] * 2 + [0.715, 0.725]
    lo, hi, basis = pat.pat_limits(vals, 6)
    assert basis == "stdev" and lo < 0.705 < 0.71 < hi
    assert pat.pat_limits([0.705] * 50, 6) is None          # no spread at all: not watched
