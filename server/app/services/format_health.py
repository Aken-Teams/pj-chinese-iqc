"""Does a format template still read the file it was built from?

無錫 spent a round of testing on a 世界先進 template that reported 669 wafers
with a variable die count for a file that is one wafer of 2,559 rows. Nothing
in the system said anything: a template is only exercised at upload time, and
by then the reading it produces looks like a property of the file rather than
of the template.

Every template keeps the sample it was built from, so it can be re-read at any
time and the result checked against what a working template must produce. The
point is to say so before a site discovers it by uploading production data.

What counts as broken is deliberately narrow — a template that reads no
parameters, or no wafers, or scrapes a label into the product id is wrong by
construction, not merely unusual. Anything subtler is left alone rather than
risk crying wolf over a format nobody has seen yet.
"""
from __future__ import annotations

import os
from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models.vendor import VendorFormat, VendorFormatSample
from app.services.parser.dynamic_parser import DynamicParser

OK = "ok"
BROKEN = "broken"
SUSPECT = "suspect"
UNCHECKED = "unchecked"


def _looks_like_id(value) -> bool:
    """A lot/product code rather than a label that leaked out of a neighbouring
    cell. Same rule the upload ranking uses."""
    if not value:
        return False
    text = str(value).strip()
    return bool(text) and ":" not in text and len(text) <= 40


# A result is kept until the template or its sample changes. Re-reading the
# sample on every list made opening a vendor slow - 漢磊's workbook takes 38 s
# to parse, 莫迅's -Data.xls over a second - for an answer that only changes
# when someone edits the template or a new sample arrives.
_CACHE: dict[int, tuple[tuple, dict]] = {}


def _cache_key(db: Session, fmt: VendorFormat, vendor_code: str) -> tuple:
    from sqlalchemy import inspect as sa_inspect
    sample = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.uploaded_at.desc())
              .first())
    stamp = None
    if sample is not None:
        path = os.path.join(settings.UPLOAD_DIR, sample.stored_name)
        stamp = (sample.stored_name, os.path.getmtime(path), os.path.getsize(path))             if os.path.exists(path) else (sample.stored_name, None, None)
    # Every layout field, not updated_at: a revision restore may not move it.
    layout = tuple((c.key, repr(getattr(fmt, c.key)))
                   for c in sa_inspect(VendorFormat).mapper.column_attrs if c.key != "updated_at")
    return (vendor_code, layout, stamp)


def cached_check(db: Session, fmt: VendorFormat, vendor_code: str) -> Optional[dict]:
    """The last result if the template and its sample are unchanged, else None."""
    hit = _CACHE.get(fmt.id)
    if hit and hit[0] == _cache_key(db, fmt, vendor_code):
        return hit[1]
    return None


def check_format(db: Session, fmt: VendorFormat, vendor_code: str) -> dict:
    key = _cache_key(db, fmt, vendor_code)
    hit = _CACHE.get(fmt.id)
    if hit and hit[0] == key:
        return hit[1]
    result = _check_format(db, fmt, vendor_code)
    _CACHE[fmt.id] = (key, result)
    return result


def _check_format(db: Session, fmt: VendorFormat, vendor_code: str) -> dict:
    """Re-read this template's newest sample and report on it.

    Returns {status, reason, detail} where status is one of ok / suspect /
    broken / unchecked. `reason` is a short key the UI translates; `detail`
    carries the numbers, which are what actually convince someone.
    """
    sample = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.uploaded_at.desc())
              .first())
    if sample is None:
        return {"status": UNCHECKED, "reason": "no_sample", "detail": None}

    path = os.path.join(settings.UPLOAD_DIR, sample.stored_name)
    if not os.path.exists(path):
        return {"status": UNCHECKED, "reason": "sample_missing", "detail": None}

    try:
        pv = DynamicParser.from_vendor_format(vendor_code, fmt).preview(path)
    except Exception as exc:  # noqa: BLE001 — any failure is a finding, not a crash
        return {"status": BROKEN, "reason": "parse_failed", "detail": str(exc)[:160]}

    params = len(pv.get("paramNames") or [])
    wafers = pv.get("wafersDetected") or 0
    rows = pv.get("dataRows") or 0
    detail = {"params": params, "wafers": wafers, "rows": rows,
              "productId": pv.get("productId"), "lotId": pv.get("lotId"),
              "sampleName": sample.file_name}

    # Wrong by construction: there is no CP format with no measurements, and
    # none that yields no wafer at all.
    if rows <= 0:
        return {"status": BROKEN, "reason": "no_rows", "detail": detail}
    if params == 0:
        return {"status": BROKEN, "reason": "no_params", "detail": detail}
    if wafers == 0:
        return {"status": BROKEN, "reason": "no_wafers", "detail": detail}

    # Worth a look, but a format may legitimately carry neither id.
    if pv.get("productId") and not _looks_like_id(pv.get("productId")):
        return {"status": SUSPECT, "reason": "product_is_a_label", "detail": detail}
    if pv.get("lotId") and not _looks_like_id(pv.get("lotId")):
        return {"status": SUSPECT, "reason": "lot_is_a_label", "detail": detail}
    if wafers > 1 and rows and wafers > rows / 4:
        # 無錫's broken 世界先進 template read 669 wafers out of 2,583 rows —
        # roughly one wafer per four dies, which no real lot looks like.
        return {"status": SUSPECT, "reason": "too_many_wafers", "detail": detail}

    return {"status": OK, "reason": None, "detail": detail}


def check_vendor_formats(db: Session, vendor_code: str,
                         formats: list[VendorFormat]) -> dict[int, dict]:
    return {f.id: check_format(db, f, vendor_code) for f in formats}
