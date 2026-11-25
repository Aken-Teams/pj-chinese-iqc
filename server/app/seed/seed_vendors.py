from sqlalchemy.orm import Session

from app.models.vendor import Vendor


VENDORS = [
    {"name": "捷捷微", "code": "JJW"},
    {"name": "祥瑞微", "code": "XRW"},
    {"name": "华晶微", "code": "HJM"},
]

def seed_vendors(db: Session) -> None:
    """Starter vendors for a development database. No longer run at startup.

    It carries no templates. The two it used to (`JJW Standard`, `XRW
    Standard`) had no 廠區 and no sample file, and because this ran on every
    start they came back whenever someone deleted them.
    """
    for v in VENDORS:
        existing = db.query(Vendor).filter(Vendor.code == v["code"]).first()
        if not existing:
            db.add(Vendor(**v))
    db.commit()
