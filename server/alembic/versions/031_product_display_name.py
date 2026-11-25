"""A name for each product that people can change, beside the key they cannot.

徐州 asked to rename 型號 such as "4845" to something an operator recognises.
product_code is what every CP upload looks its product up by, so renaming it
would send the next file of that Product ID to a new product with no rules.
This adds the name to show; product_code is untouched.

Revision ID: 031
Revises: 030
"""
from alembic import op
import sqlalchemy as sa

revision = "031"
down_revision = "030"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # `lifespan` runs create_all on startup, but create_all never adds a column
    # to an existing table, so this is what actually adds it.
    if "display_name" not in _columns("products"):
        op.add_column("products", sa.Column("display_name", sa.String(100)))


def downgrade() -> None:
    op.drop_column("products", "display_name")
