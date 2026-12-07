"""One cell-grid abstraction over every CP file shape we receive.

The 2026-08 survey (無錫 six vendors + 徐州) turned up .xlsx, .xlsm, .xls, .csv,
comma- and tab-delimited .txt — and metadata that sits at a fixed cell in one
vendor's files but drifts by several rows in another's. Rather than teach each
parser those variations, everything is loaded into a `Grid` that exposes
1-indexed cell access plus label-anchored lookup.
"""
from __future__ import annotations

import csv
import io
import os
import threading
from collections import OrderedDict
import re
from typing import Any, Iterator, Optional

# Encodings to try, in order. CP dumps are mostly ASCII but can carry a stray
# GBK/Big5 byte (a Ω unit symbol, a Chinese operator name).
_ENCODINGS = ("utf-8-sig", "utf-8", "gbk", "big5", "latin-1")


class Grid:
    """A 1-indexed rectangular view of a spreadsheet or delimited text file."""

    def __init__(self, rows: list[list[Any]], sheets: list[str],
                 sheet_used: str, encoding: str | None, delimiter: str | None):
        self._rows = rows
        self.sheets = sheets
        self.sheet_used = sheet_used
        self.encoding = encoding
        self.delimiter = delimiter
        # Row number -> worksheet it came from, set only on a merged grid.
        self.row_sheet: dict[int, str] | None = None

    # --- dimensions ------------------------------------------------------
    @property
    def n_rows(self) -> int:
        return len(self._rows)

    @property
    def n_cols(self) -> int:
        return max((len(r) for r in self._rows), default=0)

    # --- access ----------------------------------------------------------
    def cell(self, row: int, col: int) -> Any:
        """1-indexed cell value. Blank strings normalise to None so every
        caller sees 'empty' the same way regardless of source format."""
        if row < 1 or col < 1 or row > len(self._rows):
            return None
        r = self._rows[row - 1]
        if col > len(r):
            return None
        v = r[col - 1]
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    def row(self, row: int) -> list[Any]:
        if row < 1 or row > len(self._rows):
            return []
        return list(self._rows[row - 1])

    def iter_rows(self, start_row: int = 1) -> Iterator[tuple[int, list[Any]]]:
        for i in range(start_row, len(self._rows) + 1):
            yield i, self._rows[i - 1]

    def head(self, n: int = 40, cols: int = 20) -> list[list[Any]]:
        """Top-left block, for previews and for the layout detector."""
        return [[self.cell(r, c) for c in range(1, cols + 1)]
                for r in range(1, min(n, len(self._rows)) + 1)]

    # --- label-anchored lookup -------------------------------------------
    def find_label(self, text: str, search_rows: int = 80,
                   search_cols: int = 12) -> Optional[tuple[int, int]]:
        """Locate a label cell, case- and punctuation-insensitively.

        Vendors write the same label as "LOT ID:", "Lot number", "批号" —
        matching is loose (normalised substring, either direction) because the
        alternative is a brittle exact match that breaks on a trailing colon.
        """
        needle = _norm(text)
        if not needle:
            return None
        limit = min(search_rows, len(self._rows))

        # Two passes so an exact label always beats a partial one, and so a
        # short cell can never swallow the match: matching in the "cell is
        # contained by the search text" direction let a lone "A" satisfy a
        # search for "Wafer ID" (both normalise into 'waferid'), which returned
        # a neighbouring row's value. Only "cell contains the search text" is
        # allowed now, which still finds "LOT ID:" for "lot id".
        for exact in (True, False):
            for r in range(1, limit + 1):
                for c in range(1, search_cols + 1):
                    v = self.cell(r, c)
                    if not isinstance(v, str):
                        continue
                    hay = _norm(v)
                    if not hay:
                        continue
                    if exact:
                        if hay == needle:
                            return (r, c)
                    elif needle in hay:
                        return (r, c)
        return None

    def label_value(self, text: str, search_rows: int = 80) -> Any:
        """Value belonging to a label: the first non-empty cell to its right,
        falling back to the cell directly below.

        This is what makes 禾纳 parseable — its `wafer number` row moves
        between files because the Bias block above it varies in length, so a
        fixed "row,col" address cannot address it.
        """
        pos = self.find_label(text, search_rows=search_rows)
        if pos is None:
            return None
        r, c = pos
        for cc in range(c + 1, min(c + 8, self.n_cols + 1)):
            v = self.cell(r, cc)
            if v is not None:
                return v
        return self.cell(r + 1, c)


