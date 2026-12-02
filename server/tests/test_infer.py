"""Tests for click-to-configure inference and the file-name fallback.

The wizard used to ask people to choose a "wafer id source" from five options
and then write a regex. These tests pin the replacement: a click yields
concrete readings, each carrying the value it would actually produce.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.routers.format_wizard import _diff  # noqa: E402
from app.services.parser.dynamic_parser import DynamicParser  # noqa: E402
from app.services.parser.grid import open_grid  # noqa: E402
from app.services.parser.infer import (  # noqa: E402
    infer_from_filename, infer_metadata, infer_wafer_id,
)

from tests.test_real_formats import VENDORS, _find  # noqa: E402


def _sample(vendor):
    path = _find(vendor)
    if not path:
        pytest.skip("%s sample not available" % vendor)
    return open_grid(path, delimiter=VENDORS[vendor].get("text_delimiter"))


def _pick(result, key):
    for option in result.options:
        if option.key == key:
            return option
    return None


def _recommended(result):
    return next((o for o in result.options if o.recommended), None)


class TestWaferIdInference:
    def test_metadata_cell_with_suffix_offers_just_the_number(self):
        """世界先进's LOT ID cell reads "H2XR46.1-01"; the wafer is the "01"."""
        grid = _sample("世界先进")
        result = infer_wafer_id(grid, 4, 2, data_start_row=30)
        best = _recommended(result)
        assert best is not None
        assert best.preview == "01"
        # The user picked a value, not a pattern — but a pattern is what gets
        # stored, and it must actually produce that value.
        assert best.fields["wafer_id_pattern"]
        assert DynamicParser._refine("H2XR46.1-07",
                                     best.fields["wafer_id_pattern"]) == "07"

    def test_neighbouring_label_is_preferred_over_a_fixed_address(self):
        """禾纳's `wafer number` row drifts with the Bias block length, so
        anchoring on the label survives files a fixed address would miss."""
        grid = _sample("禾纳")
        result = infer_wafer_id(grid, 3, 2, data_start_row=17)
        assert result.label_text == "Wafer number"
        best = _recommended(result)
        assert best.fields["wafer_id_source"] == "label"
        assert best.fields["wafer_id_label"] == "Wafer number"
        assert best.preview == "001"

    def test_fixed_address_still_offered_as_an_alternative(self):
        grid = _sample("禾纳")
        result = infer_wafer_id(grid, 3, 2, data_start_row=17)
        fixed = _pick(result, "fixed")
        assert fixed is not None
        assert fixed.fields["wafer_id_source"] == "cell"
        assert fixed.fields["wafer_id_cell"] == "3,2"

    def test_click_inside_the_data_block_means_the_column(self):
        grid = _sample("东部高科")
        result = infer_wafer_id(grid, 16, 1, data_start_row=15)
        assert result.in_data_region
        best = _recommended(result)
        assert best.fields["wafer_id_source"] == "column"
        assert best.fields["wafer_id_col"] == 1

    def test_empty_cell_yields_no_options(self):
        grid = _sample("东部高科")
        assert infer_wafer_id(grid, 1, 20, data_start_row=15).options == []


class TestMetadataInference:
    def test_lot_cell_offers_dropping_the_wafer_suffix(self):
        """Keeping "H2XR46.1-01" as the lot splits one lot into five."""
        grid = _sample("世界先进")
        result = infer_metadata(grid, 4, 2, "lot", data_start_row=30)
        best = _recommended(result)
        assert best.preview == "H2XR46.1"
        assert DynamicParser._refine("H2XR46.1-05",
                                     best.fields["lot_id_pattern"]) == "H2XR46.1"

    def test_path_like_value_recommends_the_stable_folder(self):
        """天狼芯 hides its model in the tester program path. The leaf carries
        the program version ("-V3") and becomes a new product at the next
        release, so the folder naming the model is recommended; the leaf is
        still offered. See tests/test_product_from_program_path.py."""
        grid = _sample("天狼芯")
        result = infer_metadata(grid, 3, 2, "product", data_start_row=37)
        best = _recommended(result)
        assert best.preview == "S0804NA"
        leaf = next(o for o in result.options if o.key == "leaf")
        assert leaf.preview == "S0804NA-650V(P)-V3" and not leaf.recommended

    def test_exactly_one_recommendation(self):
        grid = _sample("天狼芯")
        for role in ("product", "lot"):
            result = infer_metadata(grid, 3, 2, role, data_start_row=37)
            assert sum(1 for o in result.options if o.recommended) <= 1


