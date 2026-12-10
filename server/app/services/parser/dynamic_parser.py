"""
Dynamic parser driven by a VendorFormat row from the database.

Any vendor can be parsed as long as their layout is described in 廠商管理
(Vendor Management) — no code change per vendor. The descriptors grew after the
2026-08 survey of real files from 無錫 (six vendors) and 徐州, which showed that
a fixed "wafer id lives in column N" model cannot express most real CP dumps.
See `grid.py` for the file-shape abstraction and `measure.py` for unit parsing.
"""

import os
import re

from .base import BaseParser, ParseResult, ParsedWafer, ParsedDie, ParsedCpSpec
from .grid import Grid, merge_matching_sheets, open_grid, parse_cell_ref, split_sheet_ref
from .limit_table import limits_for, read_limits as read_limit_table
from .measure import to_float
from .testdate import parse_test_date

# Stop scanning after this many consecutive blank rows. A single blank row in
# the middle of the data used to end the parse silently, quietly dropping every
# row after it; only a sustained run of blanks now means "end of data".
_BLANK_RUN_LIMIT = 25

# "sheet": one wafer per worksheet, named by the sheet (杰利: 64709223-01-11#).
WAFER_ID_SOURCES = ("column", "cell", "label", "filename", "single", "sheet")


class DynamicParser(BaseParser):
    """Parser driven by a VendorFormat configuration row."""

    def __init__(self, vendor_code: str, header_row: int, data_start_row: int,
                 lower_limit_row: int | None = None,
                 upper_limit_row: int | None = None,
                 *,
                 electrical_start_col: int, wafer_id_col: int | None = None,
                 pass_rule: str | None = None,
                 pass_col: int | None = None,
                 pass_value: str | None = None,
                 bin_col: int = 1,
                 x_coord_col: int | None = None, y_coord_col: int | None = None,
                 product_id_col: int | None = None, lot_id_col: int | None = None,
                 fixed_die_count: int | None = None,
                 product_id_cell: str | None = None,
                 lot_id_cell: str | None = None,
                 wafer_id_source: str = "column",
                 wafer_id_cell: str | None = None,
                 wafer_id_label: str | None = None,
                 wafer_id_pattern: str | None = None,
                 product_id_label: str | None = None,
                 lot_id_label: str | None = None,
                 test_date_label: str | None = None,
                 test_date_cell: str | None = None,
                 test_date_col: int | None = None,
                 product_id_pattern: str | None = None,
                 lot_id_pattern: str | None = None,
                 product_id_filename_pattern: str | None = None,
                 lot_id_filename_pattern: str | None = None,
                 id_header_row: int | None = None,
                 unit_row: int | None = None,
                 sheet_selector: str | None = None,
                 param_cols: list | None = None,
                 text_delimiter: str | None = None,
                 merge_sheets: bool | None = False,
                 product_at_upload: bool | None = False):
        self.vendor_code = vendor_code
        self.HEADER_ROW = header_row
        self.DATA_START_ROW = data_start_row
        self.LOWER_LIMIT_ROW = lower_limit_row
        self.UPPER_LIMIT_ROW = upper_limit_row
        self.ELECTRICAL_START_COL = electrical_start_col
        self.WAFER_ID_COL = wafer_id_col
        self.BIN_COL = bin_col
        # How this tester says a die passed. Null means bin 1, which is what
        # every vendor but 徐州's three newest uses.
        self.PASS_RULE = (pass_rule or "bin1").lower()
        self.PASS_COL = pass_col
        self.PASS_VALUE = (pass_value or "").strip()
        self.X_COORD_COL = x_coord_col
        self.Y_COORD_COL = y_coord_col
        self.PRODUCT_ID_COL = product_id_col
        self.LOT_ID_COL = lot_id_col
        self.FIXED_DIE_COUNT = fixed_die_count
        self.PRODUCT_ID_CELL = parse_cell_ref(product_id_cell)
        self.LOT_ID_CELL = parse_cell_ref(lot_id_cell)
        # A cell may name the sheet it lives on: "Summary information!A8".
        self.PRODUCT_ID_SHEET = split_sheet_ref(product_id_cell)[0]
        self.LOT_ID_SHEET = split_sheet_ref(lot_id_cell)[0]
        # 微矽 states lot and wafer on "Summary information", dies on DUT_DATA.
        self.WAFER_ID_SHEET = split_sheet_ref(wafer_id_cell)[0]

        self.WAFER_ID_SOURCE = (wafer_id_source or "column").strip().lower()
        if self.WAFER_ID_SOURCE not in WAFER_ID_SOURCES:
            self.WAFER_ID_SOURCE = "column"
        self.WAFER_ID_CELL = parse_cell_ref(wafer_id_cell)
        self.WAFER_ID_LABEL = wafer_id_label or None
        self.WAFER_ID_PATTERN = wafer_id_pattern or None
        self.PRODUCT_ID_LABEL = product_id_label or None
        self.LOT_ID_LABEL = lot_id_label or None
        self.TEST_DATE_LABEL = test_date_label or None
        self.TEST_DATE_CELL = parse_cell_ref(test_date_cell)
        self.TEST_DATE_COL = test_date_col
        self.PRODUCT_ID_PATTERN = product_id_pattern or None
        self.LOT_ID_PATTERN = lot_id_pattern or None
        self.PRODUCT_ID_FILENAME_PATTERN = product_id_filename_pattern or None
        self.LOT_ID_FILENAME_PATTERN = lot_id_filename_pattern or None
        self.ID_HEADER_ROW = id_header_row
        self.UNIT_ROW = unit_row
        self.SHEET_SELECTOR = sheet_selector or None
        self.PARAM_COLS = list(param_cols) if param_cols else None
        self.TEXT_DELIMITER = text_delimiter or None
        self.MERGE_SHEETS = bool(merge_sheets)
        # Not read from the file: the uploader names the product (see upload).
        self.PRODUCT_AT_UPLOAD = bool(product_at_upload)
        # Which template this parser came from, for messages that have to name
        # it ("模板 X 讀不到批號"). Set by from_vendor_format; a parser built by
        # hand (tests, the wizard's dry-run) has no row to name.
        self.format_name = None
        self.format_id = None

    # ------------------------------------------------------------------
    @classmethod
    def from_vendor_format(cls, vendor_code: str, fmt) -> "DynamicParser":
        parser = cls._from_vendor_format(vendor_code, fmt)
        # The template's own settings, kept so an upload can say what an
        # incomplete template lacks (app/services/template_check.py).
        try:
            from sqlalchemy import inspect as sa_inspect
            parser.LAYOUT = {c.key: getattr(fmt, c.key) for c in sa_inspect(type(fmt)).mapper.column_attrs}
            parser.FORMAT_NAME = getattr(fmt, "format_name", None)
        except Exception:  # noqa: BLE001 - a stand-in fmt in tests has no mapper
            parser.LAYOUT = None
        return parser

    @classmethod
    def _from_vendor_format(cls, vendor_code: str, fmt) -> "DynamicParser":
        """Build a parser from a VendorFormat ORM object.

        Every field added after the original schema is read with getattr so a
        stale row (or a lightweight stub in tests) still works.
        """
        g = lambda name: getattr(fmt, name, None)  # noqa: E731
        parser = cls(
            vendor_code=vendor_code,
            header_row=fmt.header_row,
            data_start_row=fmt.data_start_row,
            lower_limit_row=fmt.lower_limit_row,
            upper_limit_row=fmt.upper_limit_row,
            electrical_start_col=fmt.electrical_start_col,
            wafer_id_col=fmt.wafer_id_col,
            pass_rule=getattr(fmt, "pass_rule", None),
            pass_col=getattr(fmt, "pass_col", None),
            pass_value=getattr(fmt, "pass_value", None),
            bin_col=fmt.bin_col,
            x_coord_col=fmt.x_coord_col,
            y_coord_col=fmt.y_coord_col,
            product_id_col=fmt.product_id_col,
            lot_id_col=fmt.lot_id_col,
            fixed_die_count=fmt.fixed_die_count,
            product_id_cell=g("product_id_cell"),
            lot_id_cell=g("lot_id_cell"),
            wafer_id_source=g("wafer_id_source") or "column",
            wafer_id_cell=g("wafer_id_cell"),
            wafer_id_label=g("wafer_id_label"),
            wafer_id_pattern=g("wafer_id_pattern"),
            product_id_label=g("product_id_label"),
            lot_id_label=g("lot_id_label"),
            test_date_label=g("test_date_label"),
            test_date_cell=g("test_date_cell"),
            test_date_col=g("test_date_col"),
            product_id_pattern=g("product_id_pattern"),
            lot_id_pattern=g("lot_id_pattern"),
            product_id_filename_pattern=g("product_id_filename_pattern"),
            lot_id_filename_pattern=g("lot_id_filename_pattern"),
            id_header_row=g("id_header_row"),
            unit_row=g("unit_row"),
            sheet_selector=g("sheet_selector"),
            param_cols=g("param_cols"),
            text_delimiter=g("text_delimiter"),
            merge_sheets=g("merge_sheets"),
            product_at_upload=g("product_at_upload"),
        )
        parser.format_id = g("id")
        parser.format_name = g("format_name")
        return parser

    # --- helpers -------------------------------------------------------
    @staticmethod
    def _safe_float(val):
        """Numeric value of a cell, unit-bearing strings included.

        Kept as a static method because callers and tests reach for it; the
        real work now lives in measure.to_float so that "200.0mV" and "99.00uA"
        yield numbers instead of None.
        """
        return to_float(val)

    def _open(self, filepath: str, max_rows: int | None = None) -> Grid:
        grid = open_grid(filepath, sheet_selector=self.SHEET_SELECTOR,
                         delimiter=self.TEXT_DELIMITER, max_rows=max_rows)
        if self.MERGE_SHEETS or self.WAFER_ID_SOURCE == "sheet":
            grid = merge_matching_sheets(grid, filepath, self.HEADER_ROW, self.DATA_START_ROW,
                                         delimiter=self.TEXT_DELIMITER, max_rows=max_rows)
        return grid

    def _param_columns(self, grid: Grid) -> list[int]:
        """Electrical columns, 1-indexed.

        An explicit `param_cols` wins; otherwise scan right from
        ELECTRICAL_START_COL until the header row runs out — the original
        behaviour, kept because most templates rely on it.
        """
        sectioned = bool(getattr(self, "_section", None))
        if self.PARAM_COLS and not sectioned:
            cols = [int(c) for c in self.PARAM_COLS if int(c) >= 1]
            # A spacer after every test (Phenitec): the template lists the
            # columns of the product it was built on - twelve tests - while
            # another product's file carries sixteen. Keep stepping over the
            # spacers while the header still names a test, as parse_all
            # already does, so the preview does not stop at the sample's twelve.
            if len(cols) > 2 and all(b - a == 2 for a, b in zip(cols, cols[1:])):
                while grid.cell(self.HEADER_ROW, cols[-1] + 2) not in (None, ""):
                    cols.append(cols[-1] + 2)
            return cols
        cols = []
        col = self.ELECTRICAL_START_COL
        while True:
            if grid.cell(self.HEADER_ROW, col) is None:
                # Phenitec blocks each state their own tests with an empty
                # column after every one ("VBE,,BVCBO,,"); the sample's fixed
                # columns fit only its own block, so a block is read by its
                # header, stepping over single spacers.
                if sectioned and grid.cell(self.HEADER_ROW, col + 1) is not None:
                    col += 1
                    continue
                break
            cols.append(col)
            col += 1
        return cols

    # How many data rows to compare when looking for duplicated columns, and
    # how many of them must carry a value in both columns before calling it.
    #
    # The whole wafer, not a sample: a band only holds a value for the parts
    # that land in it, and 芯世微's "14 SAME" had two of its 135 values inside
    # the first 300 rows. Three agreements are enough to call it — two columns
    # of real measurements do not agree to the last digit on every row they
    # share, and the parent still has to vary, so two constant columns are not
    # merged on the strength of being constant.
    _DUP_SAMPLE = 5000
    _DUP_MIN_OVERLAP = 3

    def _drop_graded_copies(self, grid: Grid, cols: list[int],
                            names: list[str]) -> tuple[list[int], list[str]]:
        """Remove columns that are another column written again.

        The JUNO testers grade a part by re-stating one measurement once per
        grade band. 捷苯微 measures HFE1 and then writes that same number into
        eighteen more columns named 100-120, 120-150, 200-210 …, flagging all
        but the band the part falls into; 芯世微 does it with BVCBO over four
        bands and ICBO over six. The "limits" on those columns are the band
        edges, not a specification, so judging a part against all of them says
        only that it is in one band and outside the other seventeen — which
        collapsed CP compliance to 0% and the verdict to 異常 on files whose own
        headers read 92.3% and 99.4%.

        Two columns holding the same number on every part are one measurement,
        not two. The leftmost is kept, which is the parent the ladder grades.
        A column that never changes proves nothing by matching another, so a
        constant series is left alone.
        """
        if len(cols) < 2:
            return cols, names
        start = self.DATA_START_ROW
        stop = min(grid.n_rows, start + self._DUP_SAMPLE - 1)
        series = {c: [to_float(grid.cell(r, c)) for r in range(start, stop + 1)]
                  for c in cols}

        keep_cols: list[int] = []
        keep_names: list[str] = []
        for col, name in zip(cols, names):
            mine = series[col]
            copy_of = None
            for other in keep_cols:
                theirs = series[other]
                pairs = [(x, y) for x, y in zip(theirs, mine)
                         if x is not None and y is not None]
                if len(pairs) < self._DUP_MIN_OVERLAP:
                    continue
                if len({x for x, _ in pairs}) < 2:
                    continue          # a constant column matches by accident
                # A band column holds a placeholder 0 where the part is not
                # in that band: 晶新微 writes "f 0.000p" on failed dies whose
                # VZ read "F 2.328 V". Those rows say nothing about being a
                # copy; kept, they saved the first band, whose edges
                # (5.84~6.076) were then judged as CP limits - 0% yield.
                if all(x == y for x, y in pairs):
                    copy_of = other
                    break
                # The placeholder rows are set aside only when the rest still
                # agree on enough real (non-zero, varying) readings to call it
                # - a column of mostly zeros (璟茂's unused RXDATA) is not a
                # copy just because the zeros line up.
                told = [(x, y) for x, y in pairs if not (y == 0 and x != 0)]
                real = [x for x, y in told if x == y and x != 0]
                if (len(real) >= max(self._DUP_MIN_OVERLAP, len(pairs) // 2)
                        and len(set(real)) >= 2 and all(x == y for x, y in told)):
                    copy_of = other
                    break
            if copy_of is None:
                keep_cols.append(col)
                keep_names.append(name)
        return keep_cols, keep_names

    def _param_names(self, grid: Grid, cols: list[int]) -> list[str]:
        return [str(grid.cell(self.HEADER_ROW, c)).strip() for c in cols]

    @staticmethod
    def _refine(value, pattern: str | None, strict: bool = False) -> str:
        """Apply an optional regex to an extracted string; group 1 wins.

        `strict` returns "" when the pattern does not match, instead of the raw
        text. Cell contents are meaningful on their own, so a failed pattern
        there falls back to the value; a FILE NAME is not — without a match,
        "nothing.csv" would become the product code for every such file.
        """
        s = "" if value is None else str(value).strip()
        if not s or not pattern:
            return s
        try:
            m = re.search(pattern, s)
        except re.error:
            return "" if strict else s
        if not m:
            return "" if strict else s
        return (m.group(1) if m.groups() else m.group(0)).strip()

    def _apply_pattern(self, value) -> str:
        """Refine an extracted id with the configured regex.

        Group 1 wins when the pattern has one, else the whole match. This is
        how 世界先进 gets a wafer id: its LOT ID cell reads "H2XR46.1-01", so
        a pattern of `-(\\d+)$` yields "01".
        """
        s = "" if value is None else str(value).strip()
        if s and self.WAFER_ID_PATTERN:
            try:
                m = re.search(self.WAFER_ID_PATTERN, s)
            except re.error:
                m = None
            if m:
                s = (m.group(1) if m.groups() else m.group(0)).strip()
        # Trim separator punctuation left over from the source. 禾纳's
        # tab-delimited dump yields ",001" for its `wafer number` label, and a
        # wafer called ",001" then differs from the same wafer read elsewhere.
        return re.sub(r"^[\s,;:|]+|[\s,;:|]+$", "", s)

    def _file_wafer_id(self, grid: Grid, filepath: str) -> str:
        """Wafer id for the whole file, for every source except `column`."""
        src = self.WAFER_ID_SOURCE
        raw = None
        if src == "cell" and self.WAFER_ID_CELL:
            source = grid
            if self.WAFER_ID_SHEET:
                other = self._other_sheet(filepath, self.WAFER_ID_SHEET)
                if other is not None:
                    source = other
            raw = source.cell(*self.WAFER_ID_CELL)
        elif src == "label" and self.WAFER_ID_LABEL:
            raw = grid.label_value(self.WAFER_ID_LABEL)
        elif src == "filename":
            raw = os.path.splitext(os.path.basename(filepath))[0]
        elif src == "single":
            # No id anywhere in the file; the file itself is the wafer.
            raw = os.path.splitext(os.path.basename(filepath))[0]
        elif src == "sheet":
            # Unmerged (one matching sheet only): that sheet is the wafer.
            raw = grid.sheet_used
        if src in ("single", "filename") and raw and not self.WAFER_ID_PATTERN:
            # 晶新微 names a file <lot>-<wafer>[.<date>] - Z2V4DB-25A1578-23.260610
            # under lot Z2V4DB-25A1578: the wafer is the number after the lot,
            # not the whole name (岡山's answer, 2026-12).
            lot = self._meta_value(
                grid, self.LOT_ID_CELL, self.LOT_ID_LABEL, self.LOT_ID_COL,
                self.LOT_ID_PATTERN, self.LOT_ID_FILENAME_PATTERN, filepath, self.LOT_ID_SHEET)
            raw = _wafer_after_lot(str(raw), lot) or raw
        return self._apply_pattern(raw)

    def _wafer_parts(self, grid: Grid, filepath: str) -> list[str]:
        """WAF chip numbers in the file name and the cells above the dies."""
        from app.services.wafer_part import canonical, find_all
        found = list(find_all(os.path.basename(filepath or "")))
        top = min((self.DATA_START_ROW or 1) - 1, 40)
        for r in range(1, max(top, 0) + 1):
            for c in range(1, 31):
                v = grid.cell(r, c)
                if isinstance(v, str) and "WAF" in v.upper():
                    found += find_all(v)
        out = []
        for w in found:
            w = canonical(w)
            if w and w not in out:
                out.append(w)
        return out

    def _row_lot(self, grid: Grid, row: int):
        """(model, lot) a row names, when each row carries its own lot in a
        column (Phenitec: Device / LotNo on every die). None otherwise - the
        lot then comes from the file as a whole."""
        if not self.LOT_ID_COL or self.LOT_ID_CELL or self.LOT_ID_LABEL:
            return None
        lot = self._refine(grid.cell(row, self.LOT_ID_COL), self.LOT_ID_PATTERN)
        if not lot:
            return None
        product = (self._refine(grid.cell(row, self.PRODUCT_ID_COL), self.PRODUCT_ID_PATTERN)
                   if self.PRODUCT_ID_COL and not (self.PRODUCT_ID_CELL or self.PRODUCT_ID_LABEL) else "")
        return (product or "", lot)

    def _row_wafer(self, grid: Grid, row: int, file_wafer: str | None) -> str | None:
        """Wafer of one data row, for the sources not read row by row."""
        if self.WAFER_ID_SOURCE == "sheet" and grid.row_sheet:
            name = grid.row_sheet.get(row)
            return self._apply_pattern(name) if name else file_wafer
        return file_wafer

    def _other_sheet(self, filepath: str | None, sheet: str) -> "Grid | None":
        """The same workbook, read on another sheet. Cached for one parse."""
        if not filepath:
            return None
        cache = getattr(self, "_sheet_cache", None)
        if cache is None:
            cache = self._sheet_cache = {}
        if sheet not in cache:
            try:
                cache[sheet] = open_grid(filepath, sheet_selector=sheet)
            except Exception:
                cache[sheet] = None
        return cache[sheet]

    def _stated_total(self, grid: Grid, filepath: str | None, sheet: str | None) -> int | None:
        """The die count a sheet's header states under a "TOTAL" label, if any.
        Only the block above the table is looked at."""
        source = grid
        if sheet and sheet != getattr(grid, "sheet_used", None):
            source = self._other_sheet(filepath, sheet)
            if source is None:
                return None
        for r in range(max(1, self.HEADER_ROW - 60), max(1, self.HEADER_ROW)):
            for c in range(1, min(source.n_cols or 0, 40) + 1):
                v = source.cell(r, c)
                if isinstance(v, str) and v.strip().upper() == "TOTAL":
                    n = to_float(source.cell(r + 1, c))
                    if n and n > 0 and n == int(n):
                        return int(n)
        return None

    _LOT_WAFER_SUFFIX = re.compile(r"^(.+?)-(\d{1,3})$")

    def _lot_without_own_wafer(self, lot_id: str | None, wafer_ids) -> str | None:
        """Drop a wafer suffix the lot number should never have carried.

        One-file-per-wafer vendors (世界先进, 绿星) print "H2XR47.1-01" in the
        LOT ID cell. Read as is, every file is its own lot: 無錫's 25-wafer lot
        became 25 one-wafer lots, and nobody reads the template's 批號正則式
        field to notice (2026-12-07). So when the file holds one wafer and the
        lot ends in that wafer's own number, the suffix goes - the template
        need not have been told. A configured lot pattern is a deliberate
        choice and is left alone; so is a lot whose suffix is not this file's
        wafer, which may be a genuine part of the lot number.
        """
        # A pattern that itself trims digits ("^(.*)-\d+$") is a deliberate
        # choice; one that only lifts the value out of "Lot_ID:..." is not.
        if not lot_id or (self.LOT_ID_PATTERN and r"\d" in self.LOT_ID_PATTERN):
            return lot_id
        # A file-name pattern already says exactly which part is the lot.
        # 璟茂 (2026-12-09): SK268218-01-01 is lot SK268218-01, wafer 01 -
        # trimming again would merge SK268218-01/-02/-03, three lots.
        if self.LOT_ID_FILENAME_PATTERN:
            return lot_id
        ids = {str(w).strip() for w in wafer_ids if w is not None}
        if len(ids) != 1:
            return lot_id
        m = self._LOT_WAFER_SUFFIX.match(str(lot_id).strip())
        if not m:
            return lot_id
        (wafer,) = ids
        suffix = m.group(2)
        same = wafer == lot_id.strip() or (wafer.isdigit() and int(wafer) == int(suffix))
        return m.group(1) if same else lot_id

    def _meta_value(self, grid: Grid, cell_ref, label, col,
                    pattern: str | None = None,
                    filename_pattern: str | None = None,
                    filepath: str | None = None,
                    cell_sheet: str | None = None) -> str | None:
        """Resolve one metadata field, most specific source first:
        fixed cell -> label anchor -> data column -> the FILE NAME.

        `pattern` trims the raw text — 世界先进's LOT ID cell reads
        "H2XR46.1-01", and keeping the wafer suffix would split one lot into
        five single-wafer lots.

        The file name is a genuine last resort, reached only when the contents
        gave nothing. That ordering is what keeps a naming convention off the
        vendors whose files already state their model.
        """
        # An explicitly configured file-name pattern is a deliberate choice, so
        # it is tried first: 天狼芯 / 禾纳 / 新洁能 do carry *something* in the
        # sheet — a tester program name — but never the model, which lives only
        # in the file name. Content still runs as the fallback, so a file that
        # arrives without the expected name degrades to the program name rather
        # than to nothing. Templates with no file-name pattern (most of them)
        # never look at the name at all.
        if filename_pattern and filepath:
            stem = os.path.splitext(os.path.basename(filepath))[0]
            from_name = self._refine(stem, filename_pattern, strict=True)
            if from_name:
                return from_name

        raw = None
        if cell_ref:
            # A cell may name another sheet of the same workbook. 金氏芯 states
            # its lot and wafer on a summary page and keeps 13,000 dies on a
            # third; reading only the data sheet left both unknown and sent
            # every upload into the vendor's `_default` bucket.
            source = grid
            if cell_sheet:
                other = self._other_sheet(filepath, cell_sheet)
                if other is not None:
                    source = other
            raw = source.cell(*cell_ref)
        if raw is None and label:
            raw = grid.label_value(label)
        if raw is None and col:
            raw = grid.cell(self.DATA_START_ROW, col)
        return (self._refine(raw, pattern) if raw is not None else "") or None

    def _marker_row(self, grid: Grid, row: int, param_cols: list[int]) -> bool:
        """A heading row inside the dies: an id and nothing measured.

        茂矽 opens each wafer with a line holding only "01", then "01_1",
        "01_2" ... Counted as a die, every wafer gained one that was never
        tested. Under the last-column rule (大中) an id-only row is a die that
        failed its first test, so it stays.
        """
        if self.PASS_RULE == "filled":
            return False
        if (self.BIN_COL and self.BIN_COL != self.WAFER_ID_COL
                and grid.cell(row, self.BIN_COL) not in (None, "")):
            return False
        return all(grid.cell(row, c) in (None, "") for c in param_cols)

    # Statistics a tester writes under the dies. 廣閎 ends its pass sheet with
    # "Pass 2738", "Yiled 99.92701" (sic), Max, Min, Mean, Stdv: six rows
    # counted as dies made 2,740 dies 2,746 and the yield 99.71% for the file's
    # own 99.93%. Pass / Fail / Total only count where the template has X / Y
    # and the row has neither - without coordinates, "PASS" in the first
    # column could be a die's own result.
    _STAT_ALWAYS = {"max", "min", "mean", "avg", "ave", "average", "std", "stdev", "stdv", "stddev",
                    "sigma", "yield", "yiled", "median", "range"}
    _STAT_WITH_XY = _STAT_ALWAYS | {"pass", "fail", "total", "count", "sum"}

    def _stats_row(self, grid: Grid, row: int) -> bool:
        first = None
        for c in range(1, max(2, self.ELECTRICAL_START_COL or 2)):
            v = grid.cell(row, c)
            if v not in (None, ""):
                first = v
                break
        if not isinstance(first, str):
            return False
        word = first.strip().rstrip(":：").lower()
        if self.X_COORD_COL and self.Y_COORD_COL:
            no_xy = (grid.cell(row, self.X_COORD_COL) in (None, "")
                     and grid.cell(row, self.Y_COORD_COL) in (None, ""))
            return no_xy and word in self._STAT_WITH_XY
        return word in self._STAT_ALWAYS

    def _row_is_blank(self, grid: Grid, row: int, param_cols: list[int]) -> bool:
        """A row counts as blank when it carries no id and no measurement."""
        for c in (self.WAFER_ID_COL, self.BIN_COL, self.X_COORD_COL, self.Y_COORD_COL):
            if c and grid.cell(row, c) is not None:
                return False
        # 大中: a die that failed the first test has nothing but its id
        # ("01_7") in column 1. Under the last-column rule it is a failed die,
        # and skipping it shrank the wafer (2371 for 2383).
        if self.PASS_RULE == "filled" and grid.cell(row, 1) not in (None, ""):
            return False
        for c in param_cols:
            if grid.cell(row, c) is not None:
                return False
        return True

    def _test_date(self, grid: Grid):
        """When this lot was tested, if the file says.

        Tried in the order the configuration is most specific: a fixed cell,
        then a column read from the first data row, then a label anchor. Vendors
        split between the three — 東部高科 and 祥微 put it in a column beside every
        die, while 新潔能, 禾納 and 天狼芯 write it once in the header block.
        """
        if self.TEST_DATE_CELL:
            found = parse_test_date(grid.cell(*self.TEST_DATE_CELL))
            if found:
                return found
        if self.TEST_DATE_COL:
            found = parse_test_date(grid.cell(self.DATA_START_ROW, self.TEST_DATE_COL))
            if found:
                return found
        if self.TEST_DATE_LABEL:
            found = parse_test_date(grid.label_value(self.TEST_DATE_LABEL))
            if found:
                return found
        return None

    # --- API -----------------------------------------------------------
    _ROW_FIELDS = ("HEADER_ROW", "DATA_START_ROW", "LOWER_LIMIT_ROW",
                   "UPPER_LIMIT_ROW", "UNIT_ROW", "ID_HEADER_ROW")

    def _realign(self, grid: Grid) -> int:
        """Follow the die table when it has moved up or down in this file.

        創圓 lists its limits as a table above the dies, one row per test; a
        file with one more test (EK59013 adds VF1*0.98) pushes the header and
        every die down a row, and the template's fixed rows then read a blank
        header. When the configured header row has no label where the
        electrical block starts, the nearest row that does (with a label over
        the bin column too) is taken, and all row settings move with it.
        Returns the shift; 0 leaves the template exactly as configured.
        """
        base = getattr(self, "_base_rows", None)
        if base is None:
            base = self._base_rows = {f: getattr(self, f) for f in self._ROW_FIELDS}
        for f, v in base.items():
            setattr(self, f, v)

        def text(r: int, c) -> bool:
            if r < 1 or not c:
                return False
            x = grid.cell(r, c)
            return x is not None and bool(str(x).strip()) and to_float(x) is None

        hr = base["HEADER_ROW"]
        # A label where the electrical block starts: the table is where the
        # template says. (晶新微 names its bin column on another row.)
        if not hr or not self.ELECTRICAL_START_COL or text(hr, self.ELECTRICAL_START_COL):
            return 0
        # Moved only on firm evidence: the bin column labelled as a bin column
        # there. On the wrong template a "labelled" row is easy to find and
        # would dress a misreading up as a reading.
        if not self.BIN_COL:
            return 0
        from .layout_detect import BIN_HINTS, _norm as _label_norm

        def bin_label(r: int) -> bool:
            return text(r, self.BIN_COL) and bool(BIN_HINTS.search(_label_norm(grid.cell(r, self.BIN_COL))))

        for d in sorted(range(-5, 16), key=abs):
            r = hr + d
            if d and text(r, self.ELECTRICAL_START_COL) and bin_label(r):
                for f, v in base.items():
                    if v:
                        setattr(self, f, v + d)
                return d
        return 0

    # Labels that name a limit / unit row in the column left of the tests.
    # Not "Min" / "Max": those head the statistics rows (莫迅 avg/std/Min/Max).
    _ROW_LABELS = {
        "LOWER_LIMIT_ROW": re.compile(r"^(low|lower|lo)[\s_-]*(limit|lim|spec)|^lsl$|^limit[\s_-]*(low|lo|l)$|下限"),
        "UPPER_LIMIT_ROW": re.compile(r"^(up|upper|hi|high)[\s_-]*(limit|lim|spec)|^usl$|^limit[\s_-]*(up|hi|h|u)$|上限"),
        "UNIT_ROW": re.compile(r"^units?$|^單位$|^单位$"),
    }

    def _follow_row_labels(self, grid: Grid) -> int:
        """Find the limit and unit rows by their labels when the file has
        more rows above them than the template's sample.

        莫迅's -Data.xls is read by 新順微's template (same tester), but 莫迅
        writes two more bias rows (Bias2, Bias3): LowLimit / UpLimit / Unit sit
        two rows lower, so the fixed rows read bias settings as limits ("060V"
        as a lower limit, Rds_4.5's "4.5" as one) and the "Max" statistics row
        as a die. Every one of those rows is labelled in column A, so a row is
        moved only when its own label is wrong and the right label is nearby.
        When all of them moved by the same amount the dies did too.
        Returns that common shift (0 when nothing moved).
        """
        hr = self.HEADER_ROW
        if not hr:
            return 0
        label_cols = range(1, max(2, min((self.ELECTRICAL_START_COL or 2), 7)))

        def label(r: int) -> str:
            for c in label_cols:
                v = grid.cell(r, c)
                if v is not None and str(v).strip() and to_float(v) is None:
                    return re.sub(r"\s+", " ", str(v).strip().lower())
            return ""

        moves = {}
        for field, pat in self._ROW_LABELS.items():
            row = getattr(self, field)
            if not row or pat.search(label(row)):
                continue
            hits = [r for r in range(hr + 1, hr + 16) if pat.search(label(r))]
            if len(hits) == 1:
                moves[field] = hits[0] - row
        for field, d in moves.items():
            setattr(self, field, getattr(self, field) + d)
        shifts = set(moves.values())
        if len(moves) >= 2 and len(shifts) == 1:
            d = shifts.pop()
            if self.DATA_START_ROW and self.DATA_START_ROW + d > max(
                    getattr(self, f) or 0 for f in self._ROW_LABELS):
                self.DATA_START_ROW += d
            return d
        return 0

    def preview(self, filepath: str) -> dict:
        grid = self._open(filepath)
        self._realign(grid)
        self._follow_row_labels(grid)
        param_cols = self._param_columns(grid)
        param_names = self._param_names(grid, param_cols)
        param_cols, param_names = self._drop_graded_copies(
            grid, param_cols, param_names)

        wafer_ids: set[str] = set()
        row_count = 0
        blank_run = 0
        file_wafer = (self._file_wafer_id(grid, filepath)
                      if self.WAFER_ID_SOURCE != "column" else None)

        junk_rows = 0
        row_lots: dict = {}
        lot_wafers: set = set()
        # The header block of each later section of a repeated table
        # (Phenitec) is not data: Item / Unit / USL / LSL / Cond.
        skip: set = set()
        if self.LOT_ID_COL:
            span = max((self.DATA_START_ROW or 0) - (self.HEADER_ROW or 0), 1)
            for st in self._sections(grid)[1:]:
                skip.update(range(st, st + span))
        for r in range(self.DATA_START_ROW, grid.n_rows + 1):
            if r in skip:
                continue
            if self._row_is_blank(grid, r, param_cols):
                blank_run += 1
                if blank_run >= _BLANK_RUN_LIMIT:
                    break
                continue
            blank_run = 0
            if self._stats_row(grid, r):
                continue      # 廣閎's Pass / Yiled / Max / Min / Mean / Stdv
            if (self.WAFER_ID_SOURCE == "column" and self.WAFER_ID_COL
                    and self._marker_row(grid, r, param_cols)):
                continue      # 茂矽's "01" line opening a wafer is not a die
            row_count += 1
            # A row inside the data region whose bin is not a number is not a
            # die. It means DATA_START_ROW is pointing above the real data, at
            # a separator or repeated header. This is what tells 禾納 and 新潔能
            # apart: they share a tester format, but 禾納's files carry an extra
            # "wafer number <n>" line before the dies, so 新潔能's template reads
            # one row too early and picks up that line as a die.
            if self.BIN_COL and to_float(grid.cell(r, self.BIN_COL)) is None and not (
                    # Phenitec writes its bins "12P" / "23F": a die, not a stray row.
                    self.PASS_RULE == "suffix"
                    and re.fullmatch(r"\s*\d+\s*[A-Za-z]\s*", str(grid.cell(r, self.BIN_COL) or ""))):
                junk_rows += 1
            key = self._row_lot(grid, r)
            if key is not None:
                row_lots[key] = row_lots.get(key, 0) + 1
            if self.WAFER_ID_SOURCE == "column" and self.WAFER_ID_COL:
                v = grid.cell(r, self.WAFER_ID_COL)
                if v is not None:
                    wid = self._apply_pattern(v) or str(v).strip()
                    wafer_ids.add(wid)
                    if key is not None:
                        lot_wafers.add((key, wid))
            else:
                w = self._row_wafer(grid, r, file_wafer)
                if w:
                    wafer_ids.add(w)

        product_id = self._meta_value(
            grid, self.PRODUCT_ID_CELL, self.PRODUCT_ID_LABEL,
            self.PRODUCT_ID_COL, self.PRODUCT_ID_PATTERN,
            self.PRODUCT_ID_FILENAME_PATTERN, filepath, self.PRODUCT_ID_SHEET)
        lot_id = self._meta_value(
            grid, self.LOT_ID_CELL, self.LOT_ID_LABEL, self.LOT_ID_COL,
            self.LOT_ID_PATTERN, self.LOT_ID_FILENAME_PATTERN, filepath,
            self.LOT_ID_SHEET)
        lot_id = self._lot_without_own_wafer(lot_id, wafer_ids)

        return {
            # Distinct ids, as template ranking has always read it.
            "wafersDetected": len(wafer_ids),
            # Several lots in one file (Phenitec): their wafers added up - each
            # lot numbers its own from 01. For the upload preview only.
            "lotWafers": len(lot_wafers),
            "diePerWafer": self.FIXED_DIE_COUNT,
            "dataRows": row_count,
            # Rows counted as data that do not look like dies. Used when
            # ranking templates during vendor auto-detection.
            "junkRows": junk_rows,
            "format": self.vendor_code,
            "productId": product_id or None,
            "lotId": lot_id or None,
            "paramNames": param_names,
            "waferIdSource": self.WAFER_ID_SOURCE,
            "waferIds": sorted(wafer_ids)[:50],
            "waferParts": self._wafer_parts(grid, filepath),
            # Lots named row by row (Phenitec), header rows of later blocks
            # left out (they name the column, "LotNo", not a lot).
            "rowLots": [{"product": k[0], "lot": k[1], "rows": n} for k, n in row_lots.items()
                        if n > 1 and k[1] != str(grid.cell(self.HEADER_ROW, self.LOT_ID_COL) or "").strip()],
            "testDate": self._test_date(grid),
            "sheetUsed": grid.sheet_used,
            "sheets": grid.sheets,
            "encoding": grid.encoding,
            "delimiter": grid.delimiter,
        }

    def parse(self, filepath: str) -> ParseResult:
        grid = self._open(filepath)
        self._realign(grid)
        self._follow_row_labels(grid)
        # One section of a file that repeats its table (Phenitec): every row
        # setting moves to that section, and the dies stop where it ends.
        section = getattr(self, "_section", None)
        row_end = grid.n_rows
        if section:
            shift, row_end = section
            for f in self._ROW_FIELDS:
                v = getattr(self, f)
                if v:
                    setattr(self, f, v + shift)
        param_cols = self._param_columns(grid)
        param_names = self._param_names(grid, param_cols)
        param_cols, param_names = self._drop_graded_copies(
            grid, param_cols, param_names)

        # CP spec limits, read through the unit-aware parser.
        cp_specs = []
        # No limit rows: the limits may be a table, one test per row (創圓).
        table = ({} if (self.LOWER_LIMIT_ROW or self.UPPER_LIMIT_ROW)
                 else read_limit_table(grid, self.HEADER_ROW))
        for pname, col in zip(param_names, param_cols):
            unit = grid.cell(self.UNIT_ROW, col) if self.UNIT_ROW else None
            # A format with no limit rows simply yields no limits.
            lower = (to_float(grid.cell(self.LOWER_LIMIT_ROW, col))
                     if self.LOWER_LIMIT_ROW else None)
            upper = (to_float(grid.cell(self.UPPER_LIMIT_ROW, col))
                     if self.UPPER_LIMIT_ROW else None)
            hit = limits_for(table, pname) if table else None
            if hit:
                lower, upper = hit[0], hit[1]
                # The table states each test's unit beside its limits.
                unit = hit[2] if hit[2] is not None else unit
            cp_specs.append(ParsedCpSpec(
                param_name=pname,
                lower_limit=lower,
                upper_limit=upper,
                unit=str(unit).strip() if unit is not None else None,
            ))

        product_id = self._meta_value(
            grid, self.PRODUCT_ID_CELL, self.PRODUCT_ID_LABEL,
            self.PRODUCT_ID_COL, self.PRODUCT_ID_PATTERN,
            self.PRODUCT_ID_FILENAME_PATTERN, filepath, self.PRODUCT_ID_SHEET)
        lot_id = self._meta_value(
            grid, self.LOT_ID_CELL, self.LOT_ID_LABEL, self.LOT_ID_COL,
            self.LOT_ID_PATTERN, self.LOT_ID_FILENAME_PATTERN, filepath,
            self.LOT_ID_SHEET)

        file_wafer = (self._file_wafer_id(grid, filepath)
                      if self.WAFER_ID_SOURCE != "column" else None)
        limit_map = {c.param_name: (c.lower_limit, c.upper_limit) for c in cp_specs
                     if c.lower_limit is not None or c.upper_limit is not None}

        wafers_dict: dict[str, list[ParsedDie]] = {}
        wafer_sheet: dict = {}   # wafer -> the sheet it was read from
        mark_lot_id = None
        test_program = None
        total_rows = 0
        blank_run = 0

        for r in range(self.DATA_START_ROW, row_end + 1):
            if self._row_is_blank(grid, r, param_cols):
                blank_run += 1
                if blank_run >= _BLANK_RUN_LIMIT:
                    break
                continue
            blank_run = 0
            if self._stats_row(grid, r):
                continue      # 廣閎's Pass / Yiled / Max / Min / Mean / Stdv

            if self.WAFER_ID_SOURCE == "column":
                raw = grid.cell(r, self.WAFER_ID_COL) if self.WAFER_ID_COL else None
                if raw is None:
                    # No id on a row that does carry data: keep scanning rather
                    # than truncating the file, but do not invent a wafer.
                    continue
                if self._marker_row(grid, r, param_cols):
                    continue
                wid = self._apply_pattern(raw) or str(raw).strip()
            else:
                wid = self._row_wafer(grid, r, file_wafer)
            if not wid:
                continue
            if grid.row_sheet and wid not in wafer_sheet:
                wafer_sheet[wid] = grid.row_sheet.get(r)

            total_rows += 1
            if mark_lot_id is None:
                mv = grid.cell(r, 3)
                tv = grid.cell(r, 5)
                mark_lot_id = str(mv).strip() if mv is not None else None
                test_program = str(tv).strip() if tv is not None else None

            bin_val = grid.cell(r, self.BIN_COL) if self.BIN_COL else None
            bin_num = to_float(bin_val)
            bin_num = int(bin_num) if bin_num is not None else 0

            if self.PASS_RULE == "limits":
                # 茂矽: no bin; good means every test with a limit is inside it.
                # A missing reading cannot be shown to pass.
                ok = True
                for pname, col in zip(param_names, param_cols):
                    lo_hi = limit_map.get(pname)
                    if not lo_hi:
                        continue
                    v = to_float(grid.cell(r, col))
                    if v is None or (lo_hi[0] is not None and v < lo_hi[0]) or (
                            lo_hi[1] is not None and v > lo_hi[1]):
                        ok = False
                        break
                bin_num = 1 if ok else 0
            # Normalised here, once, rather than taught to every place that
            # reads a bin. The system means "this die is good" by bin 1, and
            # review, yield, SPC and the wafer map all read it that way; a
            # second notion of passing would have to reach all of them.
            if self.PASS_RULE not in ("bin1", "limits") and self.PASS_COL:
                raw = grid.cell(r, self.PASS_COL)
                text = "" if raw is None else str(raw).strip()
                want = self.PASS_VALUE.lower()
                if self.PASS_RULE == "filled":
                    # 大中: the tester stops at the first failing test, so a
                    # die with a reading in the last test passed them all.
                    passed = text != ""
                elif self.PASS_RULE == "suffix":
                    # Phenitec "12P" / "23F": the last letter decides, the
                    # number is the vendor's bin code (kept for a failed die).
                    passed = text.lower().endswith(want)
                    digits = re.match(r"\d+", text)
                    bin_num = int(digits.group()) if digits else 0
                elif self.PASS_RULE == "prefix":
                    passed = text.lower().startswith(want)
                else:
                    # A bin read from Excel is 81.0; the rule says "81".
                    a, b = to_float(text), to_float(want)
                    passed = (a == b) if a is not None and b is not None else text.lower() == want
                # A failing die keeps the vendor's own code, so what it failed
                # for is still on record; only "good" is made to agree.
                bin_num = 1 if passed else (bin_num if bin_num != 1 else 0)
            x_val = grid.cell(r, self.X_COORD_COL) if self.X_COORD_COL else None
            y_val = grid.cell(r, self.Y_COORD_COL) if self.Y_COORD_COL else None

            if (self.vendor_code or "").upper() == "JXW" and getattr(self, "site", None) in JXW_INVALID_DIE_SITES                     and bin_num != 1 and _jxw_invalid_die(
                    grid, r, param_names, param_cols, limit_map):
                # 晶新微: a failed position with no real die on it is left
                # out of the wafer altogether - yield = good / (good + real fails).
                total_rows -= 1
                continue
            electrical = {pname: to_float(grid.cell(r, col))
                          for pname, col in zip(param_names, param_cols)}

            wafers_dict.setdefault((self._row_lot(grid, r), wid), []).append(ParsedDie(
                site_no=None,
                bin=bin_num,
                x_coord=int(to_float(x_val)) if to_float(x_val) is not None else None,
                y_coord=int(to_float(y_val)) if to_float(y_val) is not None else None,
                electrical=electrical,
            ))

        wafer_parts = self._wafer_parts(grid, filepath)
        test_date = self._test_date(grid)
        groups: dict = {}
        for (key, wid), dies in wafers_dict.items():
            groups.setdefault(key, {})[wid] = dies

        def build(key, by_wafer, product, lot):
            import copy
            wafers = [
                ParsedWafer(wafer_id=wid, gross_die=len(dies),
                            bin1_count=sum(1 for d in dies if d.bin == 1), dies=dies)
                for wid, dies in by_wafer.items()
            ]
            for w in (wafers if wafer_sheet else []):   # one sheet per wafer (杰利)
                stated = self._stated_total(grid, filepath, wafer_sheet.get(w.wafer_id))
                # 杰利 (岡山, 2026-12-09): the file lists only its good dies; the
                # fails (13-32 a wafer) are counted in the header's TOTAL but
                # never written out. Yield is GO / TOTAL, as the file states.
                if stated and w.bin1_count == len(w.dies) and len(w.dies) < stated <= len(w.dies) * 1.1:
                    w.gross_die = stated
            specs = copy.deepcopy(cp_specs)
            _magnitude_limits(specs, wafers)
            return ParseResult(
                product_id=product or "",
                lot_id=lot or "",
                mark_lot_id=mark_lot_id,
                test_program=test_program,
                vendor_code=self.vendor_code,
                wafers=wafers,
                cp_specs=specs,
                param_names=param_names,
                total_rows=sum(len(d) for d in by_wafer.values()),
                test_date=test_date,
                wafer_parts=wafer_parts,
            )

        # Phenitec ships one file per day's delivery: several lots and models,
        # each row naming its own. One result per (model, lot), all kept for
        # parse_all; parse returns the first so single-lot callers still work.
        if len(groups) > 1 or (groups and next(iter(groups)) is not None):
            results = [build(k, g, (k[0] if k[0] else product_id), (k[1] if k[1] else lot_id))
                       for k, g in groups.items()]
        else:
            g = next(iter(groups.values()), {})
            lot_id = self._lot_without_own_wafer(lot_id, g.keys())
            results = [build(None, g, product_id, lot_id)]
            results[0].total_rows = total_rows
        self._all_results = results
        return results[0]

    def _sections(self, grid: Grid) -> list[int]:
        """Header rows of a file that repeats its table, first one included.

        Phenitec concatenates one block per device - header, Unit, USL, LSL,
        Cond, then the dies - and each block states its own tests and limits.
        A later row is another header when it repeats the header's first cell
        and carries a label where the tests start."""
        hr = self.HEADER_ROW
        if not hr:
            return [hr]
        key = grid.cell(hr, 1)
        if key is None or not str(key).strip() or to_float(key) is not None:
            return [hr]
        key = str(key).strip()
        starts = [hr]
        for r in range(hr + 1, grid.n_rows + 1):
            v = grid.cell(r, 1)
            if v is not None and str(v).strip() == key:
                t = grid.cell(r, self.ELECTRICAL_START_COL) if self.ELECTRICAL_START_COL else None
                if t is not None and to_float(t) is None:
                    starts.append(r)
        return starts

    def parse_all(self, filepath: str) -> list[ParseResult]:
        """Every lot the file holds - more than one only when each row names
        its own lot (Phenitec), and each block of a repeated table read with
        its own header and limits."""
        grid = self._open(filepath)
        self._realign(grid)
        self._follow_row_labels(grid)
        starts = self._sections(grid) if self.LOT_ID_COL else [self.HEADER_ROW]
        # A spacer after every test (Phenitec): read by the header even when
        # the file has one block, so a block with more tests than the sample
        # is not cut at the sample's columns.
        cols = [int(c) for c in (self.PARAM_COLS or [])]
        spaced = len(cols) > 2 and all(b - a == 2 for a, b in zip(cols, cols[1:]))
        if len(starts) <= 1 and not (spaced and self.LOT_ID_COL):
            first = self.parse(filepath)
            return list(getattr(self, "_all_results", None) or [first])
        base = starts[0]
        merged: dict = {}
        try:
            for i, start in enumerate(starts):
                end = (starts[i + 1] - 1) if i + 1 < len(starts) else grid.n_rows
                self._section = (start - base, end)
                self.parse(filepath)
                for res in self._all_results:
                    if not res.wafers:
                        continue
                    key = (res.product_id, res.lot_id)
                    if key in merged:
                        have = {w.wafer_id for w in merged[key].wafers}
                        merged[key].wafers += [w for w in res.wafers if w.wafer_id not in have]
                        merged[key].total_rows += res.total_rows
                    else:
                        merged[key] = res
        finally:
            self._section = None
        return list(merged.values())


def _magnitude_limits(cp_specs, wafers) -> None:
    """A negative upper limit with no lower one, meant as a size: "|I| <= 80nA".

    莫迅 / 新順微 testers write a negative-bias test's limit with its sign -
    "4 Igss_-20  UpLimit -80.00nA" - over readings of -5.6nA to 0. Read
    literally (reading <= -80nA) every good die fails. Some parts do mean it
    literally (a P-channel Vth "<= -0.5V"), so the good dies decide: the limit
    becomes a lower bound only when they nearly all fail it as written and
    nearly all pass it as a size.
    """
    for spec in cp_specs:
        up = spec.upper_limit
        if spec.lower_limit is not None or up is None or up >= 0:
            continue
        vals = [d.electrical.get(spec.param_name) for w in wafers for d in w.dies if d.bin == 1]
        vals = [v for v in vals if v is not None]
        if len(vals) < 5:
            continue
        literal = sum(1 for v in vals if v <= up) / len(vals)
        as_size = sum(1 for v in vals if v >= up) / len(vals)
        if literal < 0.5 and as_size >= 0.9:
            spec.lower_limit, spec.upper_limit = up, None


def _wafer_after_lot(name: str, lot) -> str | None:
    """The wafer number in a file name that opens with its lot: "<lot>-23..."."""
    lot = str(lot or "").strip()
    if len(lot) < 4 or not name.upper().startswith(lot.upper()) or len(name) <= len(lot) + 1:
        return None
    if name[len(lot)] not in "-_ #.":
        return None
    m = re.match(r"(\d{1,3})(?!\d)", name[len(lot) + 1:])
    return m.group(1) if m else None


_FLAG = re.compile(r"^[Ff]\s+")
# Sites that judge 晶新微's failed dies this way. 岡山 asked for it; 徐州 read
# the same vendor's files and did not, so their yields stay as they were.
JXW_INVALID_DIE_SITES = {"PANJIT"}


def _jxw_invalid_die(grid, row, names, cols, limits) -> bool:
    """晶新微's rule for a failed die that is no die at all (無效管芯), as 岡山
    confirmed it (2026-12-08), only for 晶新微:

      VF "F Over"                                   -> invalid
      |VF| < 0.01                                   -> invalid (nothing there)
      VF flagged F and above twice its upper limit  -> invalid (F 4.070 V on a
                                                       0.85 V limit: open)
      VF flagged F and another test "Over"          -> invalid
      anything else                                 -> a real failure

    "Flagged F" is the tester's own mark that VF is out of spec ("F 3.996 V");
    an unmarked VF is a normal one.
    """
    vf = next(((n, c) for n, c in zip(names, cols)
               if re.sub(r"^\d+\s*", "", str(n)).strip().upper() == "VF"), None)
    if vf is None:
        return False
    raw = grid.cell(row, vf[1])
    text = "" if raw is None else str(raw).strip()
    if not text or "over" in text.lower():
        return "over" in text.lower()
    flagged = bool(_FLAG.match(text))
    value = to_float(_FLAG.sub("", text))
    if value is None:
        return False
    if abs(value) < 0.01:
        return True
    upper = (limits.get(vf[0]) or (None, None))[1]
    if flagged and upper and value > 2 * abs(upper):
        return True
    if flagged:
        for n, c in zip(names, cols):
            if c != vf[1] and "over" in str(grid.cell(row, c) or "").lower():
                return True
    return False
