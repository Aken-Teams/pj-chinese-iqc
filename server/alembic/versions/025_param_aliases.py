"""What a plant calls a test, against what its tester calls it.

無錫's spec sheet heads its columns by bias — "VTH  @250uA", "RDSON  @4.5V" —
while their CP program reports VTH1, VTH2, VTH3, RDSON1, RDSON2. Nothing can
bridge those: "VTH @250uA" fits all three VTHs equally, and only 無錫 knows
which one the limit is for. Guessing would hang the limit on the wrong test and
still look configured.

徐州 do not have this problem because their test names carry the bias
(RDS1_-10V&Bin7), which the importer matches structurally.

So the answer is asked once and kept. One row per (product, heading): the same
heading means different tests on different products, so this cannot be global.

Revision ID: 025
Revises: 024
"""
from alembic import op
import sqlalchemy as sa

revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None


def _existing() -> set:
    from sqlalchemy import inspect
    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "param_aliases" in _existing():
        return
    op.create_table(
        "param_aliases",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.Integer,
                  sa.ForeignKey("products.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        # The column heading exactly as the plant's sheet writes it.
        sa.Column("sheet_name", sa.String(100), nullable=False),
        # The test the CP files report.
        sa.Column("param_name", sa.String(50), nullable=False),
        sa.Column("created_by", sa.Integer),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("product_id", "sheet_name", name="uq_alias_product_sheet"),
    )


def downgrade() -> None:
    op.drop_table("param_aliases")
