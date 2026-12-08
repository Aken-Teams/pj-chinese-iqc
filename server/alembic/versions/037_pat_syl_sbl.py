"""PAT / SYL / SBL for 三廠整合 phase 4.

- pat_settings: per site - on/off, when to recalculate (lots, wafers) and the
  sigma multipliers (PAT 6, SYL/SBL 4, 強茂's VBA). 岡山 (PANJIT) starts on;
  every other site off, so nothing changes for them.
- pat_versions: one row per calculation for a 型號: the lots it used, the PAT
  limits per test, SYL and SBL per category. Never updated, only added to.
- lots.pat_result: the lot judged against the latest version (JSON).

Additive only.

Revision ID: 037
Revises: 036
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None


def _inspector():
    from sqlalchemy import inspect
    return inspect(op.get_bind())


def _double():
    return sa.Float().with_variant(mysql.DOUBLE(), "mysql")


def _text():
    return sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    tables = set(_inspector().get_table_names())
    if "pat_settings" not in tables:
        op.create_table(
            "pat_settings",
            sa.Column("domain", sa.String(20), primary_key=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("min_lots", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("min_wafers", sa.Integer(), nullable=False, server_default="240"),
            sa.Column("pat_sigma", _double(), nullable=False, server_default="6"),
            sa.Column("limit_sigma", _double(), nullable=False, server_default="4"),
            sa.Column("updated_by", sa.Integer()),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        )
        op.execute("INSERT INTO pat_settings (domain, enabled, min_lots, min_wafers, pat_sigma, "
                   "limit_sigma) VALUES ('PANJIT', 1, 10, 240, 6, 4)")
    if "pat_versions" not in tables:
        op.create_table(
            "pat_versions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("product_id", sa.Integer(),
                      sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("calculated_at", sa.DateTime(), server_default=sa.func.now()),
            sa.Column("trigger", sa.String(10)),              # auto | manual
            sa.Column("lot_ids", sa.Text()),                  # JSON list
            sa.Column("lots", sa.Integer()),
            sa.Column("wafers", sa.Integer()),
            sa.Column("limits", _text()),                     # JSON {param: {...}}
            sa.Column("syl", _double()),
            sa.Column("sbl", sa.Text()),                      # JSON {category: fraction}
            sa.Column("settings", sa.Text()),                 # JSON, what it was computed with
            sa.Column("created_by", sa.Integer()),
        )
        op.create_index("ix_pat_versions_product_id", "pat_versions", ["product_id"])
    if "pat_result" not in {c["name"] for c in _inspector().get_columns("lots")}:
        op.add_column("lots", sa.Column("pat_result", _text(), nullable=True))


def downgrade() -> None:
    op.drop_column("lots", "pat_result")
    op.drop_table("pat_versions")
    op.drop_table("pat_settings")
