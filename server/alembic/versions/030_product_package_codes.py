"""Every 封裝型號 a product is sold under, not just the first.

Migration 024 gave products one `package_code`. One chip is packaged several
ways — in 徐州's control standard, 6 of 15 Product IDs carry two or three
package codes (J007A: PJA3405 / PJA3407 / PJA3407E), all with the same limits —
and import kept whichever came first. A sheet keyed on one of the others could
not find its chip.

This adds a table for all of them and copies in the one each product already
has. The ones that were dropped were never stored, so they reappear only when
a sheet that names them is imported again.

Revision ID: 030
Revises: 029
"""
from alembic import op
import sqlalchemy as sa

revision = "030"
down_revision = "029"
branch_labels = None
depends_on = None


def _tables() -> set:
    from sqlalchemy import inspect
    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    # `lifespan` runs create_all on startup, so a server booted from this
    # branch may already have the table from the model.
    if "product_package_codes" not in _tables():
        op.create_table(
            "product_package_codes",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("product_id", sa.Integer,
                      sa.ForeignKey("products.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("package_code", sa.String(100), nullable=False),
            sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
            sa.UniqueConstraint("product_id", "package_code",
                                name="uq_product_package_code"),
        )
        op.create_index("ix_product_package_codes_product_id",
                        "product_package_codes", ["product_id"])
        op.create_index("ix_product_package_codes_package_code",
                        "product_package_codes", ["package_code"])

    # The one name each product already carries. NOT EXISTS so a re-run, or a
    # table create_all already made and something already filled, is a no-op.
    op.execute("""
        INSERT INTO product_package_codes (product_id, package_code)
        SELECT p.id, p.package_code FROM products p
        WHERE p.package_code IS NOT NULL AND p.package_code <> ''
          AND NOT EXISTS (
            SELECT 1 FROM product_package_codes c
            WHERE c.product_id = p.id AND c.package_code = p.package_code)
    """)


def downgrade() -> None:
    op.drop_table("product_package_codes")
