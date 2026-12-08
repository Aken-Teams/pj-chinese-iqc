"""PAT / SYL / SBL, as 強茂's VBA computes them (CP Data Analysis, 莫迅).

  PAT   per test: median ± pat_sigma × (Q3 − Q1) / 1.35   (robust mean / sigma)
        over the readings of every lot since the last calculation.
  per wafer: a die outside PAT on any test is a PAT failure; tests are grouped
        by category (IGSS, Vth, IDSS, BVDSS, RDSON, VFSD) and each category's
        failing dies counted.
        CP Yield_PAT = (total − PAT failures) / (total − edge dies)
  SYL   = mean − limit_sigma × stdev of the wafers' CP Yield_PAT
  SBL   per category = (mean + limit_sigma × stdev of its failing dies) / total
  A lot: a wafer fails PAT_SYL when (total − PAT failures) / total < SYL, and
        PAT_SBL when a category's failing share > its SBL. The lot passes when
        no wafer fails either.

"total" is the product's CP 總Die數 when set, else the dies the file holds.
Recalculated once the lots since the last version reach the site's minimum
(10 lots and 240 wafers by default); the first version is the base.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from statistics import mean, stdev
from typing import Optional

import numpy as np
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.models.lot import Lot
from app.models.pat import PatSetting, PatVersion
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.wafer import Wafer

CATEGORIES = ("IGSS", "Vth", "IDSS", "BVDSS", "RDSON", "VFSD")
_CATEGORY = [
    ("IGSS", re.compile(r"^igs")),
    ("Vth", re.compile(r"^(vth|vt\b|vt\(|vgs\(?th|vgsth)")),
    ("IDSS", re.compile(r"^ids")),
    ("BVDSS", re.compile(r"^bv")),
    ("RDSON", re.compile(r"^rds")),
    ("VFSD", re.compile(r"^(vf|vsd|vdson|vds_on)")),
]


def category(param: str) -> Optional[str]:
    """IGSS / Vth / ... for a test name, by family. "3 Igss_20" -> IGSS."""
    name = re.sub(r"^\d+\s+", "", (param or "").strip()).lower()
    for cat, pat in _CATEGORY:
        if pat.search(name):
            return cat
    return None


def settings_for(db: Session, domain: Optional[str]) -> Optional[PatSetting]:
    if not domain:
        return None
    return db.get(PatSetting, domain)


def enabled(db: Session, domain: Optional[str]) -> bool:
    s = settings_for(db, domain)
    return bool(s and s.enabled)


def _versions(db: Session, product_id: int) -> list[PatVersion]:
    return (db.query(PatVersion).filter(PatVersion.product_id == product_id)
            .order_by(PatVersion.version).all())


def latest(db: Session, product_id: int) -> Optional[PatVersion]:
    return (db.query(PatVersion).filter(PatVersion.product_id == product_id)
            .order_by(PatVersion.version.desc()).first())


def pending_lots(db: Session, product: Product) -> list[Lot]:
    """The 型號's lots no version has used yet, oldest first. A lot replaced
    by a newer upload of itself is left out."""
    used: set[int] = set()
    for v in _versions(db, product.id):
        used |= set(json.loads(v.lot_ids or "[]"))
    lots = (db.query(Lot)
            .filter(Lot.product_id == product.id, Lot.domain == product.domain,
                    Lot.replaced_by.is_(None))
            .all())
    lots = [l for l in lots if l.id not in used]
    lots.sort(key=lambda l: (l.test_date or l.upload_time or 0, l.id))
    return lots


def _wafer_count(db: Session, lot_ids: list[int]) -> int:
    if not lot_ids:
        return 0
    return db.query(Wafer).filter(Wafer.lot_id.in_(lot_ids)).count()


def _tests(db: Session, product: Product, measured: set[str]) -> list[str]:
    """Which tests PAT watches: those the 型號's rules cover (the VBA's
    electrical items), else every measured test of a known category."""
    from app.services.param_resolve import resolve as resolve_params
    from app.services.review_engine import _aliases
    rules = {r.param_name for r in db.query(ReviewRule.param_name)
             .filter(ReviewRule.product_id == product.id)}
    covered = set()
    if rules:
        covered = set(resolve_params(rules, measured))
        aliases = _aliases(db, product.id)
        covered |= {m for m in measured if aliases.get(m) in rules}
    picked = [m for m in measured if m in covered and category(m)]
    if not picked:
        picked = [m for m in measured if category(m)]
    return sorted(picked)


def _readings(db: Session, lot_ids: list[int]) -> tuple[dict, dict]:
    """({wafer_db_id: {die_id: {param: value}}}, {wafer_db_id: (bin by die)})."""
    rows = db.execute(text("""
        SELECT dd.wafer_id, dd.id, dd.bin, ev.param_name, ev.value
        FROM die_data dd
        JOIN wafers w ON dd.wafer_id = w.id
        LEFT JOIN electrical_values ev ON ev.die_id = dd.id
        WHERE w.lot_id IN :lots
    """).bindparams(bindparam("lots", expanding=True)),
        {"lots": lot_ids}).fetchall()
    dies: dict = defaultdict(lambda: defaultdict(dict))
    bins: dict = defaultdict(dict)
    for wid, did, b, pname, val in rows:
        bins[wid][did] = b
        if pname is not None and val is not None:
            dies[wid][did][pname] = float(val)
    return dies, bins


def pat_limits(values: list[float], k: float) -> tuple[float, float, str] | None:
    """(lower, upper, basis) = median ∓ k × IQR / 1.35 (quartiles as Excel's
    QUARTILE); None when the readings do not spread at all.

    A test read at coarse resolution can have no spread between its quartiles:
    茂矽's IDSS is 0.705 on 1238 of 1250 dies, so the IQR is 0 and the PAT
    "range" a single point - every 0.710 a PAT failure, one count of the
    tester's resolution. Then the sample standard deviation stands in for the
    robust sigma ("stdev"); with no spread at all the test is not watched.
    """
    arr = np.asarray(values, dtype=float)
    q1, q2, q3 = (float(x) for x in np.percentile(arr, [25, 50, 75]))
    # "No spread" allowing for float noise (0.705 summed 50 times is not exact).
    tiny = 1e-9 * max(abs(q2), 1e-30)
    sigma, basis = (q3 - q1) / 1.35, "iqr"
    if sigma <= tiny:
        sigma, basis = (float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0), "stdev"
    if sigma <= tiny:
        return None
    return q2 - k * sigma, q2 + k * sigma, basis


def wafer_pat(dies: dict, limits: dict[str, dict], total: int) -> tuple[int, dict]:
    """(dies failing PAT on any test, {category: dies failing a test in it})."""
    failing = set()
    by_cat: dict[str, set] = defaultdict(set)
    for did, vals in dies.items():
        for pname, lim in limits.items():
            v = vals.get(pname)
            if v is None:
                continue
            if v < lim["lower"] or v > lim["upper"]:
                failing.add(did)
                by_cat[lim["category"]].add(did)
    return len(failing), {c: len(s) for c, s in by_cat.items()}


def _total(product: Product, wafer: Wafer) -> int:
    return product.total_die if product.total_die else (wafer.gross_die or 0)


def calculate(db: Session, product: Product, lots: list[Lot], *, trigger: str = "auto",
              user_id: Optional[int] = None, settings: Optional[PatSetting] = None) -> PatVersion:
    """A new version from these lots."""
    s = settings or settings_for(db, product.domain) or PatSetting(
        pat_sigma=6, limit_sigma=4, min_lots=10, min_wafers=240)
    lot_ids = [l.id for l in lots]
    wafers = db.query(Wafer).filter(Wafer.lot_id.in_(lot_ids)).all()
    dies, _bins = _readings(db, lot_ids)
    measured = {p for w in dies.values() for d in w.values() for p in d}
    tests = _tests(db, product, measured)

    limits = {}
    for t in tests:
        vals = [d[t] for w in dies.values() for d in w.values() if t in d]
        if len(vals) < 4:
            continue
        got = pat_limits(vals, float(s.pat_sigma))
        if got is None:
            continue
        lo, hi, basis = got
        limits[t] = {"lower": lo, "upper": hi, "category": category(t), "n": len(vals),
                     "basis": basis}

    yields, cat_counts = [], defaultdict(list)
    for w in wafers:
        total = _total(product, w)
        if total <= 0:
            continue
        fail, by_cat = wafer_pat(dies.get(w.id, {}), limits, total)
        edge = w.edge_die or 0
        base = total - edge
        yields.append((total - fail) / base if base > 0 else 0.0)
        for c in {lim["category"] for lim in limits.values()}:
            cat_counts[c].append((by_cat.get(c, 0), total))
    k = float(s.limit_sigma)
    syl = (mean(yields) - k * (stdev(yields) if len(yields) > 1 else 0.0)) if yields else None
    sbl = {}
    for c, pairs in cat_counts.items():
        counts = [n for n, _t in pairs]
        dt = mean(t for _n, t in pairs)
        spread = stdev(counts) if len(counts) > 1 else 0.0
        sbl[c] = (mean(counts) + k * spread) / dt if dt else None

    version = (latest(db, product.id).version + 1) if latest(db, product.id) else 1
    row = PatVersion(product_id=product.id, version=version, trigger=trigger,
                     lot_ids=json.dumps(lot_ids), lots=len(lot_ids), wafers=len(wafers),
                     limits=json.dumps(limits), syl=syl, sbl=json.dumps(sbl),
                     settings=json.dumps({"pat_sigma": float(s.pat_sigma),
                                          "limit_sigma": float(s.limit_sigma),
                                          "min_lots": s.min_lots, "min_wafers": s.min_wafers}),
                     created_by=user_id)
    db.add(row)
    db.flush()
    return row


def maybe_recalculate(db: Session, product: Product, user_id: Optional[int] = None):
    """A new version when the lots since the last one reach the site's minimum."""
    s = settings_for(db, product.domain)
    if not (s and s.enabled):
        return None
    lots = pending_lots(db, product)
    if len(lots) < s.min_lots or _wafer_count(db, [l.id for l in lots]) < s.min_wafers:
        return None
    return calculate(db, product, lots, trigger="auto", user_id=user_id, settings=s)