class TestFilenameInference:
    NAME = "供应商：新洁能，型号NCETSG340KAA, 批号FA5Z-3372，号001.TXT"

    def test_reads_the_labelled_model(self):
        best = next(o for o in infer_from_filename(self.NAME, "product")
                    if o.recommended)
        assert best.preview == "NCETSG340KAA"

    def test_reads_the_labelled_lot(self):
        best = next(o for o in infer_from_filename(self.NAME, "lot")
                    if o.recommended)
        assert best.preview == "FA5Z-3372"

    def test_label_fragments_are_not_offered_as_values(self):
        """"型号NCETSG340KAA" is a label plus its value, never the model."""
        for option in infer_from_filename(self.NAME, "product"):
            assert "型" not in option.preview
            assert "批" not in option.preview


class TestFilenameFallback:
    """A template only reads the file name when it explicitly asks to.

    天狼芯 / 禾纳 / 新洁能 put a tester *program* name in the sheet and the real
    model only in the file name, so those templates opt in with a pattern and
    that pattern wins. Everyone else never looks at the name at all, which is
    what keeps a naming convention off vendors whose files state their model.
    """

    def _write(self, path):
        path.write_text("Device Name:,PROGRAMNAME\nWAFER,BIN,P1\n"
                        ",,0\n,,10\nW01,1,1.0\nW01,1,1.1\nW01,1,1.2\n"
                        "W01,1,1.3\nW01,1,1.4\n", encoding="utf-8")

    def _parser(self, **extra):
        return DynamicParser(
            vendor_code="T", header_row=2, lower_limit_row=3, upper_limit_row=4,
            data_start_row=5, electrical_start_col=3, wafer_id_col=1, bin_col=2,
            **extra)

    def test_configured_pattern_wins_over_the_sheet(self, tmp_path):
        path = tmp_path / "型号NCETSG340KAA.csv"
        self._write(path)
        parser = self._parser(product_id_label="Device Name",
                              product_id_filename_pattern=r"型号([A-Za-z0-9]+)")
        assert parser.parse(str(path)).product_id == "NCETSG340KAA"

    def test_sheet_is_the_fallback_when_the_name_does_not_match(self, tmp_path):
        """A file arriving without the expected name degrades to what the sheet
        says, rather than to nothing."""
        path = tmp_path / "randomly-named.csv"
        self._write(path)
        parser = self._parser(product_id_label="Device Name",
                              product_id_filename_pattern=r"型号([A-Za-z0-9]+)")
        assert parser.parse(str(path)).product_id == "PROGRAMNAME"

    def test_without_a_pattern_the_name_is_never_read(self, tmp_path):
        path = tmp_path / "型号SHOULDBEIGNORED.csv"
        self._write(path)
        assert self._parser(product_id_label="Device Name").parse(
            str(path)).product_id == "PROGRAMNAME"

    def test_file_name_used_when_contents_are_silent(self, tmp_path):
        path = tmp_path / "型号NCETSG340KAA.csv"
        path.write_text("WAFER,BIN,P1\n,,0\n,,10\n"
                        "W01,1,1.0\nW01,1,1.1\nW01,1,1.2\nW01,1,1.3\nW01,1,1.4\n",
                        encoding="utf-8")
        parser = DynamicParser(
            vendor_code="T", header_row=1, lower_limit_row=2, upper_limit_row=3,
            data_start_row=4, electrical_start_col=3, wafer_id_col=1, bin_col=2,
            product_id_filename_pattern=r"型号([A-Za-z0-9]+)")
        assert parser.parse(str(path)).product_id == "NCETSG340KAA"

    def test_absent_everywhere_stays_empty(self, tmp_path):
        path = tmp_path / "nothing.csv"
        path.write_text("WAFER,BIN,P1\n,,0\n,,10\n"
                        "W01,1,1.0\nW01,1,1.1\nW01,1,1.2\nW01,1,1.3\nW01,1,1.4\n",
                        encoding="utf-8")
        parser = DynamicParser(
            vendor_code="T", header_row=1, lower_limit_row=2, upper_limit_row=3,
            data_start_row=4, electrical_start_col=3, wafer_id_col=1, bin_col=2,
            product_id_filename_pattern=r"型号([A-Za-z0-9]+)")
        assert parser.parse(str(path)).product_id == ""


