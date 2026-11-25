# -*- coding: utf-8 -*-
"""What the backend writes when it starts.

Startup used to seed vendors and two templates, recreating any that were
missing by name. Deleting or renaming `XRW Standard` therefore never stuck:
the next restart put it back with no 廠區, where 徐州 saw a template they
could neither correct nor remove.

Startup now bootstraps the admin account and nothing else.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main
import app.models  # noqa: F401
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat
from app.seed.seed_vendors import seed_vendors


@pytest.fixture
def startup_db(monkeypatch, tmp_path):
    """Point the app's lifespan at an empty in-memory database."""
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", Session)
    monkeypatch.setattr(main.settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    return Session


def _start(app):
    async def run():
        async with main.lifespan(app):
            pass
    asyncio.run(run())


def test_startup_creates_no_vendors_or_templates(startup_db):
    _start(main.app)

    db = startup_db()
    assert db.query(Vendor).count() == 0
    assert db.query(VendorFormat).count() == 0


def test_a_deleted_template_stays_deleted_across_a_restart(startup_db):
    _start(main.app)
    db = startup_db()
    v = Vendor(code="XRW", name="祥瑞微")
    db.add(v)
    db.flush()
    fmt = VendorFormat(vendor_id=v.id, format_name="XRW Standard",
                       header_row=1, data_start_row=2, lower_limit_row=1,
                       upper_limit_row=1, electrical_start_col=4, bin_col=2)
    db.add(fmt)
    db.commit()
    db.delete(fmt)
    db.commit()

    _start(main.app)   # the restart

    assert startup_db().query(VendorFormat).count() == 0


def test_startup_still_bootstraps_the_admin_account(startup_db):
    """Without it a fresh install has nobody who can log in."""
    _start(main.app)

    assert startup_db().query(User).filter(User.employee_id == "admin").count() == 1


def test_the_development_seed_carries_no_templates(startup_db):
    """It is still run by hand (verify_db_e2e.py). Templates it made had no
    廠區, so it makes none."""
    db = startup_db()
    main.Base.metadata.create_all(bind=db.get_bind())

    seed_vendors(db)

    assert db.query(Vendor).count() > 0
    assert db.query(VendorFormat).count() == 0