def _norm(s: str) -> str:
    """Fold case, spaces and separator punctuation for label matching."""
    return re.sub(r"[\s:：#\-_.,，、]+", "", str(s)).lower()


def split_sheet_ref(ref: str | None) -> tuple[Optional[str], Optional[str]]:
    """Split "Summary information!A8" into ("Summary information", "A8").

    A tester often states what it tested on one sheet and the dies on another:
    金氏芯 keeps Lot Id and WAFER_ID on its summary page and 13,000 dies on a
    third. Without this the only readings available are the ones on the sheet
    the data happens to live on, so those files import under no model and no lot
    at all — straight into the `*_default` bucket that 徐州's XRW one already
    shows the cost of, holding seventeen unrelated lots.
    """
    if not ref:
        return None, None
    s = str(ref).strip()
    if "!" not in s:
        return None, s or None
    sheet, _, rest = s.partition("!")
    return (sheet.strip() or None), (rest.strip() or None)


def parse_cell_ref(ref: str | None) -> Optional[tuple[int, int]]:
    """Parse a cell reference into (row, col), both 1-indexed.

    Accepts the stored "row,col" form ("4,2") and spreadsheet notation
    ("B4"), since the template UI lets people type either.
    """
    if not ref:
        return None
    _sheet, rest = split_sheet_ref(ref)
    s = (rest or "").strip()
    if not s:
        return None
    if "," in s:
        parts = s.split(",")
        if len(parts) != 2:
            return None
        try:
            r, c = int(parts[0].strip()), int(parts[1].strip())
        except (TypeError, ValueError):
            return None
        return (r, c) if r >= 1 and c >= 1 else None
    m = re.fullmatch(r"([A-Za-z]{1,3})\s*(\d+)", s)
    if not m:
        return None
    letters, digits = m.group(1).upper(), m.group(2)
    col = 0
    for ch in letters:
        col = col * 26 + (ord(ch) - ord("A") + 1)
    row = int(digits)
    return (row, col) if row >= 1 else None


def _sniff_delimiter(text: str) -> str:
    probe = text[:16384]
    return "\t" if probe.count("\t") > probe.count(",") else ","


def _decode(raw: bytes) -> tuple[str, str]:
    for enc in _ENCODINGS:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace"), "latin-1"


def _pick_sheet(names: list[str], selector: str | None) -> str:
    """Resolve a sheet selector. "#2" selects by 1-indexed position; a plain
    string selects by name (case-insensitive). Falling back to a sheet called
    "data", then the first — the historical behaviour."""
    if selector:
        s = selector.strip()
        if s.startswith("#"):
            try:
                idx = int(s[1:]) - 1
            except ValueError:
                idx = -1
            if 0 <= idx < len(names):
                return names[idx]
        for n in names:
            if n.lower() == s.lower():
                return n
    for n in names:
        if n.lower() == "data":
            return n
    return names[0]


# Vendor auto-detection probes every template against the same file, and each
# probe used to re-read it from disk -- seven full reads of a 9,000-row file to
# import it once. The grid is read-only, so the same one can serve every probe.
# Keyed on identity *and* mtime/size so an edited file is never served stale.
_CACHE: "OrderedDict[tuple, Grid]" = OrderedDict()
_CACHE_MAX = 4
_CACHE_LOCK = threading.Lock()


def _cache_key(path: str, sheet_selector, delimiter, max_rows):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.abspath(path), st.st_mtime_ns, st.st_size,
            sheet_selector, delimiter, max_rows)


def _header_key(grid: Grid, row: int) -> tuple:
    """A header row as comparable text, trailing blanks dropped."""
    cells = [None if v is None else str(v).strip().lower() for v in grid.row(row)]
    while cells and not cells[-1]:
        cells.pop()
    return tuple(cells)


def matching_sheets(grid: Grid, path: str, header_row: int | None,
                    delimiter: str | None = None, max_rows: int | None = None) -> list[str]:
    """The other worksheets whose header row reads exactly like `grid`'s.

    Exactly, and non-empty: a summary or counter sheet beside the dies (莫迅's
    "Counter", 祥瑞微's "statistic") has a different header and is left out.
    """
    if not header_row or len(grid.sheets) < 2:
        return []
    want = _header_key(grid, header_row)
    if not any(want):
        return []
    out = []
    for name in grid.sheets:
        if name == grid.sheet_used:
            continue
        try:
            other = open_grid(path, sheet_selector=name, delimiter=delimiter, max_rows=max_rows)
        except Exception:  # noqa: BLE001 — an unreadable sheet is simply not merged
            continue
        if _header_key(other, header_row) == want:
            out.append(name)
    return out


