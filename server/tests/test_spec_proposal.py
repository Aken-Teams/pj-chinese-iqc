# -*- coding: utf-8 -*-
"""PJ Type 測規 PDF -> a chip's review rules, checked against the rules 岡山's
engineer built by hand for the same chip (MMN7230, WAF003900) in its VBA."""
import dataclasses
import glob
import json
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.erp_bom import ErpBomItem
from app.models.pat import PjTypeSpec
from app.models.product import Product
from app.services import pdf_spec
from app.services.spec_proposal import cp_key, propose, spec_key

HERE = os.path.dirname(__file__)
PDFS = sorted(glob.glob(os.path.join(HERE, "..", "..", "data", "CP Data", "資料彙整",
                                     "2.審查規格範例", "PJ Type測規", "*.pdf")))
pytestmark = pytest.mark.skipif(len(PDFS) < 5, reason="samples missing")
SITE = "PANJIT"
# The CP tests MMN7230's VBA judges (its 電性項目).
CP = ["3 Igss_12", "4 Igss_-12", "8 Vth_250", "9 Idss_20", "13 Bvds0_250",
      "16 Rds_1.8", "17 Rds_2.5", "18 Rds_4.5", "19 Vdson"]


def test_pdf_rows():
    secs = {(s.doc_no, s.section): s for f in PDFS for s in pdf_spec.parse(f)}
    assert len(secs) == 6                                   # QI28 has N-MOS and P-MOS
    s = secs[("NF20TA-QI04", "")]
    assert (s.pj_type, s.package, s.revision) == ("PJC7406", "SOT-323", "00")
    rd = next(i for i in s.items if i.no == "T11")
    assert (rd.symbol, rd.limits["probing"], rd.limits["qc"], rd.unit) == ("RDON4", [57.0, 114.0], [59.0, 117.0], "mΩ")
    bv = next(i for i in s.items if i.symbol == "BVDSS1")
    assert bv.limits["probing"] == [21.0, None]             # MIN ticked: a lower limit
    ab = next(i for i in s.items if i.symbol == "ABSDEL")
    assert ab.limits["probing"] == [None, 1.0]              # MAX ticked: an upper limit
    n = secs[("NF20TL-QI28", "N-MOS")]
    t12 = next(i for i in n.items if i.no == "T12")
    assert (t12.symbol, t12.condition) == ("BVDSS1", "VGS=0V, ID=10mA")   # doubled letters undone
    p = secs[("NF20TL-QI28", "P-MOS")]
    assert next(i for i in p.items if i.symbol == "VTH").limits["probing"] == [-1.14, -0.42]


def test_keys():
    assert cp_key("4 Igss_-12") == ("IGSS", (-12.0, ""))
    assert cp_key("Igs_Inv20") == ("IGSS", (-20.0, ""))
    assert cp_key("Rds_4p5") == ("RDS", (4.5, ""))
    assert cp_key("12 Bvds1_10m") == ("BV", (10.0, "m"))
    assert cp_key("19 Vdson") == ("VF", None)
    assert spec_key({"symbol": "RDON4", "condition": "VGS=1.8V, ID=1.5A"}) == ("RDS", (1.8, ""))
    assert spec_key({"symbol": "Cont1(VFSD)", "condition": "IS=100uA"}) is None


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    for row in json.load(open(os.path.join(HERE, "data_erp_waf003900.json"), encoding="utf-8")):
        s.add(ErpBomItem(domain=SITE, wafer_part_no="WAF003900", **row))
    for f in PDFS:
        for sec in pdf_spec.parse(f):
            s.add(PjTypeSpec(domain=SITE, doc_no=sec.doc_no, revision=sec.revision, pj_type=sec.pj_type,
                             package=sec.package, section=sec.section,
                             items=json.dumps([dataclasses.asdict(i) for i in sec.items])))
    s.add(Product(id=1, product_code="MMN7230", domain=SITE, wafer_part_no="WAF003900"))
    s.commit()
    yield s
    s.close()


def _group_of(prop, pj):
    return next(g for g in prop.groups if pj in g["pjTypes"])


def _rules(g):
    return {r["param"]: (r["q2"], r["q3"]) for r in g["rules"]}


# MMN7230's VBA, group by group (BVDSS's upper 100 there is a placeholder).
VBA = {
    "PJA3412": {"16 Rds_1.8": ([35, 80], [35, 83]), "17 Rds_2.5": ([22, 55], [22, 56]),
                "18 Rds_4.5": ([17, 43], [17, 45]), "19 Vdson": ([0.3, 1.14], [0.3, 1.17])},
    "PJC7406": {"16 Rds_1.8": ([27, 84], [29, 87]), "17 Rds_2.5": ([13, 56], [14, 58]),
                "18 Rds_4.5": ([7, 43], [8, 45]), "19 Vdson": ([0.3, 1.14], [0.3, 1.17])},
    "PJS6812": {"16 Rds_1.8": ([47, 93], [47, 96]), "17 Rds_2.5": ([33, 66], [33, 67]),
                "18 Rds_4.5": ([27, 53], [27, 55]), "19 Vdson": ([0.5, 1.14], [0.5, 1.17])},
}
COMMON = {"3 Igss_12": ([-90, 90], [-95, 95]), "4 Igss_-12": ([-90, 90], [-95, 95]),
          "8 Vth_250": ([0.42, 1.14], [0.41, 1.17]), "9 Idss_20": ([-90, 90], [-95, 95])}


