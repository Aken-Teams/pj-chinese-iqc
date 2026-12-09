# -*- coding: utf-8 -*-
"""Two vendors on the same tester: choosing one is not a mistake.

禾纳 and 新洁能 both ship the TXT of the same tester, so 新洁能's template reads
a 禾纳 file just as well. The upload warned "this looks like 新洁能, switch?"
on every 禾纳 file. A chosen vendor that reads the file as completely as the
detected one is trusted; one that reads it worse still gets the warning.
"""
from app.routers.upload import _reads_as_well


def _pv(params, wafers=1, lot="SPC011UC", rows=300):
    return {"paramNames": params, "wafersDetected": wafers, "lotId": lot, "dataRows": rows}


def test_an_equal_reading_keeps_the_choice():
    assert _reads_as_well(_pv(["VTH", "BVDSS"]), _pv(["VTH", "BVDSS"], rows=301))


def test_a_poorer_reading_still_warns():
    assert not _reads_as_well(_pv(["VTH"]), _pv(["VTH", "BVDSS"]))
    assert not _reads_as_well(_pv(["VTH", "BVDSS"], lot=None), _pv(["VTH", "BVDSS"]))
    assert not _reads_as_well(_pv([], wafers=0), _pv(["VTH"]))
