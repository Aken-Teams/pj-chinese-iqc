"""Two things the system could not answer: who changed this, and what was it judged against.

無錫 kept a template built for 徐州's files and nobody could tell when it had
been set up or by whom; a lot's verdict could be recomputed any number of times
and only the newest survived. Both are the same gap — writes left no trace.

`audit_logs` records every write across the system: uploads, reviews,
confirmations, rule and spec edits, threshold changes, template changes,
deletions. One row per action, with the acting user and site stamped on it, so
a question like "which plant uploaded this and why did it fail" is a query
rather than an archaeology exercise.

`lot_judgements` keeps every verdict a lot has ever had, each stamped with the
rule revision in force at the time. Re-judging a lot after widening a limit is
legitimate — what was missing is that the V1 verdict disappeared when the V2
one was written, so the change looked like it had never happened. Now both are
on record and the UI can say which ruleset produced which.

Revision ID: 022
Revises: 021
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def _existing() -> set:
    """Tables already present.

    `lifespan` calls `Base.metadata.create_all` on startup, so a server booted
    from this branch before the migration ran has already built these from the
    models. The migration still has to run — it is what moves alembic_version —
    but it must not try to build what is already there, or every such machine
    fails on upgrade with "table already exists".
    """
    from sqlalchemy import inspect
    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _existing()

    if "audit_logs" not in have:
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("at", sa.DateTime, server_default=sa.func.now(), index=True),
            sa.Column("user_id", sa.Integer, index=True),
            # The name is copied, not joined: an account can be renamed or
            # removed and the log still has to say who did it.
            sa.Column("user_name", sa.String(100)),
            # The site the *record* belongs to, which is the site of the thing
            # touched — not the actor's. An admin editing 無錫's rules files
            # under 無錫, so 無錫 can see it happened to them.
            sa.Column("domain", sa.String(20), index=True),
            sa.Column("action", sa.String(40), nullable=False, index=True),
            sa.Column("entity", sa.String(30), nullable=False, index=True),
            sa.Column("entity_id", sa.String(80), index=True),
            # One line a person can read without opening `detail`.
            sa.Column("summary", sa.String(500)),
            sa.Column("detail", sa.JSON),
        )
        op.create_index("ix_audit_entity_lookup", "audit_logs",
                        ["entity", "entity_id"])

    if "lot_judgements" not in have:
        op.create_table(
            "lot_judgements",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("lot_id", sa.Integer,
                      sa.ForeignKey("lots.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("at", sa.DateTime, server_default=sa.func.now()),
            sa.Column("judged_by", sa.Integer),
            sa.Column("judged_by_name", sa.String(100)),
            # PASS | WARN | HOLD, or NULL when there was nothing to measure.
            sa.Column("judgement", sa.String(10)),
            sa.Column("judged_yield", mysql.DOUBLE()),
            # The site's rule_revisions.version at the moment of judging. This
            # is the whole point of the table: "V1 said HOLD, V2 says PASS" is
            # a sentence the system can now produce.
            sa.Column("rule_version", sa.Integer),
            sa.Column("pass_min", mysql.DOUBLE()),
            sa.Column("warn_min", mysql.DOUBLE()),
            sa.Column("basis", sa.String(10)),
            # Set when this re-judge withdrew a confirmation, naming what it
            # undid.
            sa.Column("note", sa.String(255)),
        )


def downgrade() -> None:
    op.drop_table("lot_judgements")
    op.drop_index("ix_audit_entity_lookup", table_name="audit_logs")
    op.drop_table("audit_logs")