def test_matches_the_engineers_vba(db):
    product = db.get(Product, 1)
    prop = propose(db, product, impedance={"PJA3412": 10, "PJA3412-AU": 10, "PE-PJA3412-AU": 10,
                                           "PJS6601-AU": 10, "PJC7406": 30, "PJS6812": 0},
                   cp_names=CP)
    for pj, expect in VBA.items():
        got = _rules(_group_of(prop, pj))
        for param, lim in {**COMMON, **expect}.items():
            assert got[param] == (lim[0], lim[1]), (pj, param, got[param])
        bv = got["13 Bvds0_250"]
        assert (bv[0][0], bv[1][0]) == (21.0, 20.5)            # BVDSS2 ID=250uA, lower limits
    # Same 測規 content, one group: PJA3412 / PJA3412-AU / PE-PJA3412-AU / PJS6601-AU (N-MOS).
    g = _group_of(prop, "PJA3412")
    assert set(g["pjTypes"]) == {"PJA3412", "PJA3412-AU", "PE-PJA3412-AU", "PJS6601-AU"}
    assert "PJA3412_R1_00001" in g["name"]
    # Units: 測規 nA / mΩ against the file's A / Ω.
    sc = {r["param"]: r["scale"] for r in g["rules"]}
    assert (sc["3 Igss_12"], sc["16 Rds_1.8"], sc["8 Vth_250"]) == (1e9, 1e3, None)
    # PJ Types whose 測規 is not uploaded are listed, not guessed.
    assert {m["pjType"] for m in prop.missing} == {"PJS6601", "PJE8400", "ILPJS6601-AU"}


def test_impedance_defaults_to_zero_and_is_remembered(db):
    product = db.get(Product, 1)
    prop = propose(db, product, cp_names=CP)
    assert _rules(_group_of(prop, "PJA3412"))["16 Rds_1.8"] == ([45, 90], [45, 93])
    product.package_impedance = json.dumps({"PJA3412": 10})
    db.commit()
    prop = propose(db, product, cp_names=CP)
    assert _rules(_group_of(prop, "PJA3412"))["16 Rds_1.8"] == ([35, 80], [35, 83])


def test_apply_writes_groups_rules_and_impedance(db):
    from app.routers.pj_specs import ApplyRequest, apply, proposal

    class _U:
        id = 1
        name = "pj"
        role = "admin"
        domain = None
    product = db.get(Product, 1)
    # The proposal endpoint reads the chip's CP tests from its lots / rules:
    # none yet, so it finds nothing to map - the review screen shows that.
    assert proposal(1, "", db, _U())["groups"][0]["rules"] == []
    prop = propose(db, product, impedance={"PJA3412": 10, "PJC7406": 30}, cp_names=CP)
    req = ApplyRequest(impedance={"PJA3412": 10, "PJC7406": 30},
                       groups=[{"name": g["name"], "pjTypes": g["pjTypes"],
                                "rules": [{"param": r["param"], "q2": r["q2"], "q3": r["q3"],
                                           "scale": r["scale"]} for r in g["rules"]]}
                               for g in prop.groups])
    out = apply(1, req, db, _U())
    assert out["created"] == sum(len(g["rules"]) for g in prop.groups) and out["version"] >= 1
    from app.models.review import ReviewRule
    from app.models.product import ProductGroup
    assert db.query(ProductGroup).count() == len(prop.groups)
    r = (db.query(ReviewRule).join(ProductGroup, ProductGroup.id == ReviewRule.group_id)
         .filter(ProductGroup.name.like("%PJC7406%"), ReviewRule.param_name == "16 Rds_1.8").one())
    assert (r.q2_lower, r.q2_upper, r.scale) == (27, 84, 1000)
    assert json.loads(db.get(Product, 1).package_impedance) == {"PJA3412": 10, "PJC7406": 30}
    # Again: the same rules, updated in place, no duplicates.
    again = apply(1, req, db, _U())
    assert again["created"] == 0 and db.query(ProductGroup).count() == len(prop.groups)


def test_migration_038_twice():
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text
    path = os.path.join(HERE, "..", "alembic", "versions", "038_pj_type_specs.py")
    spec = importlib.util.spec_from_file_location("m038", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    e = create_engine("sqlite://")
    with e.begin() as c:
        c.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, product_code VARCHAR(50))"))
        c.execute(text("INSERT INTO products VALUES (1, 'MMN7230')"))
    for _ in range(2):
        with e.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()
    i = inspect(e)
    assert "pj_type_specs" in i.get_table_names()
    assert "package_impedance" in {c["name"] for c in i.get_columns("products")}
    with e.connect() as c:
        assert tuple(c.execute(text("SELECT product_code, package_impedance FROM products")).one()) == ("MMN7230", None)