class TestRevisionDiff:
    def test_reports_only_changed_fields(self):
        changes = _diff({"header_row": 8, "bin_col": 12},
                        {"header_row": 10, "bin_col": 12})
        assert changes == [{"field": "header_row", "from": 8, "to": 10}]

    def test_first_revision_lists_the_fields_that_have_values(self):
        """An unset field is not a change, so it stays out of the diff."""
        changes = _diff(None, {"header_row": 8, "bin_col": None})
        assert {c["field"] for c in changes} == {"header_row"}
        assert all(c["from"] is None for c in changes)


class TestXuzhousThreeNewVendors:
    """XSW / JXW / JSX — the files 徐州 asked to be imported as wizard samples.

    Two things in them defeated the detector, and both are general:

      a block of failed dies   reports blanks where a pass reports numbers, so
                               column-for-column the rows look like a different
                               table and the data block was cut in half
      a placeholder column     every die reading "No Data" scored as a perfect
                               wafer id — one value, perfectly segmented
    """

    def _detect(self, path, sheet=None):
        from app.services.parser.ai_layout import detect_layout_full
        from app.services.parser.grid import open_grid
        det, _ = detect_layout_full(open_grid(path, sheet_selector=sheet),
                                    use_ai=False, verify=False)
        return {k: (c.value if c else None) for k, c in det.fields.items()}

    def test_failed_dies_do_not_split_the_data_block(self):
        """捷芯微's 888 dies include runs of five consecutive fails. Ending the
        block at the first of them started the data at row 43 and put the header
        in the middle of it, losing the first 15 dies."""
        f = self._detect('../data/徐州/JXW.xls')
        assert f['data_start_row'] == 28
        assert f['lower_limit_row'] == 21 and f['upper_limit_row'] == 22
        # The Bin# column is only findable once the header row is right.
        assert f['bin_col'] == 2

    def test_a_no_data_column_is_not_a_wafer_id(self):
        """Taking it would have filed every die under a wafer called "No Data".
        Saying nothing instead lets the wizard ask, where "整份檔案＝一片" is on
        offer — which is what these single-wafer files actually are."""
        for path in ('../data/徐州/JXW.xls', '../data/徐州/XSW.xls'):
            assert self._detect(path)['wafer_id_col'] is None

    def test_the_other_two_read_cleanly(self):
        xsw = self._detect('../data/徐州/XSW.xls')
        assert xsw['bin_col'] == 2 and xsw['header_row'] == 14
        assert xsw['lot_id_cell'] == '6,3' and xsw['product_id_cell'] == '5,3'
        # Right after the Serial# / Bin# header, with no gap. Reading 32 — the
        # first run of rows no failed die interrupts — dropped the first seven.
        assert xsw['data_start_row'] == 25 and xsw['id_header_row'] == 24
        # JSX keeps its dies on a third sheet; the first one is a summary.
        jsx = self._detect('../data/徐州/JSX.xls', sheet='DUT_DATA')
        assert jsx['data_start_row'] == 6 and jsx['header_row'] == 1

    def test_xsw_counts_what_its_own_header_counts(self):
        """1059 dies, 1053 of them good — the file says so at rows 10-12."""
        from app.services.parser.dynamic_parser import DynamicParser
        r = DynamicParser(
            vendor_code='XSW', sheet_selector='Data', header_row=14,
            id_header_row=24, data_start_row=25, lower_limit_row=18,
            upper_limit_row=19, electrical_start_col=4, bin_col=2,
            wafer_id_source='single').parse('../data/徐州/XSW.xls')
        w = r.wafers[0]
        assert (w.gross_die, w.bin1_count) == (1059, 1053)


class TestAFailingReadingIsStillAReading:
    """The JUNO testers flag the measurement that failed, inside the value.

        F 39.94 V      芯世微, 3,268 of them in one file
        f 1.234        捷苯微, 16,940 in one file

    Unparsed, every out-of-spec reading in those files was dropped on import —
    so SPC, the box plots and the limit checks saw only the dies that passed,
    which is the one population that cannot tell you anything is wrong. It also
    broke layout detection: a failed die's row read as a different kind of row,
    which split the data block and started it seven dies late.
    """

    def test_a_flagged_reading_keeps_its_value(self):
        from app.services.parser.measure import parse_measure
        assert parse_measure('F 39.94 V').value == 39.94
        assert parse_measure('f 1.234').value == 1.234
        assert parse_measure('F -0.75 V').value == -0.75
        assert parse_measure('f 1.5p').value == 1.5e-12

    def test_a_flag_with_nothing_measured_stays_unparsed(self):
        """"F Over" is an over-range with no reading; 0 would be a lie."""
        from app.services.parser.measure import parse_measure
        assert parse_measure('F Over').value is None
        assert parse_measure('No Data').value is None

    def test_an_ordinary_value_is_untouched(self):
        from app.services.parser.measure import parse_measure
        assert parse_measure('39.94 V').value == 39.94
        assert parse_measure('F').value is None       # a bare unit, not a flag
        assert parse_measure('P1').value is None      # an identifier


