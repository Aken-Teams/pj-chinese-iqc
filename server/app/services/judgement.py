"""Turn a lot's yield into PASS / WARN / HOLD, using the site's own thresholds.

The cut-offs used to be the literals 95 and 98, written out twice — once in
routers/history.py and once in routers/review.py — and they matched neither
site. 無錫's written rule is "低于80% HOLD，低于90% WARN，高于90% PASS"; 徐州 judge
off Q1-Q3. Both are the same measurement underneath: 徐州's Q1 limits are the
vendor's own CP limits, so Q1 yield reproduces the bin yield exactly. One
threshold per site over Q1 therefore serves both, and either can move theirs
without touching the other.

The result is advisory. A person confirms it, and their decision is stored
separately so re-running a review never overwrites it.

Every run also appends a `lot_judgements` row naming the ruleset version and
the cut-offs it used. Limits legitimately change — a lot re-judged after one
does should say so, rather than quietly replacing the verdict it had before.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models.audit import LotJudgement
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewThreshold
from app.models.wafer import Wafer
from app.services.rules_export import current_version

PASS = "PASS"
WARN = "WARN"
HOLD = "HOLD"

# Used only if the thresholds table is empty, which migration 017 seeds.
_FALLBACK = (0.90, 0.80, "q1")


def get_thresholds(db: Session, domain: Optional[str]) -> tuple[float, float, str]:
    """(pass_min, warn_min, basis) for a site, falling back to the global row."""
    row = (db.query(ReviewThreshold)
           .filter(ReviewThreshold.domain == domain).first())
    if row is None:
        row = (db.query(ReviewThreshold)
               .filter(ReviewThreshold.domain.is_(None)).first())
    if row is None:
        return _FALLBACK
    return (float(row.pass_min), float(row.warn_min), row.basis or "q1")


def classify(yield_value: Optional[float], pass_min: float, warn_min: float) -> Optional[str]:
    """PASS at or above pass_min, WARN at or above warn_min, HOLD below.

    None in, None out: a lot with nothing to measure is not a passing lot, and
    calling it HOLD would raise an alarm about missing data rather than quality.
    """
    if yield_value is None:
        return None
    if yield_value >= pass_min:
        return PASS
    if yield_value >= warn_min:
        return WARN
    return HOLD


_COMBINED_COLUMN = {"q1": "q1_combined", "q2": "q2_combined", "q3": "q3_combined"}

# Severity order, for taking the worst of several verdicts.
_SEVERITY = {PASS: 0, WARN: 1, HOLD: 2}


def lot_yield(db: Session, lot: Lot, basis: str) -> Optional[float]:
    """The lot's yield on the given basis, averaged over its wafers.

    Q1 falls back to the bin yield per wafer: a wafer with no Q1 limits still
    has a bin yield, and dropping it would quietly shrink the denominator.

    Q2 and Q3 get no such fallback. A wafer with no 特規 limits has not been
    measured at that grade, and substituting its bin yield would invent a pass
    for a check that never ran.
    """
    wafers = db.query(Wafer).filter(Wafer.lot_id == lot.id).all()
    if not wafers:
        return None
    column = _COMBINED_COLUMN.get(basis)
    values = []
    for w in wafers:
        v = None
        if column is not None:
            raw = getattr(w, column, None)
            if raw is not None:
                v = float(raw)
        if v is None and basis in ("q1", "bin1") and w.bin1_yield is not None:
            v = float(w.bin1_yield)
        if v is not None:
            values.append(v)
    return sum(values) / len(values) if values else None


def _worst(*verdicts: Optional[str]) -> Optional[str]:
    """The most severe verdict present, ignoring the ones that had nothing to
    measure."""
    present = [v for v in verdicts if v is not None]
    if not present:
        return None
    return max(present, key=lambda v: _SEVERITY.get(v, 0))


def level_gates(db: Session, lot: Lot) -> list[tuple[str, float, float]]:
    """Extra acceptance bars that apply to this lot: (level, pass_min, warn_min).

    徐州 accept 捷捷微 at 特規 ≥ 97% and 祥瑞微 at ≥ 95% — the same grade, a
    different bar per vendor, on top of the site's own judgement. A row naming
    no vendor applies to every vendor at that site; a row naming one overrides
    it for that vendor.
    """
    vendor_id = (
        db.query(Product.vendor_id)
        .filter(Product.id == lot.product_id)
        .scalar()
    )
    rows = (
        db.query(ReviewThreshold)
        .filter(ReviewThreshold.level.isnot(None),
                ReviewThreshold.domain == lot.domain)
        .all()
    )
    by_level: dict[str, ReviewThreshold] = {}
    for r in rows:
        if r.vendor_id is not None and r.vendor_id != vendor_id:
            continue
        kept = by_level.get(r.level)
        # A vendor-specific bar beats the site-wide one for the same grade.
        if kept is None or (kept.vendor_id is None and r.vendor_id is not None):
            by_level[r.level] = r
    return [(lvl, float(r.pass_min), float(r.warn_min)) for lvl, r in by_level.items()]


def judge_lot(db: Session, lot: Lot, user=None,
              note: Optional[str] = None) -> tuple[Optional[str], Optional[float]]:
    """Work out and store the system's judgement for a lot, and file the result.

    Only `judgement` / `judged_yield` are touched on the lot itself;
    `confirmed_judgement` is a person's decision and is never written here.

    The `lot_judgements` row is the durable part: it keeps this verdict, the
    ruleset version behind it and the bands it was measured against, so a later
    re-judge adds to the record instead of erasing it. `note` is how a re-judge
    says what it undid.
    """
    pass_min, warn_min, basis = get_thresholds(db, lot.domain)
    value = lot_yield(db, lot, basis)
    # A site may judge on 特規 — 徐州 do — and a product with no 特規 limits
    # then has nothing to read. Falling back to Q1 keeps the lot judged on
    # something rather than leaving it with no verdict at all; Q1 itself falls
    # back to the bin yield, so this always produces a number. The lot knows
    # which grade it was actually judged on, so the page can say so.
    basis_used = basis
    if value is None and basis != "q1":
        value = lot_yield(db, lot, "q1")
        basis_used = "q1"
    verdict = classify(value, pass_min, warn_min)

    # Then every extra bar this lot's vendor is held to. A gate whose grade has
    # no limits configured yields None and is skipped — it must not hold a lot
    # for a check nobody set up.
    for level, gate_pass, gate_warn in level_gates(db, lot):
        verdict = _worst(verdict, classify(lot_yield(db, lot, level), gate_pass, gate_warn))

    lot.judgement = verdict
    # The yield on record stays the one the site judges on, so the number next
    # to the verdict is still the number the site asked to be judged by.
    lot.judged_yield = value

    db.add(LotJudgement(
        lot_id=lot.id,
        judged_by=user.id if user else None,
        judged_by_name=(user.name or user.employee_id) if user else None,
        judgement=verdict,
        judged_yield=value,
        rule_version=current_version(db, lot.domain),
        pass_min=pass_min,
        warn_min=warn_min,
        basis=basis_used,
        note=note,
    ))
    return verdict, value
