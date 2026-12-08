"""PJ Type 測規庫 for 三廠整合 phase 7.

- pj_type_specs: one row per PJ Type 測規 PDF section (a dual part has an
  N-MOS and a P-MOS section): document number (the S. NO the ERP 用料表
  cites), revision, PJ Type, package, and the tests with every station's
  limits (JSON). A new revision is a new row; the old one stays.
- products.package_impedance: 封裝阻抗 per PJ Type (mΩ, JSON), subtracted
  from the RDS limits when a finished product's spec becomes a chip rule.

Additive only.

Revision ID: 038
Revises: 037
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "038"
down_revision = "037"
branch_labels = None
depends_on = None


def _inspector():
    from sqlalchemy import inspect
    return inspect(op.get_bind())


def _text():
    return sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    if "pj_type_specs" not in set(_inspector().get_table_names()):
        op.create_table(
            "pj_type_specs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("domain", sa.String(20)),
            sa.Column("doc_no", sa.String(40), nullable=False),
            sa.Column("revision", sa.String(10)),
            sa.Column("pj_type", sa.String(100)),
            sa.Column("family", sa.String(60)),
            sa.Column("package", sa.String(40)),
            sa.Column("section", sa.String(10), nullable=False, server_default=""),
            sa.Column("items", _text()),
            sa.Column("file_name", sa.String(255)),
            sa.Column("uploaded_by", sa.Integer()),
            sa.Column("uploaded_at", sa.DateTime(), server_default=sa.func.now()),
        )
        op.create_index("ix_pj_type_specs_doc_no", "pj_type_specs", ["doc_no"])
        op.create_index("ix_pj_type_specs_domain", "pj_type_specs", ["domain"])
    if "package_impedance" not in {c["name"] for c in _inspector().get_columns("products")}:
        op.add_column("products", sa.Column("package_impedance", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "package_impedance")
    op.drop_table("pj_type_specs")
