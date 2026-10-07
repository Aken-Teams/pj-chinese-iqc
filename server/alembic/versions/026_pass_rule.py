"""How a tester says a die passed, when it does not say "bin 1".

Three 徐州 vendors arrived whose files carry no bin 1 at all:

    捷芯微   bin is a tester code — 2049, 2305, 258 — and pass/fail is the
            P / F prefix on the serial column. 820 P and 68 F, matching the
            file's own header exactly.
    金氏芯   has a PASSFG column reading True / False, and its real bin lives
            in SOFT_BIN.
    芯世微   same tester family as 捷芯微.

Counting bin 1 gives those files a yield of 0% and holds every lot. The system
means one thing by bin 1 — "this die is good" — and everything downstream reads
it that way, so rather than teach each of those places a second rule, the parser
normalises: a die the rule calls passing is stored as bin 1, and a failing one
keeps the vendor's own code so fail analysis still has it.

Null pass_rule means bin 1, which is what every existing template wants.

Revision ID: 026
Revises: 025
"""
from alembic import op
import sqlalchemy as sa

revision = "026"
down_revision = "025"
branch_labels = None
depends_on = None


def _columns() -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns("vendor_formats")}


def upgrade() -> None:
    have = _columns()
    if "pass_rule" not in have:
        # "bin1" (or null) | "prefix" | "equals"
        op.add_column("vendor_formats", sa.Column("pass_rule", sa.String(10)))
    if "pass_col" not in have:
        # Which column the rule reads. Not necessarily the bin column.
        op.add_column("vendor_formats", sa.Column("pass_col", sa.Integer))
    if "pass_value" not in have:
        # The prefix to look for, or the value to equal. Case-insensitive.
        op.add_column("vendor_formats", sa.Column("pass_value", sa.String(40)))


def downgrade() -> None:
    op.drop_column("vendor_formats", "pass_value")
    op.drop_column("vendor_formats", "pass_col")
    op.drop_column("vendor_formats", "pass_rule")