def merge_matching_sheets(grid: Grid, path: str, header_row: int | None,
                          data_start_row: int | None, delimiter: str | None = None,
                          max_rows: int | None = None) -> Grid:
    """`grid` with the data rows of every matching sheet appended.

    For testers that split one wafer across sheets — 广闳's DUT_DATA_PASS and
    DUT_DATA_FAIL. The rows above `data_start_row` (header, limits) come from
    the chosen sheet only. A new Grid is returned: the opened ones are cached
    and shared, so they are never modified.
    """
    others = matching_sheets(grid, path, header_row, delimiter, max_rows)
    if not others or not data_start_row:
        return grid
    rows = [list(r) for r in grid._rows]
    row_sheet = {r: grid.sheet_used for r in range(data_start_row, len(rows) + 1)}
    for name in others:
        # Trailing blank rows would read as the end of the data block, and the
        # appended dies after them would never be reached.
        while rows and not any(v not in (None, "") for v in rows[-1]):
            rows.pop()
        start = len(rows) + 1
        rows.extend(list(r) for r in open_grid(path, sheet_selector=name, delimiter=delimiter,
                                               max_rows=max_rows)._rows[data_start_row - 1:])
        for r in range(start, len(rows) + 1):
            row_sheet[r] = name
    merged = Grid(rows, grid.sheets, grid.sheet_used, grid.encoding, grid.delimiter)
    merged.merged_sheets = [grid.sheet_used] + others
    # 杰利 keeps one wafer per sheet; the wafer id is read off the sheet name.
    merged.row_sheet = row_sheet
    return merged


def open_grid(path: str, sheet_selector: str | None = None,
              delimiter: str | None = None, max_rows: int | None = None) -> Grid:
    """Load any supported CP file into a Grid.

    `delimiter` is "tab"/"comma" to force one, or None to sniff.
    `max_rows` caps the load for preview/detection work.

    Recently opened grids are reused; see `_CACHE`.
    """
    key = _cache_key(path, sheet_selector, delimiter, max_rows)
    if key is not None:
        with _CACHE_LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                return hit

    grid = _open_grid_uncached(path, sheet_selector, delimiter, max_rows)

    if key is not None:
        with _CACHE_LOCK:
            _CACHE[key] = grid
            _CACHE.move_to_end(key)
            while len(_CACHE) > _CACHE_MAX:
                _CACHE.popitem(last=False)
    return grid


def _open_grid_uncached(path: str, sheet_selector: str | None = None,
                        delimiter: str | None = None,
                        max_rows: int | None = None) -> Grid:
    ext = os.path.splitext(path)[1].lower()

    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        def _read(read_only: bool) -> tuple[list[list[Any]], list[str], str]:
            wb = openpyxl.load_workbook(path, data_only=True, read_only=read_only)
            try:
                name = _pick_sheet(wb.sheetnames, sheet_selector)
                ws = wb[name]
                # Read-only mode trusts the workbook's stored <dimension>.
                # Some writers emit "A1" regardless of content, which made a
                # real 280 KB vendor file look like a single empty cell.
                if read_only and getattr(ws, "reset_dimensions", None):
                    if (ws.max_row or 0) <= 1 and (ws.max_column or 0) <= 1:
                        ws.reset_dimensions()
                out: list[list[Any]] = []
                for i, r in enumerate(ws.iter_rows(values_only=True)):
                    if max_rows is not None and i >= max_rows:
                        break
                    out.append(list(r))
                return out, list(wb.sheetnames), name
            finally:
                wb.close()

        rows, sheets, name = _read(True)
        if not any(any(v is not None for v in r) for r in rows):
            # Still nothing: the streaming reader cannot recover this file.
            # Fall back to a full parse, which rebuilds dimensions itself.
            rows, sheets, name = _read(False)
        return Grid(rows, sheets, name, None, None)

    if ext == ".dbf":
        rows = _read_dbf(path, max_rows)
        return Grid(rows, ["-"], "-", None, None)

    if ext == ".xls" and not _is_ole2(path):
        # 茂矽's NP92384.raw.xls is tab-delimited text under an .xls name;
        # xlrd refuses it outright. Read it for what it is.
        ext = ".txt"

    if ext == ".xls":
        # Legacy BIFF; pandas+xlrd reads it without a conversion round-trip.
        import pandas as pd
        try:
            sheets = pd.read_excel(path, sheet_name=None, header=None, engine="xlrd")
        except Exception as exc:  # noqa: BLE001
            # 創圓's workbooks declare a stream size their own writer did not
            # keep to; xlrd refuses them as "corrupt?" though Excel opens them.
            if "corrupt" not in str(exc):
                raise
            sheets = _read_xls_leniently(path)
        names = list(sheets)
        name = _pick_sheet(names, sheet_selector)
        df = sheets[name]
        if max_rows is not None:
            df = df.head(max_rows)
        rows = df.where(df.notna(), None).values.tolist()
        return Grid(rows, names, name, None, None)

    # .csv / .txt / anything delimited
    with open(path, "rb") as f:
        raw = f.read()
    text, enc = _decode(raw)
    if delimiter == "tab":
        delim = "\t"
    elif delimiter == "comma":
        delim = ","
    else:
        delim = _sniff_delimiter(text)
    rows = []
    for i, r in enumerate(csv.reader(io.StringIO(text), delimiter=delim)):
        if max_rows is not None and i >= max_rows:
            break
        rows.append(r)
    return Grid(rows, ["-"], "-", enc, "tab" if delim == "\t" else "comma")


