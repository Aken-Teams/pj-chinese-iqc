"""Let one template serve several 廠區.

岡山, 徐州 and 無錫 share suppliers who send each the same CP file. 徐州
asked that 岡山 use their 新順微 / 晶新微 templates, and 無錫 that all theirs
except 祥瑞微 / 天狼芯 be shared. The owning site stays in
vendor_formats.domain; each row here adds one more site that may use it.

Additive only: a new table, nothing existing changes.

Revision ID: 034
Revises: 033
"""
from alembic import op
import sqlalchemy as sa

revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def _tables() -> set:
    from sqlalchemy import inspect
    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    # Startup create_all may already have made it on a dev machine.
    if "vendor_format_domains" in _tables():
        return
    op.create_table(
        "vendor_format_domains",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("vendor_format_id", sa.Integer(),
                  sa.ForeignKey("vendor_formats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("domain", sa.String(20), nullable=False),
        sa.UniqueConstraint("vendor_format_id", "domain", name="uq_vendor_format_domain"),
    )
    op.create_index("ix_vendor_format_domains_vendor_format_id",
                    "vendor_format_domains", ["vendor_format_id"])
    op.create_index("ix_vendor_format_domains_domain", "vendor_format_domains", ["domain"])


def downgrade() -> None:
    op.drop_table("vendor_format_domains")