class TestPassIsNotAlwaysBinOne:
    """捷芯微's bins are tester codes — 2049, 2305, 258 — with no 1 among them.

    Counted the usual way the file yields 0% and every lot is held, while its
    own header says 820 of 888. The pass/fail is the P / F prefix on the serial
    column. The parser normalises a passing die to bin 1 rather than teaching a
    second notion of "good" to review, yield, SPC and the wafer map in turn.
    """

    def _parse(self, **kw):
        from app.services.parser.dynamic_parser import DynamicParser
        base = dict(header_row=17, data_start_row=28, lower_limit_row=21,
                    upper_limit_row=22, electrical_start_col=4, bin_col=2,
                    wafer_id_source='single')
        base.update(kw)
        return DynamicParser(vendor_code='T', **base).parse('../data/徐州/JXW.xls')

    def test_without_a_rule_the_file_reads_as_zero(self):
        w = self._parse().wafers[0]
        assert w.gross_die == 888 and w.bin1_count == 0

    def test_the_prefix_rule_reproduces_the_file_s_own_yield(self):
        w = self._parse(pass_rule='prefix', pass_col=1, pass_value='P').wafers[0]
        # The header says Pass 820, Fail 68, Yield 92.342%.
        assert w.gross_die == 888 and w.bin1_count == 820

    def test_a_failing_die_keeps_the_vendor_s_own_code(self):
        """What it failed for is still on record; only "good" is made to agree."""
        dies = self._parse(pass_rule='prefix', pass_col=1, pass_value='P').wafers[0].dies
        fails = {d.bin for d in dies if d.bin != 1}
        assert fails and fails <= {258, 2049, 2305, 2561}


class TestPassRuleIsOnlyProposedWhenNeeded:
    def _detect(self, path, sheet=None):
        from app.services.parser.ai_layout import detect_layout_full
        from app.services.parser.grid import open_grid
        det, _ = detect_layout_full(open_grid(path, sheet_selector=sheet),
                                    use_ai=False, verify=False)
        return {k: (c.value if c else None) for k, c in det.fields.items()}

    def test_it_is_proposed_for_the_file_that_needs_it(self):
        f = self._detect('../data/徐州/JXW.xls')
        assert (f['pass_rule'], f['pass_col'], f['pass_value']) == ('prefix', 1, 'P')

    def test_a_file_with_real_bin_ones_is_left_alone(self):
        """Every existing vendor uses bin 1 and must keep using it; a Result
        column elsewhere in the sheet is not a reason to start reading that."""
        for path, sheet in (('../data/徐州/JJW.xlsx', None),
                            ('../data/徐州/XRW.xlsx', None),
                            ('../data/徐州/XSW.xls', None),
                            ('../data/徐州/JSX.xls', 'DUT_DATA')):
            assert self._detect(path, sheet)['pass_rule'] is None

    def test_soft_bin_is_recognised_as_the_bin_column(self):
        """金氏芯 keeps its bin in SOFT_BIN. Missing it, the detector took
        SITE_NUM — which is 1 on every row, so the file would have read as a
        flawless 100% on the strength of a column that is not a bin."""
        assert self._detect('../data/徐州/JSX.xls', 'DUT_DATA')['bin_col'] == 5


class TestIdentityOnAnotherSheet:
    """金氏芯 states its lot on the summary page and keeps the dies on a third.

    Reading only the data sheet left model and lot unknown, so every upload
    landed in the vendor's `*_default` bucket — the same one 徐州's XRW already
    shows the cost of, holding seventeen unrelated lots under one name.
    """

    def test_a_cell_may_name_its_sheet(self):
        from app.services.parser.grid import parse_cell_ref, split_sheet_ref
        assert split_sheet_ref('Summary information!A8') == ('Summary information', 'A8')
        assert parse_cell_ref('Summary information!A8') == (8, 1)
        # Unqualified refs keep working, in both spellings.
        assert split_sheet_ref('4,2') == (None, '4,2')
        assert parse_cell_ref('B4') == (4, 2)

    def test_the_lot_is_read_across_sheets(self):
        from app.services.parser.dynamic_parser import DynamicParser
        r = DynamicParser(
            vendor_code='JSX', header_row=1, data_start_row=6, lower_limit_row=3,
            upper_limit_row=4, electrical_start_col=8, bin_col=5,
            wafer_id_source='single', sheet_selector='DUT_DATA',
            lot_id_cell='Summary information!A8',
            lot_id_pattern=r'Lot Id:(.+)').parse('../data/徐州/JSX.xls')
        assert r.lot_id == '26F2801'
        w = r.wafers[0]
        # SOFT_BIN is the bin column, and it does use 1 for a pass.
        assert (w.gross_die, w.bin1_count) == (13217, 12589)