SUPPORTED_EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv", ".txt", ".dbf")


def _read_xls_leniently(path: str) -> dict:
    """Read a legacy workbook whose container xlrd rejects.

    The Workbook stream itself is intact; only the compound-file bookkeeping
    is off. olefile is tolerant of that, and xlrd reads the bare stream.
    """
    import olefile
    import pandas as pd
    import xlrd
    with olefile.OleFileIO(path) as ole:
        name = "Workbook" if ole.exists("Workbook") else "Book"
        data = ole.openstream(name).read()
    book = xlrd.open_workbook(file_contents=data)
    out = {}
    for sh in book.sheets():
        rows = [sh.row_values(r) for r in range(sh.nrows)]
        df = pd.DataFrame(rows).replace("", None)
        out[sh.name] = df
    return out


def _is_ole2(path: str) -> bool:
    """True for a real legacy Excel workbook (an OLE2 compound file)."""
    try:
        with open(path, "rb") as f:
            return f.read(8) == bytes.fromhex("d0cf11e0a1b11ae1")
    except OSError:
        return False


def _read_dbf(path: str, max_rows: int | None = None) -> list[list[Any]]:
    """Read a dBase III/IV table: one header row of field names, then records.

    璟茂 ships its CP data as .dbf (SK268218-01-01.dbf). The format is simple
    and fixed-width, so it is read here rather than adding a dependency.
    Numeric fields come back as numbers, everything else as trimmed text;
    deleted records are skipped.
    """
    import struct
    with open(path, "rb") as f:
        head = f.read(32)
        if len(head) < 32:
            return []
        n_records, header_len, record_len = struct.unpack("<IHH", head[4:12])
        fields = []
        while True:
            desc = f.read(32)
            if not desc or desc[0] == 0x0D:
                break
            name = desc[:11].split(bytes(1), 1)[0].decode("latin-1").strip()
            ftype = chr(desc[11])
            length = desc[16]
            fields.append((name, ftype, length))
        f.seek(header_len)
        rows: list[list[Any]] = [[name for name, _, _ in fields]]
        for _ in range(n_records):
            if max_rows is not None and len(rows) >= max_rows:
                break
            rec = f.read(record_len)
            if len(rec) < record_len:
                break
            if rec[:1] == b"*":
                continue
            pos, row = 1, []
            for _, ftype, length in fields:
                raw = rec[pos:pos + length]
                pos += length
                text, _ = _decode(raw)
                text = text.strip()
                if ftype in ("N", "F") and text:
                    try:
                        num = float(text)
                        row.append(int(num) if num.is_integer() and "." not in text else num)
                        continue
                    except ValueError:
                        pass
                row.append(text or None)
            rows.append(row)
    return rows


def is_supported(filename: str) -> bool:
    return os.path.splitext(filename)[1].lower() in SUPPORTED_EXTENSIONS
