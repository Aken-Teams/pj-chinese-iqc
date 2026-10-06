"""A way to end every session at once, for deploys.

無錫 kept operating under the shared ADMIN account months after being asked to
use their own AD logins. Changing the password did nothing: tokens carry no
expiry, so a browser that logged in once stayed logged in indefinitely — and
every upload they made landed under the admin's site rather than 無錫's, which
is why their files "did not match" and why 徐州's data kept appearing as theirs.

`app_settings` is a small key/value store; `auth_epoch` is the first key. Every
token is stamped with the epoch in force when it was issued, and a token whose
stamp is older is refused. Bumping the value on deploy therefore returns
everyone to the login screen, where they have to say who they are.

Revision ID: 023
Revises: 022
"""
from alembic import op
import sqlalchemy as sa

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def _existing() -> set:
    """Tables already present.

    `lifespan` calls `Base.metadata.create_all` on startup, so a server booted
    from this branch before the migration ran has already built these from the
    models. The migration still has to run — it is what moves alembic_version —
    but it must not try to build what is there, or every such machine fails on
    upgrade with "table already exists".
    """
    from sqlalchemy import inspect
    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "app_settings" not in _existing():
        op.create_table(
            "app_settings",
            sa.Column("key", sa.String(60), primary_key=True),
            sa.Column("value", sa.String(255)),
            sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
            sa.Column("updated_by", sa.Integer),
            sa.Column("note", sa.String(255)),
        )
    # Seeded at 1 rather than left empty: an absent row would have to mean
    # "accept anything", and the first deploy after this migration is exactly
    # when the stale ADMIN sessions need ending.
    #
    # IGNORE because the table may already exist from `create_all` with the row
    # written by a previous attempt; seeding twice must not fail the upgrade.
    op.execute("INSERT IGNORE INTO app_settings (`key`, value, note) "
               "VALUES ('auth_epoch', '1', '初始值')")


def downgrade() -> None:
    op.drop_table("app_settings")
