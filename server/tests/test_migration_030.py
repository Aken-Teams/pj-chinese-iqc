# -*- coding: utf-8 -*-
"""Migration 030: a table for every package code, seeded with the one each
product already carries.

Run for real against SQLite through Alembic's operations, both ways the
production database can meet it: without the table, and with the table
already made by create_all on a server booted from this branch.
"""

import importlib.util
import os

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401
from app.database import Base

PATH = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions",
                    "030_product_package_codes.py")


def _migration():
    spec = importlib.util.spec_from_file_location("m030", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _upgrade(engine):
    mod = _migration()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()


@pytest.fixture
def engine():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with e.begin() as c:
        c.execute(text("INSERT INTO products (id, product_code, package_code, domain) VALUES "
                       "(1, 'J007A', 'PJA3405_R1_005A1', 'PJXZ'), "
                       "(2, 'A033A', NULL, 'PJXZ'), "
                       "(3, 'J006A', '', 'PJXZ')"))
    return e


def _rows(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT product_id, package_code FROM product_package_codes "
                              "ORDER BY product_id")).fetchall()


def test_it_creates_the_table_when_missing(engine):
    with engine.begin() as c:
        c.execute(text("DROP TABLE product_package_codes"))

    _upgrade(engine)

    assert "product_package_codes" in inspect(engine).get_table_names()
    assert [tuple(r) for r in _rows(engine)] == [(1, "PJA3405_R1_005A1")]


def test_it_seeds_from_the_existing_column_and_skips_blanks(engine):
    """The table create_all already made: only the backfill runs."""
    _upgrade(engine)

    assert [tuple(r) for r in _rows(engine)] == [(1, "PJA3405_R1_005A1")]


def test_running_it_twice_adds_nothing(engine):
    _upgrade(engine)
    _upgrade(engine)

    assert len(_rows(engine)) == 1
