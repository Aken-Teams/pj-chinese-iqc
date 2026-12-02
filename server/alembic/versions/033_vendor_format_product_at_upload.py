"""Let a template take the 型號 at upload instead of from the file.

广闳 (無錫, 2026-12) names lot and wafer in its files and the product nowhere;
無錫 reads it off the shipping list and now chooses it when uploading. Marking
the template so lets the wizard call it complete (it showed 「未設定」 forever)
and makes an upload through it name a product. Existing templates get False.

Revision ID: 033
Revises: 032
"""
from alembic import op
import sqlalchemy as sa

revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # create_all on startup never adds a column to an existing table.
    if "product_at_upload" not in _columns("vendor_formats"):
        op.add_column("vendor_formats", sa.Column(
            "product_at_upload", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("vendor_formats", "product_at_upload")
