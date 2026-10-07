"""A later spec sheet corrects the limits on file instead of filing new ones.

徐州 keep one measurement under two names. The control standard writes the test
name the CP files report — VTH1_250uA&Bin6 — and the handling note writes the
datasheet heading, VTH  @250uA. Import matched on the stored name, found
nothing, and added a second rule. Seven products ended up holding both: the
test-named one answering because the CP files report that name, and the
heading-named one, carrying the newer limits, inert. Importing the later
document five times moved 77 rules to 79 and changed no limit at all.

What identifies a test across the two spellings is its family and bias. That
also keeps apart the ones that merely look alike — RDSON @2.5V and RDSON @4.5V
are different tests at different gate voltages and merging them would move a
limit onto the wrong measurement.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.param_resolve import same_measurement  # noqa: E402

# What JA30070B holds, as the control standard named them.
ON_FILE = ['VTH1_250uA&Bin6', 'BVDS1_250uA&Bin5',
           'RDS_-10V&Bin7', 'RDS_-4.5V&Bin7']


class TestTheLaterSheetFindsTheRuleAlreadyThere:

    def test_a_heading_finds_its_test(self):
        assert same_measurement('VTH  @250uA', ON_FILE) == 'VTH1_250uA&Bin6'
        assert same_measurement('BVDSS @250uA', ON_FILE) == 'BVDS1_250uA&Bin5'

    def test_the_bias_has_to_agree(self):
        """RDSON at 10 V and at 4.5 V are two tests, not two names."""
        assert same_measurement('RDSON  @10V', ON_FILE) == 'RDS_-10V&Bin7'
        assert same_measurement('RDSON  @4.5V', ON_FILE) == 'RDS_-4.5V&Bin7'

    def test_an_unmeasured_bias_matches_nothing(self):
        """2.5 V is on the handling note and not in the standard, so it is a
        new rule — not a reason to overwrite the 10 V one."""
        assert same_measurement('RDSON  @2.5V', ON_FILE) is None

    def test_a_different_family_never_matches(self):
        assert same_measurement('VTH  @250uA', ['BVDS1_250uA&Bin5']) is None

    def test_an_exact_name_is_itself(self):
        assert same_measurement('VTH1_250uA&Bin6', ON_FILE) == 'VTH1_250uA&Bin6'

    def test_two_candidates_is_a_question_not_a_guess(self):
        """Both carry the same family and bias, so which one the limit was for
        is something only the person who wrote the sheet knows."""
        assert same_measurement(
            'VTH  @250uA', ['VTH1_250uA&Bin6', 'VTH2_250uA&Bin6']) is None

    def test_a_name_with_no_family_is_left_alone(self):
        assert same_measurement('SOT_SOT', ON_FILE) is None
