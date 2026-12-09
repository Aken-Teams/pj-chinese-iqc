"""成品群組自己的允收良率.

岡山 writes one VBA per finished product (PJ Type); several finished products
use the same chip, and each has its own 允收良率 (85% / 90% / 95%). The rules
of each finished product already live in a product_groups row; its
acceptance yield now does too. Empty means the chip's own (products.accept_yield).

Additive only.

Revision ID: 039
Revises: 038
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "039"
down_revision = "038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("product_groups")}
    if "accept_yield" not in cols:
        op.add_column("product_groups",
                      sa.Column("accept_yield", sa.Float().with_variant(mysql.DOUBLE(), "mysql")))


def downgrade() -> None:
    op.drop_column("product_groups", "accept_yield")
