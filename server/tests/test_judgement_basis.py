"""Which grade a site's verdict is read at.

無錫 accept on CP. 徐州 accept on 特規 — that is the grade their incoming
inspection actually signs off against, and judging their lots on CP meant 特規
could only ever be bolted on as an extra bar: a lot reading 100% on CP and 57%
on 特規 came back "異常 · 100.00%", stating the verdict next to the one figure
that contradicts it.

The column existed from the start and was "q1" everywhere with no way to change
it. It is a setting now. The fallback is the part worth pinning: a product with
no limits at the chosen grade has nothing to read there, and a lot with no
verdict at all would be worse than one judged on CP and labelled as such.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.judgement import classify  # noqa: E402


def resolve(basis: str, readings: dict) -> tuple:
    """The grade actually used and the figure read, mirroring judge_lot."""
    value = readings.get(basis)
    if value is None and basis != 'q1':
        return 'q1', readings.get('q1')
    return basis, value


class TestTheSiteChoosesTheGrade:

    XRW = {'q1': 1.0, 'q2': 0.9387, 'q3': 0.5692}     # 祥瑞微 AQB400
    A061A = {'q1': 0.9973, 'q2': None, 'q3': None}    # 捷捷微, no site rules

    def test_wuxi_reads_cp(self):
        used, value = resolve('q1', self.XRW)
        assert (used, value) == ('q1', 1.0)
        assert classify(value, 0.9, 0.8) == 'PASS'

    def test_xuzhou_reads_special_grade(self):
        """The same lot, the same data — 特規 is what holds it."""
        used, value = resolve('q3', self.XRW)
        assert (used, value) == ('q3', 0.5692)
        assert classify(value, 0.9, 0.8) == 'HOLD'

    def test_a_product_without_that_grade_falls_back_to_cp(self):
        used, value = resolve('q3', self.A061A)
        assert used == 'q1' and value == 0.9973
        assert classify(value, 0.9, 0.8) == 'PASS'

    def test_cp_itself_never_falls_back(self):
        """Q1 reads the bin yield where it has no limits, so it always has a
        figure; there is nowhere for it to fall back to and no need."""
        used, value = resolve('q1', self.A061A)
        assert (used, value) == ('q1', 0.9973)