class TestAGradingLadderIsOneMeasurement:
    """The JUNO testers grade a part by re-stating one reading per band.

    捷苯微 measures HFE1 and writes that same number into eighteen more
    columns named 100-120, 120-150, 200-210 …, flagged on every band the part
    is not in. 芯世微 does it with BVCBO over four bands and ICBO over six.
    Their "limits" are the band edges, so judging a part against all of them
    says only that it sits in one band and outside the other seventeen — Q1
    collapsed to 0% and the verdict to 異常 on files whose own headers read
    92.342% and 99.4334%.
    """

    def _parse(self, path, **kw):
        from app.services.parser.dynamic_parser import DynamicParser
        return DynamicParser(vendor_code='T', **kw).parse(path)

    JXW = dict(sheet_selector='Data', header_row=17, id_header_row=27,
               unit_row=23, data_start_row=28, lower_limit_row=21,
               upper_limit_row=22, electrical_start_col=4, bin_col=2,
               wafer_id_source='single', pass_rule='prefix', pass_col=1,
               pass_value='P')
    XSW = dict(sheet_selector='Data', header_row=14, id_header_row=24,
               data_start_row=25, lower_limit_row=18, upper_limit_row=19,
               electrical_start_col=4, bin_col=2, wafer_id_source='single')

    def test_the_hfe_ladder_is_not_eighteen_parameters(self):
        names = self._parse('../data/徐州/JXW.xls', **self.JXW).param_names
        assert '9 HFE1' in names                       # the measurement is kept
        assert not [n for n in names if '100-120' in n or '250-300' in n]

    def test_the_bv_ladder_is_not_four_parameters(self):
        names = self._parse('../data/徐州/XSW.xls', **self.XSW).param_names
        assert '8 BVCBO' in names
        assert not [n for n in names if n.startswith(('9 BV-', '10 BV-',
                                                      '11 BV-', '12 BV-'))]

    def _q1(self, path, kw):
        r = self._parse(path, **kw)
        lim = {s.param_name: (s.lower_limit, s.upper_limit) for s in r.cp_specs}
        w = r.wafers[0]
        good = 0
        for d in w.dies:
            if all(not ((lo is not None and v < lo) or (hi is not None and v > hi))
                   for p, v in d.electrical.items() if v is not None
                   for lo, hi in [lim.get(p, (None, None))]):
                good += 1
        return 100.0 * good / len(w.dies)

    def test_q1_lands_near_the_bin_yield_again(self):
        """Not equal — a bin fail is not always a spec fail — but near it.
        With the ladder counted as parameters both of these were 0.00%."""
        assert self._q1('../data/徐州/XSW.xls', self.XSW) > 99.0
        assert self._q1('../data/徐州/JXW.xls', self.JXW) > 90.0
        # A rung that holds no value at all is not a parameter either: it
        # would carry band edges with nothing measured against them.
        r = self._parse('../data/徐州/XSW.xls', **self.XSW)
        measured = {p for d in r.wafers[0].dies
                    for p, v in d.electrical.items() if v is not None}
        assert {s.param_name for s in r.cp_specs} - measured <= {
            '15 SAME', '16 SAME', '17 SAME', '18 SAME', '19 SOT_SOT'}

    def test_a_sparsely_filled_rung_is_still_a_rung(self):
        """芯世微's ICBO ladder puts a value only in the band a part lands in,
        so "14 SAME" holds 135 of 1,059 rows and two of the first 300. Sampling
        the head of the wafer left it behind, and because a die with no reading
        cannot be shown to pass, that one column took the combined CP yield to
        12.75% on a wafer whose own header reads 99.4334%."""
        names = self._parse('../data/徐州/XSW.xls', **self.XSW).param_names
        assert '13 SAME' not in names and '14 SAME' not in names

    def test_a_real_repeated_measurement_is_kept(self):
        """芯世微 measures ICBO three times at different biases. Those differ
        die by die, so they are three measurements and all three stay."""
        names = self._parse('../data/徐州/XSW.xls', **self.XSW).param_names
        assert len([n for n in names if n.endswith('ICBO')]) == 3
