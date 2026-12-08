"""Spec sources for 三廠整合 phase 2.

- products.wafer_part_no: 強茂's WAF chip number (k / pcs folded together).
- product_groups: finished-product groups under one chip, each with own rules.
- review_rules.group_id: which group a rule belongs to (null = the product's
  own rules - every existing rule).
- review_rules.scale: multiply the reading by this before judging (VBA 需乘上數值).
- erp_bom_items: chip -> finished product lines from the ERP 用料表 PJBMR011.

Additive only: new nullable columns and new tables; nothing existing changes.

Revision ID: 035
Revises: 034
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None


def _inspector():
    from sqlalchemy import inspect
    return inspect(op.get_bind())


def _columns(table):
    return {c["name"] for c in _inspector().get_columns(table)}


def _tables():
    return set(_inspector().get_table_names())


def _double():
    return sa.Float().with_variant(mysql.DOUBLE(), "mysql")


def upgrade() -> None:
    tables = _tables()
    if "product_groups" not in tables:
        op.create_table(
            "product_groups",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("product_id", sa.Integer(),
                      sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("pj_types", sa.Text()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        )
        op.create_index("ix_product_groups_product_id", "product_groups", ["product_id"])
    if "erp_bom_items" not in tables:
        op.create_table(
            "erp_bom_items",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("domain", sa.String(20)),
            sa.Column("wafer_part_no", sa.String(30), nullable=False),
            sa.Column("wafer_type", sa.String(100)),
            sa.Column("wafer_vendor", sa.String(100)),
            sa.Column("product_part_no", sa.String(100), nullable=False),
            sa.Column("pj_type", sa.String(100)),
            sa.Column("pj_package", sa.String(100)),
            sa.Column("pj_function", sa.String(100)),
            sa.Column("doc_no", sa.String(100)),
            sa.Column("imported_at", sa.DateTime(), server_default=sa.func.now()),
        )
        for col in ("domain", "wafer_part_no", "wafer_type", "pj_type"):
            op.create_index(f"ix_erp_bom_items_{col}", "erp_bom_items", [col])

    if "wafer_part_no" not in _columns("products"):
        op.add_column("products", sa.Column("wafer_part_no", sa.String(30), nullable=True))
        op.create_index("ix_products_wafer_part_no", "products", ["wafer_part_no"])

    cols = _columns("review_rules")
    if "group_id" not in cols:
        op.add_column("review_rules", sa.Column("group_id", sa.Integer(), nullable=True))
        op.create_index("ix_review_rules_group_id", "review_rules", ["group_id"])
        if op.get_bind().dialect.name != "sqlite":   # SQLite cannot add one afterwards
            op.create_foreign_key("fk_review_rules_group_id", "review_rules", "product_groups",
                                  ["group_id"], ["id"], ondelete="CASCADE")
    if "scale" not in cols:
        op.add_column("review_rules", sa.Column("scale", _double(), nullable=True))


def downgrade() -> None:
    op.drop_constraint("fk_review_rules_group_id", "review_rules", type_="foreignkey")
    op.drop_index("ix_review_rules_group_id", "review_rules")
    op.drop_column("review_rules", "group_id")
    op.drop_column("review_rules", "scale")
    op.drop_index("ix_products_wafer_part_no", "products")
    op.drop_column("products", "wafer_part_no")
    op.drop_table("erp_bom_items")
    op.drop_table("product_groups")
