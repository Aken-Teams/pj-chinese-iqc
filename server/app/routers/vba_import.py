"""Import review limits from 岡山's VBA workbooks.

Preview reads each workbook and says what it would write - which product, which
測項 each VBA item maps to, new / changed / unchanged rules - and changes
nothing. Confirm re-reads the same files and writes, as one ruleset version.
"""
from __future__ import annotations

import os
import shutil
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import can_see_all_domains, get_current_user, get_db
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.user import User
from app.services import audit
from app.services.vba_import import apply_rules, group_of, group_settings, plan_rules, resolve, settings_changes
from app.services.vba_rules import read_totallist

router = APIRouter(prefix="/api/vba-import", tags=["vba-import"])

_PREFIX = "vba_"


def _site(user: User, site: str) -> str:
    if can_see_all_domains(user):
        if not site:
            raise HTTPException(400, "請指定廠區")
        return site
    if not user.domain:
        raise HTTPException(403, "帳號沒有廠區")
    return user.domain


def _token_path(token: str) -> str:
    base = os.path.basename(token)
    if not base.startswith(_PREFIX) or base != token:
        raise HTTPException(400, "檔案代號不正確")
    path = os.path.join(settings.UPLOAD_DIR, base)
    if not os.path.exists(path):
        raise HTTPException(400, "檔案已過期，請重新上傳")
    return path


def _describe(db: Session, domain: str, path: str, file_name: str, token: str,
              product_code: str | None = None) -> tuple[dict, object, list]:
    spec = read_totallist(path, file_name)
    res = resolve(db, domain, spec)
    if product_code and res.product is None:
        # The user named the 型號 the ERP report could not.
        existing = (db.query(Product)
                    .filter(Product.domain == domain, Product.product_code == product_code).first())
        res.product, res.product_code = existing, product_code
        res.problems = [p for p in res.problems if "型號" not in p]
    plans = plan_rules(db, res)
    settings = {**settings_changes(res.product, spec), **group_settings(res.product, spec)}
    changed = any(pl.status != "same" for pl in plans) or bool(settings)
    out = {
        "token": token,
        "file_name": file_name,
        "wafer_part_no": spec.wafer_part_no,
        "product_label": spec.product_label,
        "product_code": res.product_code,
        "product_exists": res.product is not None,
        "vendor_code": res.vendor.code if res.vendor else None,
        "vendor_guessed": res.vendor_guessed,
        "template": res.fmt.format_name if res.fmt else None,
        "groups": [g.name for g in spec.groups] if len(spec.groups) > 1 else [],
        # 岡山's one-workbook-per-finished-product: the group it is filed under.
        "finished_product": group_of(spec)[0],
        "items": [{"item": m.item, "column": m.column, "param": m.param, "sure": m.sure,
                   "scale": m.scale} for m in res.matches],
        "rules": [{"group": pl.group, "param": pl.param, "q2": list(pl.q2), "q3": list(pl.q3),
                   "scale": pl.scale, "status": pl.status, "before": pl.before} for pl in plans],
        "problems": res.problems,
        # CP 總Die數 / edge bins / 允收良率 the import would set on the product.
        "settings": {k: {"before": a, "after": b} for k, (a, b) in settings.items()},
        # A vendor guessed from templates alone needs a person's look first.
        "ready": changed and bool(plans) and bool(res.product_code)
                 and not res.problems and not res.vendor_guessed,
        # Everything already imported, unchanged: nothing to do.
        "up_to_date": bool(plans) and not changed,
    }
    return out, res, plans


@router.post("/preview")
def preview(files: list[UploadFile] = File(...), site: str = Form(""),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    domain = _site(user, site)
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    out = []
    for f in files:
        name = f.filename or "vba.xlsm"
        if not name.lower().endswith((".xlsm", ".xlsx")):
            out.append({"file_name": name, "problems": ["只接受 VBA 的 .xlsm / .xlsx 檔"],
                        "ready": False, "rules": [], "items": []})
            continue
        token = f"{_PREFIX}{uuid.uuid4().hex}.xlsm"
        path = os.path.join(settings.UPLOAD_DIR, token)
        with open(path, "wb") as dst:
            shutil.copyfileobj(f.file, dst)
        try:
            desc, _res, _plans = _describe(db, domain, path, name, token)
        except Exception as e:  # noqa: BLE001 - one unreadable workbook must not sink the batch
            desc = {"token": token, "file_name": name, "problems": [f"讀取失敗：{e}"],
                    "ready": False, "rules": [], "items": []}
        out.append(desc)
    return out


class ConfirmFile(BaseModel):
    token: str
    file_name: str
    # Only when the preview could not tell: the 型號 to file the rules under.
    product_code: str | None = None


class ConfirmRequest(BaseModel):
    site: str = ""
    files: list[ConfirmFile]


@router.post("/confirm")
def confirm(req: ConfirmRequest, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    from app.routers.rules import _file_revision, _rules_count
    domain = _site(user, req.site)
    before = _rules_count(db, domain)
    results, changes = [], []
    for f in req.files:
        path = _token_path(f.token)
        desc, res, plans = _describe(db, domain, path, f.file_name, f.token, f.product_code)
        if not desc["ready"]:
            results.append({"file_name": f.file_name, "skipped": True,
                            "reason": "；".join(desc["problems"]) or "沒有可匯入的規則"})
            continue
        done = apply_rules(db, domain, res, plans, user.id)
        results.append({"file_name": f.file_name, "skipped": False, **done})
        changes += [{"product_code": done["product_code"], "group": pl.group, "param": pl.param,
                     "status": pl.status, "q2": list(pl.q2), "q3": list(pl.q3), "scale": pl.scale}
                    for pl in plans if pl.status != "same"]
    imported = [r for r in results if not r["skipped"]]
    if not imported:
        raise HTTPException(400, "沒有可匯入的檔案：" + "；".join(
            f"{r['file_name']}：{r['reason']}" for r in results))
    after = _rules_count(db, domain)
    version = _file_revision(db, user, domain, "import", before, after,
                             "VBA 規格轉入（%d 個檔案）" % len(imported), changes)
    audit.record(db, user, "import_vba_rules", audit.RULE, None, domain=domain,
                 summary="VBA 規格轉入 %d 個檔案：新增 %d、更新 %d 條規則（V%d）" % (
                     len(imported), sum(r["created"] for r in imported),
                     sum(r["updated"] for r in imported), version),
                 detail={"files": [r["file_name"] for r in imported], "version": version})
    db.commit()
    for f in req.files:
        try:
            os.remove(_token_path(f.token))
        except HTTPException:
            pass
    return {"version": version, "results": results}
