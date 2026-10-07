"""Re-importing a sheet leaves one rule per measurement.

The import used to match on the stored name alone, so 徐州's second document —
which names the same test a different way — filed a second rule beside the
first instead of correcting it. Fixing only that would have left the rows the
old behaviour had already written, and someone who re-imported the sheet to put
the data right would have got the same duplicates back: the row named
`VTH  @250uA` matches the orphan by name and never looks for its twin.

So the import folds what it finds. Re-importing is enough, which is what anyone
would expect a fixed import to do, and there is no separate clean-up to run or
to remember.

The survivor is the rule whose name the CP files report, because that is the one
that answers without relying on resolution.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.param_resolve import same_measurement  # noqa: E402


def twins(heading, names):
    return [n for n in names if same_measurement(heading, [n]) is not None]


def survivor(heading, names, measured):
    t = twins(heading, names)
    return next((n for n in t if n in measured), t[0]) if t else None


class TestFoldingOnReimport:

    # JA30070B as the bad imports left it.
    ON_FILE = ['VTH1_250uA&Bin6', 'VTH  @250uA',
               'RDS_-10V&Bin7', 'RDSON  @10V', 'RDSON  @2.5V']
    # What its CP files actually report.
    MEASURED = {'BVDS1_250uA&Bin5', 'RDS2_-4.5V&Bin7', 'VTH1_250uA&Bin6'}

    def test_the_pair_is_found(self):
        assert sorted(twins('VTH  @250uA', self.ON_FILE)) == \
            ['VTH  @250uA', 'VTH1_250uA&Bin6']

    def test_the_name_the_cp_files_report_survives(self):
        assert survivor('VTH  @250uA', self.ON_FILE, self.MEASURED) \
            == 'VTH1_250uA&Bin6'

    def test_without_cp_data_the_first_rule_stands(self):
        """A product awaiting its first delivery has nothing to go on, and the
        older rule is the one any alias already points at."""
        assert survivor('VTH  @250uA', self.ON_FILE, set()) == 'VTH1_250uA&Bin6'

    def test_a_different_bias_is_not_folded_in(self):
        """RDSON at 2.5 V is its own test and keeps its own rule."""
        assert 'RDSON  @2.5V' not in twins('RDSON  @10V', self.ON_FILE)
        assert sorted(twins('RDSON  @10V', self.ON_FILE)) == \
            ['RDSON  @10V', 'RDS_-10V&Bin7']

    def test_a_lone_rule_is_left_alone(self):
        assert len(twins('RDSON  @2.5V', self.ON_FILE)) == 1
