"""Per-vendor acceptance bars on a specific yield level.

徐州 asked for one on 特規 (CP coding test-MBU3.pptx p4):

    JJW 特规良率 ＞ 97% 判定接收
    XRW 特规良率 ＞ 95% 判定接收

This is not the site judgement with different numbers — it is an extra gate on
top of it, on a different measurement, and it differs by vendor. So the
thresholds table grows the two dimensions it was missing:

    domain  vendor  level   meaning
    PJXZ    NULL    NULL    the site's own PASS/WARN/HOLD bands (as before)
    PJXZ    JJW     q3      and 捷捷微's lots must also clear 97% on 特規
    PJXZ    XRW     q3      and 祥瑞微's must clear 95%

A lot is judged on the site row and then on every gate that applies to it,
keeping the worst verdict. A gate whose level has no limits set for the product
yields nothing to measure and is skipped — it must not hold a lot for a grade
nobody configured.

The unique key moves from (domain) to (domain, vendor_id, level). MySQL counts
NULLs as distinct, so this no longer prevents two site rows for one domain on
its own; the PUT endpoint looks a row up before writing, which does.

Revision ID: 021
Revises: 020
"""
from alembic import op
import sqlalchemy as sa

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("review_thresholds", sa.Column("vendor_id", sa.Integer, nullable=True))
    # "q1" / "q2" / "q3"; NULL marks the site's own row, judged on `basis`.
    op.add_column("review_thresholds", sa.Column("level", sa.String(4), nullable=True))
    op.create_foreign_key(
        "fk_review_thresholds_vendor", "review_thresholds", "vendors",
        ["vendor_id"], ["id"],
    )

    # The old key allowed exactly one row per site, which a per-vendor gate
    # cannot live under.
    try:
        op.drop_constraint("domain", "review_thresholds", type_="unique")
    except Exception:
        # Named differently depending on how the table was created.
        try:
            op.drop_index("domain", table_name="review_thresholds")
        except Exception:
            pass

    op.create_unique_constraint(
        "uq_threshold_domain_vendor_level", "review_thresholds",
        ["domain", "vendor_id", "level"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_threshold_domain_vendor_level", "review_thresholds", type_="unique")
    op.drop_constraint("fk_review_thresholds_vendor", "review_thresholds", type_="foreignkey")
    op.drop_column("review_thresholds", "level")
    op.drop_column("review_thresholds", "vendor_id")
    op.create_unique_constraint("domain", "review_thresholds", ["domain"])
