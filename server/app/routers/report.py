"""強茂's yield report (CP Yield / CP ELEC Summary / Yield Result) for a lot."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.dependencies import assert_lot_visible, get_current_user, get_db
from app.models.lot import Lot
from app.models.user import User
from app.services import audit, report_excel

router = APIRouter(prefix="/api/report", tags=["report"])

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/lot/{lot_id}")
def lot_report(lot_id: int, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    lot = db.get(Lot, lot_id)
    if lot is None:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)
    if lot.status != "reviewed":
        raise HTTPException(400, "這批還沒執行審核，請先執行審核再匯出")
    data = report_excel.build(db, lot)
    name = report_excel.file_name(lot)
    audit.record(db, user, "export_yield_report", audit.REVIEW, lot.id, domain=lot.domain,
                 summary="%s 匯出良率報告" % lot.lot_id, detail={"file": name})
    db.commit()
    return Response(content=data, media_type=_XLSX, headers={
        "Content-Disposition": "attachment; filename=\"report.xlsx\"; filename*=UTF-8''%s" % quote(name)})
