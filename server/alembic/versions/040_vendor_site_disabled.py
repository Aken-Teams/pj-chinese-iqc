"""廠商停用（依廠區）.

Deleting a vendor took its specs with it, and was refused once it had lots.
A vendor is now switched off per 廠區 instead: templates, specs and uploaded
lots stay, new uploads from that site are refused, and it can be switched
back on. Delete is kept only for a vendor with no lots and no specs.

Additive only.

Revision ID: 040
Revises: 039
"""
from alembic import op
import sqlalchemy as sa

revision = "040"
down_revision = "039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect
    if "vendor_site_disabled" in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "vendor_site_disabled",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("vendor_id", sa.Integer(), sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("domain", sa.String(20), nullable=False),
        sa.Column("disabled_by", sa.String(50)),
        sa.Column("disabled_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("vendor_id", "domain", name="uq_vendor_site_disabled"),
    )
    op.create_index("ix_vendor_site_disabled_vendor_id", "vendor_site_disabled", ["vendor_id"])


def downgrade() -> None:
    op.drop_index("ix_vendor_site_disabled_vendor_id", table_name="vendor_site_disabled")
    op.drop_table("vendor_site_disabled")
