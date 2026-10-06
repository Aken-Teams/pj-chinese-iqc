"""The third name a product goes by.

徐州 identify one part three ways and every file uses a different one:

    PJA3401A_R1_005A1   封裝型號   their own code, column A of the control standard
    J006A               Product ID  what the CP files report — what we key on
    JMT3401AJ           對外型號   the vendor's datasheet model number

Migration 020 recorded the third. This records the first, because that is the
one 徐州's 電性管控表 is keyed on: the sheet they actually maintain carries
強茂型號 and nothing else the system can resolve, so without this a customer
uploading their own working file gets every row rejected and has to hand-build
a translation — which is exactly the manual step they expect a system to remove.

Populated by importing the control standard, which carries all three on one row.

Revision ID: 024
Revises: 023
"""
from alembic import op
import sqlalchemy as sa

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # `lifespan` runs create_all on startup, so a server booted from this
    # branch may already have the column from the model.
    if "package_code" not in _columns("products"):
        op.add_column("products", sa.Column("package_code", sa.String(100)))
        op.create_index("ix_products_package_code", "products", ["package_code"])


def downgrade() -> None:
    op.drop_index("ix_products_package_code", table_name="products")
    op.drop_column("products", "package_code")
