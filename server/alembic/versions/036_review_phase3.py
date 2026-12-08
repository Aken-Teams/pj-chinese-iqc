"""Upload and review for 三廠整合 phase 3.

- review_results.p05 / p95: 5% and 95% percentiles of a parameter on a wafer
  (強茂's CP ELEC Summary: 5%_Tile, 95%_Tile).
- products.total_die / edge_bins / accept_yield: 強茂's VBA settings
  "CP 總Die數", "Edge Die Bin_1..6" and "晶片允收良率". CP Yield is
  good dies / (total_die - dies in an edge bin). Null keeps today's yields.
- wafers.edge_die: how many dies fell in an edge bin at the last review.
- review_group_results: 內規 / QC yields per 成品群組 per wafer; param_name
  null is the group's combined (every parameter passes) yield.
- lots.version / replaced_by: a re-upload that keeps the old lot files the new
  data as the next version; the old lot points at its replacement.

Additive only: new nullable columns and one new table.

Revision ID: 036
Revises: 035
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None


def _inspector():
    from sqlalchemy import inspect
    return inspect(op.get_bind())


def _columns(table):
    return {c["name"] for c in _inspector().get_columns(table)}


def _double():
    return sa.Float().with_variant(mysql.DOUBLE(), "mysql")


def _add(table, column):
    if column.name not in _columns(table):
        op.add_column(table, column)


def upgrade() -> None:
    _add("review_results", sa.Column("p05", _double(), nullable=True))
    _add("review_results", sa.Column("p95", _double(), nullable=True))
    _add("products", sa.Column("total_die", sa.Integer(), nullable=True))
    _add("products", sa.Column("edge_bins", sa.String(60), nullable=True))
    _add("products", sa.Column("accept_yield", _double(), nullable=True))
    _add("wafers", sa.Column("edge_die", sa.Integer(), nullable=True))
    _add("lots", sa.Column("version", sa.Integer(), nullable=True))
    _add("lots", sa.Column("replaced_by", sa.Integer(), nullable=True))

    if "review_group_results" not in set(_inspector().get_table_names()):
        op.create_table(
            "review_group_results",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("wafer_id", sa.Integer(),
                      sa.ForeignKey("wafers.id", ondelete="CASCADE"), nullable=False),
            sa.Column("group_id", sa.Integer(),
                      sa.ForeignKey("product_groups.id", ondelete="CASCADE"), nullable=False),
            sa.Column("param_name", sa.String(50), nullable=True),
            sa.Column("q2_yield", sa.Numeric(6, 4), nullable=True),
            sa.Column("q3_yield", sa.Numeric(6, 4), nullable=True),
        )
        op.create_index("ix_review_group_results_wafer_id", "review_group_results", ["wafer_id"])
        op.create_index("ix_review_group_results_group_id", "review_group_results", ["group_id"])


def downgrade() -> None:
    op.drop_table("review_group_results")
    for table, col in (("lots", "replaced_by"), ("lots", "version"), ("wafers", "edge_die"),
                       ("products", "accept_yield"), ("products", "edge_bins"),
                       ("products", "total_die"), ("review_results", "p95"),
                       ("review_results", "p05")):
        op.drop_column(table, col)