def judge(db: Session, lot: Lot) -> dict:
    """PAT_SYL / PAT_SBL of a lot against the 型號's latest version, stored on
    the lot. Before the first version: how far the base still has to go."""
    product = lot.product
    v = latest(db, product.id) if product is not None else None
    if v is None:
        s = settings_for(db, lot.domain)
        lots = pending_lots(db, product) if product is not None else []
        out = {"status": "waiting", "lots": len(lots),
               "wafers": _wafer_count(db, [l.id for l in lots]),
               "needLots": s.min_lots if s else 10, "needWafers": s.min_wafers if s else 240}
        lot.pat_result = json.dumps(out)
        return out
    limits = json.loads(v.limits or "{}")
    sbl = json.loads(v.sbl or "{}")
    wafers = db.query(Wafer).filter(Wafer.lot_id == lot.id).order_by(Wafer.wafer_id).all()
    dies, _bins = _readings(db, [lot.id])
    rows, syl_ok, sbl_ok = [], True, True
    for w in wafers:
        total = _total(product, w)
        fail, by_cat = wafer_pat(dies.get(w.id, {}), limits, total)
        y = (total - fail) / total if total else 0.0
        shares = {c: (by_cat.get(c, 0) / total if total else 0.0)
                  for c in {lim["category"] for lim in limits.values()}}
        w_syl = v.syl is None or y >= v.syl
        w_sbl = all(sbl.get(c) is None or shares[c] <= sbl[c] for c in shares)
        syl_ok &= w_syl
        sbl_ok &= w_sbl
        rows.append({"waferId": w.wafer_id, "goodDie": total - fail, "patFail": fail,
                     "yield": y, "syl": "PASS" if w_syl else "FAIL",
                     "sbl": "PASS" if w_sbl else "FAIL", "categories": shares})
    out = {"status": "judged", "version": v.version, "syl": "PASS" if syl_ok else "FAIL",
           "sbl": "PASS" if sbl_ok else "FAIL",
           "verdict": "PASS" if (syl_ok and sbl_ok) else "FAIL",
           "sylLimit": v.syl, "sblLimit": sbl, "wafers": rows}
    lot.pat_result = json.dumps(out)
    return out


def run_for_lot(db: Session, lot: Lot, user_id: Optional[int] = None) -> Optional[dict]:
    """After a review: recalculate when due, then judge this lot. Nothing
    happens on a site with PAT off."""
    if lot.product is None or not enabled(db, lot.domain):
        return None
    maybe_recalculate(db, lot.product, user_id)
    return judge(db, lot)
