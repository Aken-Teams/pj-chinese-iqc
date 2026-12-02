"""Let a template read several worksheets as one block.

广闳 (無錫, 2026-12) writes passing dies to DUT_DATA_PASS and failing dies to
DUT_DATA_FAIL. A template reads one sheet, so every failing die was dropped and
the yield over-stated. `merge_sheets` appends every sheet whose header row
matches. Existing templates get False and read exactly as before.

Revision ID: 032
Revises: 031
"""
from alembic import op
import sqlalchemy as sa

revision = "032"
down_revision = "031"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # create_all on startup never adds a column to an existing table.
    if "merge_sheets" not in _columns("vendor_formats"):
        op.add_column("vendor_formats", sa.Column(
            "merge_sheets", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("vendor_formats", "merge_sheets")
