import numpy as np
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session
from app.models.wafer import Wafer
from app.models.die_data import DieData, ElectricalValue
from app.models.review import ReviewGroupResult, ReviewResult, ReviewRule
from app.services.param_resolve import resolve as resolve_params
from app.models.spec import CpSpec


@dataclass
class WaferReviewResult:
    wafer_id: str
    wafer_db_id: int
    param_name: str
    average: float
    stdev: float
    max_val: float
    min_val: float
    bin1_yield: float
    q1_yield: Optional[float]
    q2_yield: Optional[float]
    q3_yield: Optional[float]
    p05: Optional[float] = None
    p95: Optional[float] = None


def parse_bins(text_value: Optional[str]) -> set[int]:
    """"2, 3" -> {2, 3}. Bin 1 is the good bin, never an edge one."""
    out = set()
    for part in str(text_value or "").replace("，", ",").replace("、", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit() and int(part) != 1:
            out.add(int(part))
    return out


def yield_base(gross_die: int, total_die: Optional[int], edge_die: int) -> int:
    """The die count yields are taken over.

    強茂's VBA: CP Yield = good dies / (CP 總Die數 - Edge Die). The set total
    wins over the dies the file happens to hold; edge dies (an edge bin the
    product names) are not counted against the wafer. Neither set: the file's
    dies, as before.
    """
    base = total_die if total_die and total_die > 0 else gross_die
    return max(base - (edge_die or 0), 0)


def calculate_wafer_param_review(
    values: list[float],
    total_die_count: int,
    q1_lower: Optional[float],
    q1_upper: Optional[float],
    q2_lower: Optional[float],
    q2_upper: Optional[float],
    q3_lower: Optional[float],
    q3_upper: Optional[float],
) -> dict:
    """
    Statistics and yields for one parameter on one wafer. Sample stdev (ddof=1),
    matching the VBA this was ported from.

    Limits are INCLUSIVE: a die sitting exactly on a limit passes. The original
    VBA used COUNTIFS(">" & lower, "<" & upper) and this port copied it, which
    was wrong. Vendors write a lower limit of 0 for leakage and the tester
    measures exactly 0 — a good reading — so the strict form failed those dies.

    Measured across both sites: the inclusive form reproduces the wafer's bin
    yield on 18 of 19 products, while the strict form collapsed seven of them
    (捷捷微 JI30050A read 0.00% against a bin yield of 100%, 新潔能 the same).
    That invariant is the check: 徐州's Q1 limits ARE the vendor's CP limits, so
    counting dies inside them has to reproduce how the tester binned them.

    Q yields return None when no rule is defined (both lower and upper are None).
    This is distinct from 0.0 (rule defined but no dies pass).
    """
    def q_yield_empty(lower: Optional[float], upper: Optional[float]) -> Optional[float]:
        # No rule defined → N/A (None), not "pass by default"
        if lower is None and upper is None:
            return None
        return 0.0

    if not values:
        return {
            "average": 0.0, "stdev": 0.0, "max_val": 0.0, "min_val": 0.0,
            "bin1_yield": 0.0, "p05": None, "p95": None,
            "q1_yield": q_yield_empty(q1_lower, q1_upper),
            "q2_yield": q_yield_empty(q2_lower, q2_upper),
            "q3_yield": q_yield_empty(q3_lower, q3_upper),
        }

    arr = np.array(values, dtype=np.float64)
    bin1_count = len(arr)

    avg = float(np.mean(arr))
    stdev = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    max_val = float(np.max(arr))
    min_val = float(np.min(arr))

    bin1_yield = bin1_count / total_die_count if total_die_count > 0 else 0.0
    # Excel's PERCENTILE (linear interpolation) - numpy's default - so the
    # figures match 強茂's VBA 5%_Tile / 95%_Tile to the digit.
    p05, p95 = (float(v) for v in np.percentile(arr, [5, 95]))

    def q_yield(lower: Optional[float], upper: Optional[float]) -> Optional[float]:
        if lower is None and upper is None:
            return None  # No rule defined → N/A, NOT "pass by default"
        # Inclusive: a spec of "IGSS <= 100nA" passes at exactly 100nA, and a
        # lower limit of 0 passes at exactly 0. See the note above.
        if lower is not None and upper is not None:
            mask = (arr >= lower) & (arr <= upper)
        elif lower is not None:
            mask = arr >= lower
        else:
            mask = arr <= upper
        count = int(np.sum(mask))
        return count / total_die_count if total_die_count > 0 else 0.0

    return {
        "average": avg,
        "stdev": stdev,
        "max_val": max_val,
        "min_val": min_val,
        "bin1_yield": bin1_yield,
        "p05": p05,
        "p95": p95,
        "q1_yield": q_yield(q1_lower, q1_upper),
        "q2_yield": q_yield(q2_lower, q2_upper),
        "q3_yield": q_yield(q3_lower, q3_upper),
    }


def scaled_limits(lower: Optional[float], upper: Optional[float],
                  scale: float) -> tuple[Optional[float], Optional[float]]:
    """Limits on (reading x scale), expressed on the reading itself.

    `reading * scale` within [lower, upper] is `reading` within
    [lower / scale, upper / scale] - with the ends swapped when the scale is
    negative (a P-channel part: -1 turns 1.2 ~ 2.5 V into -2.5 ~ -1.2 V).
    """
    lo = lower / scale if lower is not None else None
    hi = upper / scale if upper is not None else None
    return (hi, lo) if scale < 0 else (lo, hi)


def combined_die_yield(
    die_vectors: dict,
    limits: dict[str, tuple[Optional[float], Optional[float]]],
    total_die_count: int,
) -> Optional[float]:
    """True combined (die-intersection) yield for one Q level on one wafer.

    A die counts only if EVERY parameter that has a limit at this Q level is
    within spec, limits inclusive — the same rule as the per-parameter yield.
    Denominator is the wafer's total die count, consistent with bin1/per-param
    yields. Returns None when no parameter has a limit at this level (→ N/A),
    matching the per-param "no rule" convention.

    `die_vectors` maps die_id -> {param_name: value} for Bin1 dies only.
    """
    if not limits:
        return None
    if total_die_count <= 0:
        return 0.0
    passing = 0
    for vec in die_vectors.values():
        ok = True
        for pname, (lower, upper) in limits.items():
            v = vec.get(pname)
            # A missing value can't be shown to pass → the die fails this level.
            if v is None:
                ok = False
                break
            if lower is not None and v < lower:
                ok = False
                break
            if upper is not None and v > upper:
                ok = False
                break
        if ok:
            passing += 1
    return passing / total_die_count


def execute_review(db: Session, lot_id: int, param_names: list[str] | None = None) -> list[WaferReviewResult]:
    """
    Execute review for all wafers in a lot.
    Optimized: loads all data per wafer in one query, then computes in-memory.
    """
    from app.models.lot import Lot

    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        return []

    wafers = db.query(Wafer).filter(Wafer.lot_id == lot_id).all()
    if not wafers:
        return []

    # Get review rules for this product
    rules = {}
    if lot.product_id:
        # The product's own rules. Rules of a 成品群組 (migration 035) are judged
        # per group, not mixed in here.
        rule_rows = (db.query(ReviewRule)
                     .filter(ReviewRule.product_id == lot.product_id,
                             ReviewRule.group_id.is_(None))
                     .all())
        for r in rule_rows:
            rules[r.param_name] = r
    group_rules = _group_rules(db, lot.product_id) if lot.product_id else {}
    product = lot.product
    edge_bins = parse_bins(product.edge_bins) if product is not None else set()
    total_die = product.total_die if product is not None else None

    # Fallback: load cp_specs limits for Q1 when no ReviewRule exists
    cp_spec_map: dict[str, CpSpec] = {}
    spec_rows = db.query(CpSpec).filter(CpSpec.lot_id == lot_id).all()
    for s in spec_rows:
        cp_spec_map[s.param_name] = s

    # A spec sheet names a measurement the way a datasheet does — "BVDSS
    # @250uA" — and a test program names a test: "BVDS1_250uA&Bin5". Both are
    # right in their own document, and an exact lookup matches neither to the
    # other, so a limit the customer did set went unchecked and nothing said so.
    #
    # Resolved rather than corrected: a CP upload must not rewrite the
    # specification it is judged against. Shared with the rules list, which was
    # marking these same rules as never checked while this code was happily
    # applying them.
    # Other spellings of a rule's test the product has on record (VBA import:
    # 莫迅's csv says "Igs_20", its -Data.xls "3 Igss_20" - one column, one
    # test). {spelling: rule name}.
    aliases = _aliases(db, lot.product_id) if lot.product_id else {}
    if rules or group_rules:
        measured = {r[0] for r in db.execute(text("""
            SELECT DISTINCT ev.param_name
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            JOIN wafers w ON dd.wafer_id = w.id
            WHERE w.lot_id = :lot
        """), {"lot": lot_id})}
        for pname, rule_name in resolve_params(rules.keys(), measured).items():
            rules.setdefault(pname, rules[rule_name])
        _apply_aliases(rules, measured, aliases)
        for grules in group_rules.values():
            _apply_aliases(grules, measured, aliases)

    # Delete old results for this lot's wafers
    wafer_ids = [w.id for w in wafers]
    db.query(ReviewResult).filter(ReviewResult.wafer_id.in_(wafer_ids)).delete(synchronize_session=False)
    db.query(ReviewGroupResult).filter(ReviewGroupResult.wafer_id.in_(wafer_ids)).delete(
        synchronize_session=False)
    group_rows = []

    results = []
    result_objects = []

    for wafer in wafers:
        if edge_bins:
            wafer.edge_die = db.execute(
                text("SELECT COUNT(*) FROM die_data WHERE wafer_id = :w AND bin IN (%s)"
                     % ",".join(str(b) for b in sorted(edge_bins))),
                {"w": wafer.id}).scalar() or 0
        else:
            wafer.edge_die = None
        total_die_count = yield_base(wafer.gross_die or 0, total_die, wafer.edge_die or 0)
        if edge_bins or total_die:
            # The wafer's own bin yield is read by the dashboard and history
            # pages; it has to agree with the review's.
            wafer.bin1_yield = (wafer.bin1_count or 0) / total_die_count if total_die_count else 0

        # Load ALL Bin=1 electrical values for this wafer in ONE query. Keep the
        # die id so we can also compute the die-intersection combined yield.
        rows = db.execute(text("""
            SELECT ev.die_id, ev.param_name, ev.value
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            WHERE dd.wafer_id = :wafer_id AND dd.bin = 1 AND ev.value IS NOT NULL
        """), {"wafer_id": wafer.id}).fetchall()

        # Group values by param (per-param stats) and by die (combined yield).
        param_values: dict[str, list[float]] = defaultdict(list)
        die_vectors: dict[int, dict[str, float]] = defaultdict(dict)
        for die_id, pname, val in rows:
            fv = float(val)
            param_values[pname].append(fv)
            die_vectors[die_id][pname] = fv

        # Q-level limit maps for the combined yield, filled in the param loop.
        q1_limits: dict[str, tuple] = {}
        q2_limits: dict[str, tuple] = {}
        q3_limits: dict[str, tuple] = {}

        # If no param_names specified, use all discovered params
        if param_names is None and not results:
            param_names = sorted(param_values.keys())

        for pname in (param_names or []):
            values = param_values.get(pname, [])

            rule = rules.get(pname)
            spec = cp_spec_map.get(pname)

            # Q1 limits: prefer ReviewRule, fallback to cp_specs
            q1_lo = float(rule.q1_lower) if rule and rule.q1_lower is not None else (
                float(spec.lower_limit) if spec and spec.lower_limit is not None else None
            )
            q1_hi = float(rule.q1_upper) if rule and rule.q1_upper is not None else (
                float(spec.upper_limit) if spec and spec.upper_limit is not None else None
            )
            # Q2/Q3 come only from ReviewRule (no cp_specs fallback).
            q2_lo = float(rule.q2_lower) if rule and rule.q2_lower is not None else None
            q2_hi = float(rule.q2_upper) if rule and rule.q2_upper is not None else None
            q3_lo = float(rule.q3_lower) if rule and rule.q3_lower is not None else None
            q3_hi = float(rule.q3_upper) if rule and rule.q3_upper is not None else None
            # Limits written in the 測規's units and sign (VBA 需乘上數值): bring
            # them to the file's instead of rescaling every reading.
            scale = float(rule.scale) if rule and rule.scale not in (None, 0) else None
            if scale is not None and scale != 1:
                q2_lo, q2_hi = scaled_limits(q2_lo, q2_hi, scale)
                q3_lo, q3_hi = scaled_limits(q3_lo, q3_hi, scale)

            # Collect limits for the wafer-level combined (die-intersection) yield.
            if q1_lo is not None or q1_hi is not None:
                q1_limits[pname] = (q1_lo, q1_hi)
            if q2_lo is not None or q2_hi is not None:
                q2_limits[pname] = (q2_lo, q2_hi)
            if q3_lo is not None or q3_hi is not None:
                q3_limits[pname] = (q3_lo, q3_hi)

            calc = calculate_wafer_param_review(
                values=values,
                total_die_count=total_die_count,
                q1_lower=q1_lo,
                q1_upper=q1_hi,
                q2_lower=q2_lo,
                q2_upper=q2_hi,
                q3_lower=q3_lo,
                q3_upper=q3_hi,
            )

            result_objects.append({
                "wafer_id": wafer.id,
                "param_name": pname,
                "average": calc["average"],
                "stdev": calc["stdev"],
                "max_val": calc["max_val"],
                "min_val": calc["min_val"],
                "bin1_yield": calc["bin1_yield"],
                "q1_yield": calc["q1_yield"],
                "q2_yield": calc["q2_yield"],
                "q3_yield": calc["q3_yield"],
                "p05": calc["p05"],
                "p95": calc["p95"],
            })

            results.append(WaferReviewResult(
                wafer_id=wafer.wafer_id,
                wafer_db_id=wafer.id,
                param_name=pname,
                **calc,
            ))

        # Store the wafer-level combined (die-intersection) yields.
        wafer.q1_combined = combined_die_yield(die_vectors, q1_limits, total_die_count)
        wafer.q2_combined = combined_die_yield(die_vectors, q2_limits, total_die_count)
        wafer.q3_combined = combined_die_yield(die_vectors, q3_limits, total_die_count)

        for gid, grules in group_rules.items():
            group_rows += group_wafer_yields(wafer.id, gid, grules, param_values,
                                             die_vectors, total_die_count)

    # Bulk insert review results
    if result_objects:
        db.execute(ReviewResult.__table__.insert(), result_objects)
    if group_rows:
        db.execute(ReviewGroupResult.__table__.insert(), group_rows)

    # Update lot status
    lot.status = "reviewed"
    db.commit()

    return results


def _rule_limits(rule) -> tuple[tuple, tuple]:
    """A rule's 內規 and QC limits, brought to the file's units."""
    q2 = (float(rule.q2_lower) if rule.q2_lower is not None else None,
          float(rule.q2_upper) if rule.q2_upper is not None else None)
    q3 = (float(rule.q3_lower) if rule.q3_lower is not None else None,
          float(rule.q3_upper) if rule.q3_upper is not None else None)
    scale = float(rule.scale) if rule.scale not in (None, 0) else None
    if scale is not None and scale != 1:
        q2, q3 = scaled_limits(*q2, scale), scaled_limits(*q3, scale)
    return q2, q3


def _group_rules(db: Session, product_id: int) -> dict[int, dict]:
    """{group_id: {param: rule}} for a product's 成品群組."""
    out: dict[int, dict] = defaultdict(dict)
    for r in (db.query(ReviewRule)
              .filter(ReviewRule.product_id == product_id, ReviewRule.group_id.isnot(None))
              .all()):
        out[r.group_id][r.param_name] = r
    return dict(out)


def group_wafer_yields(wafer_id: int, group_id: int, rules: dict, param_values: dict,
                       die_vectors: dict, total_die_count: int) -> list[dict]:
    """One 成品群組 on one wafer: per-parameter 內規 / QC yields, then the
    combined row (param_name None) - dies inside every limit of the group.
    A parameter the file does not measure is skipped, not failed: the VBA only
    judges the items it found."""
    def frac(n):
        return n / total_die_count if total_die_count > 0 else 0.0

    rows, q2_all, q3_all = [], {}, {}
    for pname, rule in rules.items():
        if pname not in param_values:
            continue
        q2, q3 = _rule_limits(rule)
        vals = np.array(param_values[pname], dtype=np.float64)
        out = {"wafer_id": wafer_id, "group_id": group_id, "param_name": pname,
               "q2_yield": None, "q3_yield": None}
        for key, (lo, hi), bucket in (("q2_yield", q2, q2_all), ("q3_yield", q3, q3_all)):
            if lo is None and hi is None:
                continue
            mask = np.ones(len(vals), dtype=bool)
            if lo is not None:
                mask &= vals >= lo
            if hi is not None:
                mask &= vals <= hi
            out[key] = frac(int(mask.sum()))
            bucket[pname] = (lo, hi)
        rows.append(out)
    if rows:
        rows.append({"wafer_id": wafer_id, "group_id": group_id, "param_name": None,
                     "q2_yield": combined_die_yield(die_vectors, q2_all, total_die_count),
                     "q3_yield": combined_die_yield(die_vectors, q3_all, total_die_count)})
    return rows


def _aliases(db: Session, product_id: int) -> dict[str, str]:
    from app.models.param_alias import ParamAlias
    return {a.sheet_name: a.param_name
            for a in db.query(ParamAlias).filter(ParamAlias.product_id == product_id)}


def _apply_aliases(rules: dict, measured: set, aliases: dict[str, str]) -> None:
    """Let a rule answer for a measured test written another way, when the
    product records that spelling (only where the test has no rule of its own)."""
    for m in measured:
        target = aliases.get(m)
        if m not in rules and target in rules:
            rules[m] = rules[target]
