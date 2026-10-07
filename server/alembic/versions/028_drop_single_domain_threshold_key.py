"""Finish what 021 meant to do: one site may hold more than one threshold row.

021 added vendor_id and level so a site could carry per-vendor gates alongside
its own bands, and moved the unique key to (domain, vendor_id, level). It tried
to drop the old single-column key by the name "domain" — but 017 had created it
as `uq_threshold_domain`, so both attempts missed, and both were wrapped in a
bare except. The migration reported success while the old key was still there.

The result only shows up when a second row is written for a site that already
has one, which is exactly what adding a vendor gate does:

    1062 Duplicate entry 'PJXZ' for key 'review_thresholds.uq_threshold_domain'

So 徐州 could not save the gates the feature was built for — 捷捷微 特規 ≥ 97%,
祥瑞微 ≥ 95%. Found by index inspection rather than by name this time, because
guessing the name is how it was missed in the first place, and asserted at the
end so a failure cannot pass silently again.

Revision ID: 028
Revises: 027
"""
from alembic import op
from sqlalchemy import inspect

revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None

TABLE = "review_thresholds"


def _single_domain_unique_keys() -> list:
    """Unique indexes covering `domain` alone — whatever they are called."""
    insp = inspect(op.get_bind())
    return [ix["name"] for ix in insp.get_indexes(TABLE)
            if ix.get("unique") and list(ix.get("column_names") or []) == ["domain"]]


def upgrade() -> None:
    for name in _single_domain_unique_keys():
        op.drop_index(name, table_name=TABLE)
    left = _single_domain_unique_keys()
    assert not left, "still unique on domain alone: %s" % left

    # 021 may equally have failed to create the replacement; make sure it is
    # there rather than assuming the rest of that migration ran.
    insp = inspect(op.get_bind())
    have = {ix["name"] for ix in insp.get_indexes(TABLE)}
    if "uq_threshold_domain_vendor_level" not in have:
        op.create_unique_constraint(
            "uq_threshold_domain_vendor_level", TABLE,
            ["domain", "vendor_id", "level"])


def downgrade() -> None:
    # Not restored: a site with vendor gates already holds several rows, and
    # putting the old key back would fail on real data.
    pass
