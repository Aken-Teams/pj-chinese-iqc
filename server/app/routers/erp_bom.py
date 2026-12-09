"""ERP 用料表 (PJBMR011): import, and look up which finished products a chip feeds.

A site imports its report; the chip lines replace that site's previous ones,
and each product whose chip model appears in the report gets its WAF number.
"""
from __future__ import annotations

import os
import shutil
import tempfile

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.dependencies import can_see_all_domains, get_current_user, get_db
from app.models.erp_bom import ErpBomItem
from app.models.product import Product
from app.models.user import User
from app.services import audit
from app.services.erp_bom import chip_model, read_bom
from app.services.wafer_part import canonical, chip_base, same_chip

router = APIRouter(prefix="/api/erp-bom", tags=["erp-bom"])


def _site(user: User, site: str) -> str:
    if can_see_all_domains(user):
        if not site:
            raise HTTPException(400, "請指定廠區")
        return site
    if not user.domain:
        raise HTTPException(403, "帳號沒有廠區")
    return user.domain


def link_products(db: Session, domain: str, rows: list[dict]) -> list[dict]:
    """Write each chip's WAF number onto the product carrying its model.

    Only fills a blank: a WAF number someone set by hand is not overwritten.
    Returns what was linked.
    """
    models: dict[str, str] = {}
    for r in rows:
        m = chip_model(r.get("wafer_type"))
        if m:
            models.setdefault(m.upper(), r["wafer_part_no"])
    linked = []
    for p in db.query(Product).filter(Product.domain == domain).all():
        for name in (p.product_code, p.external_code):
            waf = models.get((name or "").upper())
            if waf and not p.wafer_part_no:
                p.wafer_part_no = waf
                linked.append({"product_code": p.product_code, "wafer_part_no": waf})
                break
    return linked


def replace_site_bom(db: Session, domain: str, rows: list[dict]) -> int:
    db.query(ErpBomItem).filter(ErpBomItem.domain == domain).delete(synchronize_session=False)
    db.bulk_insert_mappings(ErpBomItem, [{**r, "domain": domain} for r in rows])
    return len(rows)


@router.post("/import")
def import_bom(file: UploadFile = File(...), site: str = "",
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    domain = _site(user, site)
    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "請上傳 ERP 匯出的 .xlsx 用料表")
    fd, path = tempfile.mkstemp(suffix=".xlsx")
    try:
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(file.file, out)
        bom = read_bom(path)
    finally:
        os.remove(path)
    if bom.header_row is None:
        raise HTTPException(400, "找不到用料表的欄位（成品料號、元件料號），請確認是 PJBMR011 報表")
    if not bom.rows:
        raise HTTPException(400, "用料表裡沒有晶片（WAF 料號）的資料")

    count = replace_site_bom(db, domain, bom.rows)
    linked = link_products(db, domain, bom.rows)
    chips = len({r["wafer_part_no"] for r in bom.rows})
    audit.record(db, user, "import_erp_bom", audit.PRODUCT, None, domain=domain,
                 summary="匯入 ERP 用料表 %s：%d 個晶片、%d 筆成品對應，連結 %d 個型號" % (
                     file.filename, chips, count, len(linked)),
                 detail={"file": file.filename, "linesRead": bom.lines_read,
                         "chips": chips, "lines": count, "linked": linked[:200],
                         "missingColumns": bom.missing})
    db.commit()
    return {"linesRead": bom.lines_read, "chips": chips, "lines": count,
            "linked": linked, "missingColumns": bom.missing}


@router.get("/summary")
def summary(site: str = "", db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    domain = _site(user, site)
    q = db.query(ErpBomItem).filter(ErpBomItem.domain == domain)
    return {
        "lines": q.count(),
        "chips": db.query(func.count(func.distinct(ErpBomItem.wafer_part_no)))
                   .filter(ErpBomItem.domain == domain).scalar() or 0,
        "importedAt": (db.query(func.max(ErpBomItem.imported_at))
                       .filter(ErpBomItem.domain == domain).scalar()),
    }


@router.get("/chips/{wafer_part_no}")
def chip_lines(wafer_part_no: str, site: str = "", db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    """The finished products one chip goes into (k / pcs numbers both work)."""
    domain = _site(user, site)
    rows = (db.query(ErpBomItem)
            .filter(ErpBomItem.domain == domain,
                    same_chip(ErpBomItem.wafer_part_no, wafer_part_no))
            .order_by(ErpBomItem.pj_type).all())
    return [{"product_part_no": r.product_part_no, "pj_type": r.pj_type,
             "pj_package": r.pj_package, "pj_function": r.pj_function, "doc_no": r.doc_no,
             "wafer_type": r.wafer_type, "wafer_vendor": r.wafer_vendor} for r in rows]


@router.get("/search")
def search(q: str = "", site: str = "", limit: int = 30, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    """Chips by WAF number, chip model or supplier - for the upload picker."""
    domain = _site(user, site)
    like = f"%{q.strip()}%"
    rows = (db.query(ErpBomItem.wafer_part_no, ErpBomItem.wafer_type, ErpBomItem.wafer_vendor,
                     func.count(ErpBomItem.id))
            .filter(ErpBomItem.domain == domain)
            .filter((ErpBomItem.wafer_part_no.like(like)) | (ErpBomItem.wafer_type.like(like))
                    | (ErpBomItem.wafer_vendor.like(like)))
            .group_by(ErpBomItem.wafer_part_no, ErpBomItem.wafer_type, ErpBomItem.wafer_vendor)
            .order_by(ErpBomItem.wafer_part_no).limit(min(limit, 100)).all())
    # The 型號 a pick files the lot under: a product already carrying the
    # chip number wins over the ERP chip model.
    owned = dict(db.query(Product.wafer_part_no, Product.product_code)
                 .filter(Product.domain == domain,
                         Product.wafer_part_no.in_([w for w, *_ in rows] or [""])).all())
    # One row per chip: the report spells a chip's type or supplier more than
    # one way ("MMN4569M-K" / "MMN4569M"), which listed the same WAF twice.
    out: dict[str, dict] = {}
    for w, t, v, n in rows:
        row = out.get(w)
        if row is None:
            out[w] = {"wafer_part_no": w, "wafer_type": t, "chip_model": chip_model(t),
                      "product_code": owned.get(w) or chip_model(t),
                      "wafer_vendor": v, "finished_products": n}
        else:
            row["finished_products"] += n
    return list(out.values())
