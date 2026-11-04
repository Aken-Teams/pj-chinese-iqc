"""The ruleset as it stood, so a version can be restored rather than re-read.

Every rule revision already recorded what changed. That is enough to read the
history and not enough to undo it: the import branch records the limits it
wrote and never the ones it replaced, so walking backwards through an import
cannot recover the previous numbers — they were never written down.

This adds the whole ruleset, per revision, after the change. A site with 200
rules costs a few KB a revision, which buys an exact restore with no replay
and no guesswork.

Existing revisions keep a NULL snapshot. They stay readable and cannot be
restored to; the history screen disables the button and says why, which is
honester than reconstructing something approximate and calling it the old
ruleset.

Revision ID: 029
Revises: 028
"""
from alembic import op
import sqlalchemy as sa

revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    from sqlalchemy import inspect
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # `lifespan` runs create_all on startup, so a server booted from this
    # branch may already have the column from the model.
    if "snapshot" not in _columns("rule_revisions"):
        op.add_column("rule_revisions", sa.Column("snapshot", sa.JSON()))


def downgrade() -> None:
    op.drop_column("rule_revisions", "snapshot")
