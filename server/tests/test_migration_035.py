# -*- coding: utf-8 -*-
"""Migration 035 on a database that predates it, and again on one that has it."""

import importlib.util
import os

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

PATH = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions", "035_spec_sources.py")


def _upgrade(engine):
    spec = importlib.util.spec_from_file_location("m035", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()


def _old_db():
    e = create_engine("sqlite://")
    with e.begin() as c:
        c.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, product_code VARCHAR(50), domain VARCHAR(20))"))
        c.execute(text("CREATE TABLE review_rules (id INTEGER PRIMARY KEY, product_id INTEGER, "
                       "param_name VARCHAR(50), q1_lower FLOAT, q1_upper FLOAT)"))
        c.execute(text("INSERT INTO products VALUES (1, 'A033A', 'PJXZ')"))
        c.execute(text("INSERT INTO review_rules VALUES (1, 1, 'VTH', 1.0, 2.0)"))
    return e


def test_adds_columns_and_tables_and_keeps_rows():
    e = _old_db()
    _upgrade(e)
    i = inspect(e)
    assert {"product_groups", "erp_bom_items"} <= set(i.get_table_names())
    assert "wafer_part_no" in {c["name"] for c in i.get_columns("products")}
    assert {"group_id", "scale"} <= {c["name"] for c in i.get_columns("review_rules")}
    with e.connect() as c:
        row = c.execute(text("SELECT param_name, q1_lower, group_id, scale FROM review_rules")).one()
    assert tuple(row) == ("VTH", 1.0, None, None)   # existing rule untouched


def test_running_twice_is_harmless():
    e = _old_db()
    _upgrade(e)
    _upgrade(e)
