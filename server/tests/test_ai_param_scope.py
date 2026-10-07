"""Anomaly detection is shown only the parameters something can be said about.

芯世微's file lists its test time as item 19, SOT_SOT, with no limits on either
side. It reached the model like any electrical reading, and the model reported
it three times over — 高變異性, 失控點, 良率異常 — on a parameter where 0.63
seconds and 97.32 seconds are both perfectly ordinary, suggesting a probe mark
or a die defect for what is really one slow part.

The filter is on limits, not on names or units: a switching time is a real
electrical parameter and is measured in seconds too, so "looks like a time"
would have thrown it away. And a parameter rejoins the analysis the day someone
writes limits for it, with nothing to maintain.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.routers.ai import keep_judgeable  # noqa: E402

XSW = ['2 CONT', '3 VFBC2', '4 VFBC', '5 ICBO', '6 ICBO', '7 ICBO',
       '8 BVCBO', '19 SOT_SOT']


class TestOnlyParametersWithLimits:

    def test_a_column_with_no_limits_is_dropped(self):
        judgeable = set(XSW) - {'19 SOT_SOT'}
        assert '19 SOT_SOT' not in keep_judgeable(XSW, judgeable)

    def test_everything_else_survives(self):
        judgeable = set(XSW) - {'19 SOT_SOT'}
        assert sorted(keep_judgeable(XSW, judgeable)) == sorted(judgeable)

    def test_limits_from_a_site_rule_count_too(self):
        """The limits need not come from the file. 徐州 writing a rule for
        SOT_SOT puts it back in, without anyone touching this code."""
        assert '19 SOT_SOT' in keep_judgeable(XSW, set(XSW))

    def test_a_lot_with_no_limits_at_all_keeps_everything(self):
        """Otherwise the model is handed an empty page and its silence reads
        as "nothing wrong with this lot"."""
        assert keep_judgeable(XSW, set()) == XSW
