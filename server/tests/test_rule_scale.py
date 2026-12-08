# -*- coding: utf-8 -*-
"""Rule multipliers (VBA 需乘上數值): limits in the 測規's units and sign."""

import pytest

from app.services.review_engine import calculate_wafer_param_review, scaled_limits


def test_negative_scale_swaps_the_ends():
    # P-channel: the file reads -1.5 V, the 測規 says VTH 1.2 ~ 2.5.
    assert scaled_limits(1.2, 2.5, -1) == (-2.5, -1.2)


def test_unit_scale():
    # File in A, 測規 in mA: x1000. 90 mA upper -> 0.09 A.
    lo, hi = scaled_limits(-90, 90, 1000)
    assert lo == pytest.approx(-0.09) and hi == pytest.approx(0.09)


def test_open_ends_stay_open():
    assert scaled_limits(None, 5, -1) == (-5, None)
    assert scaled_limits(None, None, 1000) == (None, None)


def test_yield_on_scaled_limits_matches_scaling_the_readings():
    readings = [-1.1, -1.5, -2.0, -2.6]                  # file, volts, negative
    lo, hi = scaled_limits(1.2, 2.5, -1)
    calc = calculate_wafer_param_review(readings, 4, None, None, lo, hi, None, None)
    by_hand = sum(1 for v in readings if 1.2 <= v * -1 <= 2.5) / 4
    assert calc["q2_yield"] == pytest.approx(by_hand) == pytest.approx(0.5)
