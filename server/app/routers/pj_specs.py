"""PJ Type 測規庫 and review rules generated from it (三廠整合 phase 7).

Upload 測規 PDFs; for a chip, propose its review rules from the 測規 of the
finished products the ERP 用料表 puts on it (see services/spec_proposal.py);
a person reviews, adjusts the 封裝阻抗 and limits, and confirms.
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.dependencies import can_see_all_domains, get_current_user, get_db
from app.models.erp_bom import ErpBomItem
from app.models.pat import PjTypeSpec
from app.models.product import Product, ProductGroup
from app.models.review import ReviewRule
from app.models.user import User
from app.services import audit, pdf_spec
from app.services.spec_proposal import propose

router = APIRouter(prefix="/api/pj-specs", tags=["pj-specs"])


def _domain(user: User, site: str) -> str:
    if can_see_all_domains(user):
        if not site:
            raise HTTPException(400, "請指定廠區")
        return site
    if not user.domain:
        raise HTTPException(403, "帳號沒有廠區")
    return user.domain


@router.post("/upload")
def upload(files: list[UploadFile] = File(...), site: str = Form(""),
           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    domain = _domain(user, site)
    out = []
    for f in files:
        name = f.filename or "spec.pdf"
        if not name.lower().endswith(".pdf"):
            out.append({"fileName": name, "error": "只接受 PDF"})
            continue
        fd, path = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        try:
            with open(path, "wb") as dst:
                shutil.copyfileobj(f.file, dst)
            try:
                sections = pdf_spec.parse(path)
            except Exception as e:  # noqa: BLE001 - one bad PDF must not sink the batch
                out.append({"fileName": name, "error": f"讀取失敗：{e}"})
                continue
        finally:
            os.remove(path)
        if not sections:
            out.append({"fileName": name, "error": "找不到測規表（沒有 SYMBOL / TEST CONDITIONS 表頭）"})
            continue
        for sec in sections:
            if not sec.doc_no:
                out.append({"fileName": name, "error": "讀不到文件編號（S. NO）"})
                continue
            same = (db.query(PjTypeSpec)
                    .filter(PjTypeSpec.domain == domain, PjTypeSpec.doc_no == sec.doc_no,
                            PjTypeSpec.revision == sec.revision,
                            PjTypeSpec.section == (sec.section or "")).first())
            items = json.dumps([dataclasses.asdict(i) for i in sec.items], ensure_ascii=False)
            if same is None:
                same = PjTypeSpec(domain=domain, doc_no=sec.doc_no, revision=sec.revision,
                                  section=sec.section or "")
                db.add(same)
            same.pj_type, same.family, same.package = sec.pj_type, sec.family, sec.package
            same.items, same.file_name, same.uploaded_by = items, name, user.id
            linked = (db.query(ErpBomItem.pj_type).filter(ErpBomItem.domain == domain,
                                                         ErpBomItem.doc_no == sec.doc_no).distinct().count())
            out.append({"fileName": name, "docNo": sec.doc_no, "revision": sec.revision,
                        "pjType": sec.pj_type, "package": sec.package, "section": sec.section,
                        "items": len(sec.items), "erpTypes": linked})
    saved = [r for r in out if not r.get("error")]
    if saved:
        audit.record(db, user, "upload_pj_specs", audit.RULE, None, domain=domain,
                     summary="上傳測規 %d 份：%s" % (len(saved), "、".join(sorted({r["docNo"] for r in saved}))),
                     detail={"specs": saved})
    db.commit()
    return out


@router.get("")
def list_specs(q: str = "", site: str = "", db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    domain = _domain(user, site)
    query = db.query(PjTypeSpec).filter(PjTypeSpec.domain == domain)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(PjTypeSpec.doc_no.like(like) | PjTypeSpec.pj_type.like(like))
    rows = query.order_by(PjTypeSpec.doc_no, PjTypeSpec.section, PjTypeSpec.revision.desc()).limit(300).all()
    return [{"id": r.id, "docNo": r.doc_no, "revision": r.revision, "pjType": r.pj_type,
             "package": r.package, "section": r.section, "fileName": r.file_name,
             "items": json.loads(r.items or "[]"),
             "uploadedAt": r.uploaded_at.isoformat() if r.uploaded_at else None} for r in rows]


def _product(db: Session, product_id: int, user: User) -> Product:
    p = db.get(Product, product_id)
    if p is None or (not can_see_all_domains(user) and p.domain != user.domain):
        raise HTTPException(404, "找不到型號")
    return p


def _proposal_out(prop) -> dict:
    return {"groups": prop.groups, "missing": prop.missing, "unmatched": prop.unmatched,
            "impedance": prop.impedance, "packages": prop.packages, "cpTests": prop.cp_tests}


@router.get("/proposal/{product_id}")
def proposal(product_id: int, impedance: str = "", db: Session = Depends(get_db),
             user: User = Depends(get_current_user)):
    p = _product(db, product_id, user)
    if not p.wafer_part_no:
        raise HTTPException(400, "這個型號沒有晶片料號（WAF），無法從 ERP 用料表找到成品")
    try:
        imp = json.loads(impedance) if impedance else None
    except ValueError:
        raise HTTPException(400, "封裝阻抗格式不正確")
    return _proposal_out(propose(db, p, imp))


class ApplyRule(BaseModel):
    param: str
    q2: list[float | None]
    q3: list[float | None]
    scale: float | None = None


class ApplyGroup(BaseModel):
    name: str
    pjTypes: list[str] = []
    rules: list[ApplyRule]


class ApplyRequest(BaseModel):
    impedance: dict[str, float] = {}
    groups: list[ApplyGroup]


@router.post("/proposal/{product_id}/apply")
def apply(product_id: int, req: ApplyRequest, db: Session = Depends(get_db),
          user: User = Depends(get_current_user)):
    """Write the reviewed groups and their rules; the 封裝阻抗 is remembered."""
    from app.routers.rules import _file_revision, _rules_count
    p = _product(db, product_id, user)
    if not req.groups:
        raise HTTPException(400, "沒有要寫入的規格")
    before = _rules_count(db, p.domain)
    p.package_impedance = json.dumps(req.impedance, ensure_ascii=False) if req.impedance else p.package_impedance
    groups = {g.name: g for g in db.query(ProductGroup).filter(ProductGroup.product_id == p.id)}
    created = updated = 0
    changes = []
    for g in req.groups:
        grp = groups.get(g.name)
        if grp is None:
            grp = ProductGroup(product_id=p.id, name=g.name[:200],
                               pj_types=json.dumps(g.pjTypes, ensure_ascii=False), sort_order=len(groups))
            db.add(grp)
            db.flush()
            groups[g.name] = grp
        for r in g.rules:
            rule = (db.query(ReviewRule).filter(ReviewRule.product_id == p.id, ReviewRule.group_id == grp.id,
                                                ReviewRule.param_name == r.param).first())
            if rule is None:
                rule = ReviewRule(product_id=p.id, group_id=grp.id, param_name=r.param, created_by=user.id)
                db.add(rule)
                created += 1
            else:
                updated += 1
            rule.q2_lower, rule.q2_upper = (r.q2 + [None, None])[:2]
            rule.q3_lower, rule.q3_upper = (r.q3 + [None, None])[:2]
            rule.scale = r.scale
            changes.append({"product_code": p.product_code, "group": g.name, "param": r.param,
                            "q2": r.q2, "q3": r.q3, "scale": r.scale})
    after = _rules_count(db, p.domain)
    version = _file_revision(db, user, p.domain, "import", before, after,
                             "測規轉入 %s（%d 組）" % (p.product_code, len(req.groups)), changes)
    audit.record(db, user, "apply_pj_specs", audit.RULE, p.id, domain=p.domain,
                 summary="%s 由測規產生審核規格：%d 組，新增 %d、更新 %d 條（V%d）" % (
                     p.product_code, len(req.groups), created, updated, version),
                 detail={"groups": [g.name for g in req.groups], "impedance": req.impedance})
    db.commit()
    return {"version": version, "created": created, "updated": updated}
