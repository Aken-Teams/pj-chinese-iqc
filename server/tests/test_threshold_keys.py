"""A site may hold its own thresholds and a gate per vendor and grade.

Migration 021 moved the unique key from (domain) to (domain, vendor_id, level)
so 徐州 could add 捷捷微 特規 ≥ 97% and 祥瑞微 ≥ 95% on top of the site bands.
It tried to drop the old key by the name "domain", but 017 had created it as
`uq_threshold_domain`, and both attempts sat inside a bare except — so the
migration reported success with the old key still in place and saving a gate
came back `1062 Duplicate entry 'PJXZ'`. 028 drops it by inspecting the indexes
instead of guessing the name.

Checked on the model rather than against a live database: the table is built
from the model on a fresh install, and that is the copy that had no unique key
declared at all, which is how the two were able to drift.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models.review import ReviewThreshold  # noqa: E402


def _unique_keys():
    return {c.name: [col.name for col in c.columns]
            for c in ReviewThreshold.__table__.constraints
            if c.__class__.__name__ == 'UniqueConstraint'}


class TestThresholdUniqueness:

    def test_the_key_spans_site_vendor_and_level(self):
        keys = _unique_keys()
        assert keys, "no unique constraint declared on review_thresholds"
        assert any(sorted(cols) == ['domain', 'level', 'vendor_id']
                   for cols in keys.values()), keys

    def test_nothing_is_unique_on_the_site_alone(self):
        """That key allows exactly one row per site, which is one fewer than
        the feature needs."""
        for name, cols in _unique_keys().items():
            assert cols != ['domain'], \
                "%s allows only one threshold row per site" % name

    def test_the_gate_columns_exist(self):
        cols = {c.name for c in ReviewThreshold.__table__.columns}
        assert {'domain', 'vendor_id', 'level'} <= cols
