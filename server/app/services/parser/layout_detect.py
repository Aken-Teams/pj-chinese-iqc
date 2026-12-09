"""Rule-based layout detection for CP files (the L1 stage).

Derived from a survey of every real sample we hold: six 無錫 suppliers plus
徐州's production dump. Two things that survey established shape this module:

1. Structure alone finds the data block and the column roles reliably.
2. Structure alone CANNOT tell a spec-limit row from a row that merely looks
   like one. `TEST NUMBER`, `Test#`, `Average`, `STDEV`, `MinData`/`MaxData` are
   all sparse numeric rows sitting above the data that pair up under a
   greater-than test exactly the way LOWER/UPPER limits do. Four of eight files
   were mis-detected that way. Only the label text separates them, so the row
   hints below are load-bearing, not a nicety.

Every field comes back as a `Candidate` carrying a confidence and a plain
sentence of evidence, so the template UI can show why a guess was made and
flag the low-confidence ones instead of silently committing to them.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Optional

from .grid import Grid
from .measure import parse_measure

MAX_SCAN_ROWS = 120      # header/metadata region worth searching
# How far down the die block may start. Searched further than the header
# region because a tester can put a long summary first: 天狼芯's STS8202 dump
# (無錫, 2026-12) has 140-odd rows of site and bin statistics, and its dies
# start at row 167. Scanning 120 rows, the 13-row bin table was the longest
# numeric block in view and was taken for the data.
DATA_SCAN_ROWS = 400
MAX_SCAN_COLS = 60
_MIN_DATA_RUN = 4        # consecutive similar rows before we call it "data"
_BRIDGE_ROWS = 3         # unlike rows a die block may run through (unmeasured dies)
_BRIDGE_MIN_RUN = 8      # ...only between two runs at least this long
# How far above the data block to look for headers and limit rows. 天狼芯
# stacks six Bias rows plus a statistics block between its header (r15) and
# its data (r37), so a short lookback misses the header entirely.
HEADER_LOOKBACK = 32


# --- label vocabulary ---------------------------------------------------
# Written as regexes over a normalised (lowercased, punctuation-stripped) form.
def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts))


# "UpLimit"/"LowLimit" (莫迅) before "^max$"/"^min$": the same file has Min
# and Max statistics rows below its limits, and those were being chosen.
UPPER_LIMIT_HINTS = _rx(
    r"upperlimit", r"uplimit", r"maxlimit", r"specmax", r"^max$", r"^limitu$", r"^usl$",
    r"上限", r"規格上限", r"规格上限", r"最大值?限",
)
LOWER_LIMIT_HINTS = _rx(
    r"lowerlimit", r"lowlimit", r"minlimit", r"specmin", r"^min$", r"^limitl$", r"^lsl$",
    r"下限", r"規格下限", r"规格下限", r"最小值?限",
)
# Rows that mimic limit rows and must never be chosen as one.
NOT_A_LIMIT_HINTS = _rx(
    r"testnumber", r"test#", r"testno", r"measureitem", r"itemno",
    r"average", r"^ave$", r"^avg$", r"stdev", r"stdef", r"sigma",
    r"mindata", r"maxdata", r"^count$", r"^sum$", r"yield",
    # 杰利 prints GO: / NG: pass and fail counts above its dies.
    r"^go$", r"^ng$",
    r"平均", r"標準差", r"标准差", r"測項編號", r"测项编号",
    r"^median$", r"中位數", r"中位数",
)
# A Median row beside Max / Min rows makes them statistics, not limits.
# Only Median: 世界先进 has real Max / Min limit rows with Average / STDEV
# statistics below them, so those words prove nothing.
STATS_BLOCK_HINTS = _rx(r"^median$", r"中位數", r"中位数")
UNIT_HINTS = _rx(r"^unit$", r"limitunit", r"^units$", r"單位", r"单位")
# Auxiliary rows that sit among the header rows but never name the parameters.
NOT_A_HEADER_HINTS = _rx(r"^bias", r"limitunit", r"^unit", r"^testnumber",
                         r"^measureitem", r"偏壓", r"偏压")
PARAM_HEADER_HINTS = _rx(r"itemname", r"parametername", r"^parameter$", r"^item$",
                         r"測項", r"测项", r"參數名", r"参数名")
WAFER_HINTS = _rx(r"wafer", r"wfr", r"^slice$", r"片號", r"片号", r"晶圓", r"晶圆")
# "soft bin" and "hard bin" are what a tester calls the two it keeps, and
# neither starts with "bin": 金氏芯's SOFT_BIN was missed and the detector took
# SITE_NUM instead, which happens to be 1 everywhere — a 100% yield on the
# strength of a column that is not a bin at all.
# "SW_BIN" (广闳) normalises to "swbin", which none of the others match.
BIN_HINTS = _rx(r"^bin", r"bincode", r"^hbin$", r"^sbin$", r"^swbin$", r"^hwbin$",
                r"soft_?bin", r"hard_?bin", r"bin_?no", r"_bin$",
                r"分箱", r"分選", r"分选")
X_HINTS = _rx(r"^x$", r"^xcord$", r"^xcoord$", r"xaxis", r"^xpos$", r"x座標", r"x坐标")
Y_HINTS = _rx(r"^y$", r"^ycord$", r"^ycoord$", r"yaxis", r"^ypos$", r"y座標", r"y坐标")
LOT_HINTS = _rx(r"^lotid$", r"lotname", r"lotnumber", r"^lotno$", r"^lot$", r"批號", r"批号")
PRODUCT_HINTS = _rx(r"productid", r"devicename", r"^device$", r"^product$",
                    r"partname", r"型號", r"型号", r"品名")


def _norm(s: Any) -> str:
    """Fold a label for matching: lowercase, strip spaces and separators."""
    return re.sub(r"[\s:：#\-_.,，、()（）]+", "", str(s)).lower()


@dataclass
class Candidate:
    """One detected field, with why."""
    value: Any
    confidence: float
    evidence: str
    source: str = "rule"     # rule | ai | user

    def as_dict(self) -> dict:
        return {"value": self.value, "confidence": round(self.confidence, 2),
                "evidence": self.evidence, "source": self.source}


@dataclass
class LayoutDetection:
    fields: dict[str, Optional[Candidate]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def value(self, name: str) -> Any:
        c = self.fields.get(name)
        return c.value if c else None

    def as_dict(self) -> dict:
        return {
            "fields": {k: (v.as_dict() if v else None) for k, v in self.fields.items()},
            "warnings": self.warnings,
            "missing": self.missing,
        }


# --- row/column primitives ---------------------------------------------
def _is_text(v: Any) -> bool:
    """A cell that is genuinely a label, not a number.

    The isinstance check alone is not enough: in a CSV or .txt every cell is a
    string, so "5.4734E1" would otherwise count as a label and let a statistics
    row masquerade as the header row.
    """
    return isinstance(v, str) and parse_measure(v).value is None


def _row_texts(grid: Grid, row: int, max_col: int) -> list[str]:
    """Every label cell in a row. Labels are not always in column A — 徐州's
    JJW dump keeps `LOWER LIMIT` in column 14."""
    out = []
    for c in range(1, max_col + 1):
        v = grid.cell(row, c)
        if _is_text(v):
            out.append(v)
    return out


def _row_matches(grid: Grid, row: int, max_col: int, pattern: re.Pattern) -> Optional[str]:
    for t in _row_texts(grid, row, max_col):
        if pattern.search(_norm(t)):
            return t
    return None


def _signature(grid: Grid, row: int, max_col: int) -> str:
    out = []
    for c in range(1, max_col + 1):
        v = grid.cell(row, c)
        if v is None:
            out.append("-")
        else:
            out.append("n" if parse_measure(v).value is not None else "s")
    return "".join(out)


def _numeric_ratio(sig: str) -> float:
    filled = [ch for ch in sig if ch != "-"]
    return (sig.count("n") / len(filled)) if filled else 0.0


# --- detection stages ---------------------------------------------------
def _overlap_similarity(a: str, b: str) -> float:
    """How alike two row signatures are, counting only where both have a value.

    A failed die reports blanks where a passing one reports numbers, so by
    column-for-column comparison it looks like a different kind of row
    altogether — 捷捷微's fails scored 0.52 against their own neighbours and
    broke the data block into pieces. Ignoring the holes, the same rows score
    0.96, while the statistics block above still scores 0.51: the measure
    separates "same table, missing values" from "different table", which is the
    distinction that was wanted all along.
    """
    pairs = [(x, y) for x, y in zip(a, b) if x != '-' and y != '-']
    return (sum(x == y for x, y in pairs) / len(pairs)) if pairs else 0.0


def _filled(sig: str) -> int:
    return sum(1 for c in sig if c != '-')


def _detect_data_start(grid: Grid, sigs: list[str], max_col: int) -> Optional[Candidate]:
    """Longest run of rows sharing a numeric-dominant type signature.

    Using the longest run (not the first) is what keeps the statistics block
    that sits above the data — 世界先进 rows 25-28 — from winning.

    A run starts on a numeric-dominant row but continues through rows that are
    merely sparser, because that is what a failed die is. The sparse row still
    has to look like the same table where it has values at all, and to carry
    enough of them that a nearly-empty separator cannot join.
    """
    runs: list[tuple[int, int, str]] = []     # (first row, row after, signature)
    r = 1
    while r <= len(sigs):
        if _numeric_ratio(sigs[r - 1]) < 0.5:
            r += 1
            continue
        base = sigs[r - 1]
        floor = max(2, _filled(base) // 3)
        run = r + 1
        while run <= len(sigs)                 and _filled(sigs[run - 1]) >= floor                 and _overlap_similarity(sigs[run - 1], base) > 0.85:
            run += 1
        runs.append((r, run, base))
        r = max(run, r + 1)

    # A die the tester did not measure writes text in its value columns —
    # 绿星's "Untest" across a whole row — and cuts one die block in two. Two
    # long runs of the same table with only a row or three between them are one
    # block. Both must be long: a pair of limit rows is never joined to the dies
    # across the header between them.
    merged: list[tuple[int, int, str]] = []
    for run in runs:
        if merged:
            first, after, base = merged[-1]
            if (run[0] - after <= _BRIDGE_ROWS
                    and after - first >= _BRIDGE_MIN_RUN and run[1] - run[0] >= _BRIDGE_MIN_RUN
                    and _overlap_similarity(run[2], base) > 0.85):
                merged[-1] = (first, run[1], base)
                continue
        merged.append(run)

    best_len, best_at = 0, None
    for first, after, _ in merged:
        if after - first > best_len:
            best_len, best_at = after - first, first
    if best_at is None or best_len < _MIN_DATA_RUN:
        return None
    conf = 0.95 if best_len >= 20 else 0.8 if best_len >= 8 else 0.6
    return Candidate(best_at, conf,
                     f"第 {best_at} 列起有 {best_len} 列型態一致的數值資料")


def _similarity(a: str, b: str) -> float:
    n = max(len(a), len(b))
    if not n:
        return 0.0
    return sum(x == y for x, y in zip(a, b)) / n


def _detect_limit_rows(grid: Grid, sigs: list[str], data_start: int,
                       max_col: int) -> tuple[Optional[Candidate], Optional[Candidate], list[str]]:
    """Find the spec upper/lower rows above the data block.

    Labelled rows win outright. Only if no label is found do we fall back to
    comparing sparse numeric rows pairwise — and rows whose label marks them as
    a test index or a statistic are excluded from that fallback entirely.
    """
    warnings: list[str] = []
    window = range(max(1, data_start - HEADER_LOOKBACK), data_start)

    labelled_upper = labelled_lower = None
    excluded: set[int] = set()
    for r in window:
        if _row_matches(grid, r, max_col, NOT_A_LIMIT_HINTS) or _formula_row(grid, r, max_col):
            excluded.add(r)
            continue
        if labelled_upper is None:
            hit = _row_matches(grid, r, max_col, UPPER_LIMIT_HINTS)
            if hit:
                labelled_upper = Candidate(r, 0.97, f'第 {r} 列標示「{hit}」')
                continue
        if labelled_lower is None:
            hit = _row_matches(grid, r, max_col, LOWER_LIMIT_HINTS)
            if hit:
                labelled_lower = Candidate(r, 0.97, f'第 {r} 列標示「{hit}」')

    # 大中 prints Median / Max / Min of each column above its dies: "Max" and
    # "Min" there are what the wafer measured, not what it must meet.
    medians = [r for r in window if _row_matches(grid, r, max_col, STATS_BLOCK_HINTS)]
    if medians:
        for cand in ("upper", "lower"):
            c = labelled_upper if cand == "upper" else labelled_lower
            if c is not None and min(abs(c.value - m) for m in medians) <= 2:
                txt = _norm(grid.cell(c.value, 1) or "")
                if txt in ("max", "min"):
                    excluded.add(c.value)
                    if cand == "upper":
                        labelled_upper = None
                    else:
                        labelled_lower = None

    if labelled_upper and labelled_lower:
        return labelled_upper, labelled_lower, warnings

    # 創圓: limits in a table, one test per row (ITEM | … | L-LIM | H-LIM).
    # The pairwise fallback below took two of its rows for limit rows. Leave
    # the rows unset; the parser reads the table itself.
    if not labelled_upper and not labelled_lower:
        from .limit_table import read_limits
        if read_limits(grid, data_start):
            warnings.append("規格寫在直式表格（每個測項一列），會依測項名稱自動對應上下限")
            return None, None, warnings

    # Structural fallback: pair sparse numeric rows and let magnitude decide.
    cands = [r for r in window
             if r not in excluded
             and 0 < sigs[r - 1].count("n") < max_col * 0.9
             and _numeric_ratio(sigs[r - 1]) > 0.3]
    best = None
    for i, a in enumerate(cands):
        for b in cands[i + 1:]:
            gt = lt = 0
            for c in range(1, max_col + 1):
                va = parse_measure(grid.cell(a, c)).value
                vb = parse_measure(grid.cell(b, c)).value
                if va is None or vb is None or va == vb:
                    continue
                gt += va > vb
                lt += va < vb
            total = gt + lt
            if total >= 3 and max(gt, lt) / total > 0.85:
                upper, lower = (a, b) if gt > lt else (b, a)
                if best is None or total > best[2]:
                    best = (upper, lower, total)

    if best:
        upper_row, lower_row, votes = best
        conf = 0.55 if votes < 6 else 0.65
        note = f"依 {votes} 個欄位的數值大小推斷（無標籤可佐證）"
        upper = labelled_upper or Candidate(upper_row, conf, note)
        lower = labelled_lower or Candidate(lower_row, conf, note)
        warnings.append("上下限行沒有明確標籤，請確認是否為規格值而非統計值")
        return upper, lower, warnings

    if labelled_upper or labelled_lower:
        warnings.append("只找到單邊規格限值行")
    return labelled_upper, labelled_lower, warnings


# "6 KV", "29 K", and the grading bands beside them, "10 100-120".
_NUMBERED_NAME = re.compile(r"^\s*\d{1,3}\s+\S*[A-Za-z-]")


def detect_param_cols(grid: Grid, header_row: Optional[int], elec_start: Optional[int],
                      max_col: int) -> Optional[list[int]]:
    """Electrical columns when the header skips columns between them.

    Phenitec writes VBE, (blank), BVCEO, (blank), BVCBO …: the parser's default
    scan stops at the first blank header cell and read one parameter of
    seventeen. Returned only when there are such gaps; otherwise None and the
    default scan applies, exactly as before.
    """
    if not header_row or not elec_start:
        return None
    last = max(max_col, grid.n_cols or 0)
    # 徐州's JXW numbers its tests "4 BVCBO1", "7 BVCEO" - and two of them,
    # "6 KV" and "29 K", read as a value (6 kV, 29 thousand). When the row's
    # names are numbered like that, a cell in the same form is a name too.
    cells = [grid.cell(header_row, c) for c in range(elec_start, last + 1)]
    named = [v for v in cells if _is_text(v)]
    numbered = len(named) >= 4 and sum(bool(_NUMBERED_NAME.match(str(v))) for v in named) >= 0.8 * len(named)
    cols, blanks, gaps = [], 0, False
    for c in range(elec_start, last + 1):
        v = grid.cell(header_row, c)
        if _is_text(v) or (numbered and isinstance(v, str) and _NUMBERED_NAME.match(v)):
            if blanks and cols:
                gaps = True
            cols.append(c)
            blanks = 0
        else:
            blanks += 1
            if blanks > 1:
                break
    return cols if gaps and len(cols) >= 2 else None


DIE_ID_WAFER_PATTERN = r"^(\d{1,3})_\d+$"
_DIE_ID = re.compile(DIE_ID_WAFER_PATTERN)


def _die_id_wafer(grid: Grid, data_start: int) -> Optional[str]:
    """Evidence that column 1 names each die as <wafer>_<die> ("01_1").

    茂矽 lists 25 wafers in one file this way, and 大中 its one. Returns the
    reason when most rows match and more than one die per wafer is present.
    """
    vals = [str(grid.cell(r, 1)).strip() for r in range(data_start, min(grid.n_rows, data_start + 300) + 1)
            if grid.cell(r, 1) not in (None, "")]
    if len(vals) < 20:
        return None
    hits = [m.group(1) for m in (_DIE_ID.match(v) for v in vals) if m]
    if len(hits) < len(vals) * 0.8:
        return None
    return f"第 1 欄是「片號_序號」（例：{vals[0]}），取底線前為片號"


def _id_block_end(cols: list[int], gap: int = 3) -> int:
    """Last column of the id block that opens the table.

    Id columns sit together, but not always only at the front: 璟茂's .dbf
    has BINNO in column 3 and X/Y in columns 32-33, after thirty measurements.
    Taking the furthest one put the electrical start past the end of the table.
    """
    end = 0
    for c in cols:
        if end and c - end > gap:
            break
        end = c
    # 茂矽 names only X / Y, in columns 11-12 after the measurements: there is
    # no id block in front, and the measurements start at the left.
    if cols and cols[0] > 4:
        return 0
    return end


def _formula_row(grid: Grid, row: int, max_col: int) -> bool:
    """A row whose values are spreadsheet formulas kept as text.

    大中's FA67 CSV labels two rows Max / Min, and every cell after the label
    reads "=MAX(B13:B3708)": a statistic someone meant Excel to compute, not a
    spec limit. Chosen as the limit rows, they also hid the electrical block.
    """
    vals = [grid.cell(row, c) for c in range(2, max_col + 1)]
    texts = [str(v).strip() for v in vals if v is not None and str(v).strip()]
    return len(texts) >= 2 and sum(t.startswith("=") for t in texts) >= len(texts) * 0.6


# Labels of a per-test statistics table: "Item | Count | Min | Max | Avg | Sigma".
_STAT_HEADER_WORDS = {"count", "min", "max", "avg", "average", "ave", "sigma",
                      "stdev", "std", "mean"}


def _is_stats_header(labels: set[str]) -> bool:
    """杰利 summarises each test in a table whose header out-counts the real
    die header below it; it must not be taken for the parameter row."""
    return len(labels & _STAT_HEADER_WORDS) >= 3


def _header_candidates(grid: Grid, data_start: int, max_col: int) -> list[tuple[int, int]]:
    """Rows above the data ranked by how many distinct labels they carry.

    Computed without knowing the electrical start column, because that column
    can only be located once the id columns are known — and those are named in
    the header.
    """
    out = []
    for r in range(max(1, data_start - HEADER_LOOKBACK), data_start):
        labels = {_norm(t) for t in _row_texts(grid, r, max_col)}
        if len(labels) < 2:
            continue
        # Bias / Unit / Test-number rows carry one entry per parameter and can
        # out-count the real header row (天狼芯 has six Bias rows), so drop them.
        if _row_matches(grid, r, max_col, NOT_A_HEADER_HINTS):
            continue
        if _is_stats_header(labels):
            continue
        score = len(labels)
        if _row_matches(grid, r, max_col, PARAM_HEADER_HINTS):
            score += 100  # an explicit "Parameter Name" label settles it
        out.append((r, score))
    out.sort(key=lambda x: (-x[1], -x[0]))
    return out


def _label_id_columns(grid: Grid, header_rows: list[int],
                      max_col: int) -> dict[str, tuple[int, int, str]]:
    """Locate wafer/bin/X/Y columns by their header text, scanning full width."""
    found: dict[str, tuple[int, int, str]] = {}
    for hrow in header_rows:
        for c in range(1, max_col + 1):
            v = grid.cell(hrow, c)
            if not _is_text(v):
                continue
            n = _norm(v)
            for key, pat in (("wafer_id_col", WAFER_HINTS), ("bin_col", BIN_HINTS),
                             ("x_coord_col", X_HINTS), ("y_coord_col", Y_HINTS)):
                if key not in found and pat.search(n):
                    found[key] = (c, hrow, str(v))
    return found


def _detect_electrical_start(grid: Grid, upper: Optional[Candidate],
                             lower: Optional[Candidate], max_col: int,
                             after_col: int = 0) -> Optional[Candidate]:
    """First column past the id block that carries a spec limit.

    `after_col` matters because id columns can carry limits too: 世界先进 gives
    Site#/Bin#/X/Y their own Max/Min values, so "first column with a limit"
    lands on column 2 instead of the real electrical start at column 6.
    Limit-less columns after the id block (东部高科's two PSCAN columns) are
    still skipped, which is the judgement a human makes by hand today.
    """
    rows = [c.value for c in (upper, lower) if c]
    if not rows:
        return None
    for c in range(after_col + 1, max_col + 1):
        if any(parse_measure(grid.cell(r, c)).value is not None for r in rows):
            why = f"第 {c} 欄是第一個有規格限值的欄位"
            if after_col:
                why += f"（已跳過第 {after_col} 欄以前的 ID 欄位）"
            return Candidate(c, 0.85, why)
    return None


def _is_key_value_row(grid: Grid, row: int, max_col: int) -> bool:
    """A row of "label  value" pairs with gaps between them — file metadata,
    not a header naming columns.

    莫迅 writes "Product | MMP7205R | … | Lot Number | L03499" and
    "Test Program | … | WaferId | 1" above its die table. Read as headers they
    named column 6 the wafer and the lot, which pushed the electrical start one
    column right and read a measurement as the wafer id. A header row names
    columns side by side — at least three in a row; a metadata row is pairs
    with gaps between them. (Counting density instead caught 东部高科's real
    id header, WAFER ID | BIN | XCORD | YCORD with one stray cell far right.)
    """
    filled = [c for c in range(1, max_col + 1) if grid.cell(row, c) is not None]
    if len(filled) < 2:
        return False
    # One pair alone: "LOT ID: | CGMAB1-01". The colon says label, not header.
    if len(filled) == 2 and str(grid.cell(row, filled[0])).rstrip().endswith((":", "：")):
        return True
    runs, longest, prev, cur = 0, 0, None, 0
    for c in filled:
        cur = cur + 1 if prev is not None and c == prev + 1 else 1
        if cur == 1:
            runs += 1
        longest = max(longest, cur)
        prev = c
    return runs >= 2 and longest <= 2


def _electrical_start_by_data(grid: Grid, data_start: int, after_col: int,
                              max_col: int) -> Optional[Candidate]:
    """The first column past the id block whose values are measurements.

    For files with no limit rows at all — 广闳's DUT_DATA_PASS sheet has a
    header and the dies, nothing between — so the "first column with a limit"
    rule has nothing to go on. A measurement column carries fractional values
    (1.8542, 13.88); id and counter columns beside it are whole numbers
    (DATA_NUM: 10 on every die) or text (DUT_PASS: True). Only offered when
    the id columns were found by their labels, so there is a block to be past.
    """
    if not data_start:
        return None
    # No labelled id columns (大中 FA67: die ids like "01_1" in column 1 with
    # no header naming them): scan from the first column, but ask more of the
    # evidence, since nothing marks where the id block ends.
    need = 0.5 if after_col else 0.7
    sample = range(data_start, min(grid.n_rows, data_start + 50) + 1)
    for c in range(after_col + 1, max_col + 1):
        values = [parse_measure(grid.cell(r, c)).value for r in sample]
        nums = [v for v in values if v is not None]
        if len(nums) >= 5 and sum(1 for v in nums if v != int(v)) >= len(nums) * need:
            return Candidate(c, 0.7, f"第 {c} 欄起是帶小數的量測值（檔案沒有上下限列可依據）")
    return None


def _split_header_rows(grid: Grid, candidates: list[tuple[int, int]],
                       elec_start: Optional[int],
                       max_col: int, data_start: Optional[int] = None,
                       ) -> tuple[Optional[Candidate], Optional[Candidate]]:
    """Separate the parameter-name row from an id-column header row.

    东部高科 splits them: r10 names the parameters (all at/after the electrical
    start), r14 names WAFER ID/BIN/XCORD/YCORD (all before it). Most vendors use
    one row for both, in which case only the parameter row comes back.
    """
    if not candidates:
        return None, None
    if not elec_start:
        r, score = candidates[0]
        return Candidate(r, 0.6, f"第 {r} 列含 {score} 個標題文字"), None

    param_row = param_score = None
    id_row = id_score = None
    # A parameter name sits over a column that holds data. 杰利's summary row
    # ("Label4 … TOTAL | BIN1 | BIN2 …") carries more text than the die header
    # but over columns the dies leave empty; counting only columns with data
    # under them lets the real header win.
    if data_start:
        data_cols = {c for c in range(elec_start, max_col + 1)
                     if any(grid.cell(r, c) is not None
                            for r in range(data_start, min(grid.n_rows, data_start + 5) + 1))}
    else:
        data_cols = set(range(elec_start, max_col + 1))
    for r, _ in candidates:
        after = {_norm(grid.cell(r, c)) for c in range(elec_start, max_col + 1)
                 if c in data_cols and _is_text(grid.cell(r, c))}
        before = {_norm(grid.cell(r, c)) for c in range(1, elec_start)
                  if _is_text(grid.cell(r, c))}
        if len(after) >= 2 and (param_score is None or len(after) > param_score):
            param_row, param_score = r, len(after)
        # Dominated by labels before the electrical block, rather than free of
        # them after it: 东部高科's id header row carries one stray cell out to
        # the right, and demanding a completely empty tail handed the role to a
        # metadata row instead.
        if len(before) >= 2 and len(before) > len(after) \
                and not _is_key_value_row(grid, r, max_col) \
                and (id_score is None or len(before) > id_score):
            id_row, id_score = r, len(before)

    param = None
    if param_row:
        hint = _row_matches(grid, param_row, max_col, PARAM_HEADER_HINTS)
        conf = 0.95 if hint else 0.8
        why = (f'第 {param_row} 列標示「{hint}」，' if hint else "")
        param = Candidate(param_row, conf, f"{why}含 {param_score} 個相異參數名稱")
    ident = None
    if id_row and id_row != param_row:
        ident = Candidate(id_row, 0.75,
                          f"第 {id_row} 列只在電性欄之前有標題文字（ID 欄標題）")
    return param, ident


def _column_profile(grid: Grid, col: int, data_start: int, sample_to: int) -> dict:
    vals = [grid.cell(r, col) for r in range(data_start, sample_to + 1)]
    filled = [v for v in vals if v is not None]
    nums = [parse_measure(v).value for v in filled]
    nums = [n for n in nums if n is not None]
    runs = 0
    prev = object()
    for v in filled:
        if v != prev:
            runs += 1
            prev = v
    return {
        "n": len(filled),
        "distinct": len(set(map(str, filled))),
        "runs": runs,
        "all_numeric": len(nums) == len(filled) and bool(filled),
        "all_int": bool(nums) and all(float(x).is_integer() for x in nums),
        "nums": nums,
    }


_PLACEHOLDER = _rx(r"^no\s*data$", r"^n/?a$", r"^none$", r"^null$",
                   r"^-+$", r"^無資料$", r"^无数据$")


def _looks_placeholder(grid: Grid, col: int, data_start: int,
                       sample_to: int) -> bool:
    """Whether a column is the tester's way of saying nothing was measured."""
    seen = 0
    for r in range(data_start, min(sample_to, data_start + 60)):
        v = grid.cell(r, col)
        if v in (None, ""):
            continue
        seen += 1
        if not _PLACEHOLDER.search(_norm(v)):
            return False
    return seen > 0


PASS_HINTS = _rx(r"^pass", r"passfg", r"pass/?fail", r"^p/?f$", r"^result$",
                 r"判定", r"結果", r"结果")

# What a tester writes to mean "this one is good".
_PASS_WORDS = ("true", "pass", "p", "ok", "good", "1")


def _stop_on_fail_column(grid: Grid, data_start: int, sample_to: int,
                         max_col: int, skip: set = frozenset()) -> Optional[int]:
    """The last test column, when blanks there mark dies that failed earlier."""
    rows = [r for r in range(data_start, sample_to) if grid.cell(r, 1) not in (None, "")]
    if len(rows) < 20:
        return None
    last = None
    for c in range(max_col, 1, -1):
        if c in skip:
            continue
        if sum(1 for r in rows if grid.cell(r, c) not in (None, "")) >= len(rows) * 0.5:
            last = c
            break
    # A die that failed the very first test has no readings at all (HAUC71.1
    # has three), so only the last column is asked about.
    return last


def _bin1_is_reject(grid: Grid, data_start: int, sample_to: int, bin_col: int,
                    max_col: int, skip: set, top, n: int, total: int) -> Optional[dict]:
    """Bin 1 used as the reject bin, which the dies themselves show.

    晶新微's TESEC csv (Z2V4DB-2540840-15): bin 2 is 816 of 887 dies, bin 1
    the other 71. Reading bin 1 as good gave an 8% yield. The tester stops at
    a die's first failing test, so a good die has a reading in the last test
    column and a reject does not: every bin 2 die has one, no bin 1 die does.
    Asked only of a file with a clearly dominant other bin.
    """
    if top == 1 or top != int(top) or n < total * 0.6:
        return None
    last = _stop_on_fail_column(grid, data_start, sample_to, max_col, set(skip) | {bin_col})
    if not last:
        return None

    def complete(want) -> tuple[int, int]:
        rows = [r for r in range(data_start, sample_to)
                if parse_measure(grid.cell(r, bin_col)).value == want]
        done = sum(1 for r in rows if str(grid.cell(r, last) or "").strip())
        return done, len(rows)

    top_done, top_n = complete(top)
    one_done, one_n = complete(1)
    if one_n < 5 or top_done < top_n * 0.9 or one_done > one_n * 0.2:
        return None
    return {"pass_rule": "equals", "pass_col": bin_col, "pass_value": str(int(top)),
            "why": f"Bin {int(top)} 的晶粒都測完全部測項，Bin 1 的都在中途停測，"
                   f"判定 Bin {int(top)} 為良品、Bin 1 為不良"}


def detect_pass_rule(grid: Grid, header_rows: list[int], data_start: int,
                     bin_col: Optional[int], max_col: int,
                     skip_cols: set = frozenset(), has_limits: bool = False) -> Optional[dict]:
    """How this file says a die passed, when bin 1 is not how.

    Only proposed when bin 1 is genuinely absent: every vendor that does use it
    should keep using it, and a file that happens to carry a Result column as
    well is not a reason to start reading that instead.
    """
    sample_to = min(grid.n_rows, data_start + 400)
    dominant = None
    if bin_col:
        # Phenitec writes its bins as "12P" / "23F": pass or fail is the last
        # letter (岡山's answer, 2026-12), the number the vendor's bin code.
        raw = [str(grid.cell(r, bin_col)).strip().upper() for r in range(data_start, sample_to)
               if grid.cell(r, bin_col) not in (None, "")]
        coded = [x for x in raw if re.fullmatch(r"\d+\s*[PF]", x)]
        if raw and len(coded) >= len(raw) * 0.9 and any(x.endswith("P") for x in coded):
            return {"pass_rule": "suffix", "pass_col": bin_col, "pass_value": "P",
                    "why": f"第 {bin_col} 欄的 Bin 以 P / F 結尾區分良品與不良（如 12P、23F）"}
        bins = [parse_measure(grid.cell(r, bin_col)).value for r in range(data_start, sample_to)]
        bins = [b for b in bins if b is not None]
        if bins:
            from collections import Counter
            top, n = Counter(bins).most_common(1)[0]
            ones = sum(1 for b in bins if b == 1)
            flipped = _bin1_is_reject(grid, data_start, sample_to, bin_col, max_col,
                                      skip_cols, top, n, len(bins))
            if flipped:
                return flipped
            if ones >= len(bins) * 0.05:
                return None   # bin 1 is in real use; nothing to explain
            # 創圓 bins its good dies 81 (94%), with a stray handful of bin 1.
            # Counting bin 1 as good gave a 0.4% yield. Kept for last: a
            # labelled pass column or P/F serials explain a file better.
            if top != 1 and top == int(top) and n >= len(bins) * 0.6:
                share = n * 100 // len(bins)
                dominant = {"pass_rule": "equals", "pass_col": bin_col, "pass_value": str(int(top)),
                            "why": f"Bin {int(top)} 佔 {share}%，bin 1 很少，判定 Bin {int(top)} 為良品"}
            elif ones:
                return None

    # No bin at all, and the last test column empty on some dies while the
    # first is filled on all: the tester stopped at a failure. 大中's VBA counts
    # a die good when its last test column has a value (99.29% on HAUC71.1,
    # the yield the file itself states).
    # Not when the file states limits (茂矽): with no bin, those are what a
    # die is judged by, and that is a different rule.
    if not bin_col and not has_limits:
        filled = _stop_on_fail_column(grid, data_start, sample_to, max_col, skip_cols)
        if filled:
            return {"pass_rule": "filled", "pass_col": filled, "pass_value": "",
                    "why": f"沒有 Bin 欄；第 {filled} 欄是最後一個測項，有值代表全部測項都通過"}

    # A labelled pass/fail column, read by its own values.
    for hrow in header_rows:
        for c in range(1, max_col + 1):
            v = grid.cell(hrow, c)
            if not _is_text(v) or not PASS_HINTS.search(_norm(v)):
                continue
            vals = [str(grid.cell(r, c)).strip()
                    for r in range(data_start, min(sample_to, data_start + 200))
                    if grid.cell(r, c) not in (None, "")]
            distinct = {x.lower() for x in vals}
            if not 0 < len(distinct) <= 4:
                continue
            for word in _PASS_WORDS:
                if word in distinct:
                    kept = next(x for x in vals if x.lower() == word)
                    return {"pass_rule": "equals", "pass_col": c, "pass_value": kept,
                            "why": f'第 {c} 欄「{v}」以「{kept}」表示通過'}

    # Or a serial column prefixed P / F, which is how the JUNO testers mark it.
    for c in range(1, min(max_col, 4) + 1):
        vals = [str(grid.cell(r, c)).strip()
                for r in range(data_start, min(sample_to, data_start + 200))
                if grid.cell(r, c) not in (None, "")]
        if len(vals) < 20:
            continue
        heads = {x[:1].upper() for x in vals}
        if heads == {"P", "F"}:
            return {"pass_rule": "prefix", "pass_col": c, "pass_value": "P",
                    "why": f"第 {c} 欄以 P / F 開頭區分通過與失敗"}

    # No bin, no pass column, but the file states its limits: a die is good
    # when every reading is inside them. 茂矽 (岡山's answer, 2026-12): judged
    # on the Control_High / Control_Low pair, which are the limit rows found.
    if not bin_col and has_limits:
        return {"pass_rule": "limits", "pass_col": None, "pass_value": "",
                "why": "沒有 Bin 欄；依檔案上的上下限判定，所有測項都在範圍內為良品"}
    return dominant


def _detect_id_columns(grid: Grid, data_start: int, elec_start: Optional[int],
                       labelled: dict[str, tuple[int, int, str]],
                       max_col: int) -> dict[str, Optional[Candidate]]:
    """Wafer / bin / X / Y columns: labelled ones first, then structure."""
    limit = elec_start - 1 if elec_start else min(max_col, 12)
    sample_to = min(grid.n_rows, data_start + 400)
    out: dict[str, Optional[Candidate]] = {
        "wafer_id_col": None, "bin_col": None,
        "x_coord_col": None, "y_coord_col": None,
    }
    for key, (col, hrow, label) in labelled.items():
        # A label is a claim, not proof: 禾纳 writes "Wafer number" as a
        # metadata row above the data, and taking it as a column header pointed
        # the wafer id at the die-index column. Require the data underneath to
        # behave like the role before trusting the label.
        if key == "wafer_id_col":
            p = _column_profile(grid, col, data_start, sample_to)
            if p["n"] >= 5 and p["distinct"] / p["n"] > 0.5:
                continue  # every value distinct -> an index, not a wafer id
        out[key] = Candidate(col, 0.95, f'第 {hrow} 列第 {col} 欄標題為「{label}」')

    # Structural pass for whatever the labels did not cover.
    for c in range(1, limit + 1):
        p = _column_profile(grid, c, data_start, sample_to)
        if p["n"] < 5:
            continue
        # Two or more values, and none of them a placeholder. 捷芯微 and 芯世微
        # both carry a column reading "No Data" on every die — one distinct
        # value, perfectly segmented — and it was being proposed as the wafer
        # id, which would have filed every die under a wafer called No Data.
        # A column that says the same thing on every row identifies nothing;
        # where a file really is one wafer, "整份檔案＝一片" says so honestly.
        if out["wafer_id_col"] is None and not p["all_numeric"] \
                and 1 < p["distinct"] <= 40 and p["distinct"] / p["n"] < 0.3 \
                and p["runs"] <= p["distinct"] * 2 \
                and not _looks_placeholder(grid, c, data_start, sample_to):
            out["wafer_id_col"] = Candidate(
                c, 0.6, f"第 {c} 欄只有 {p['distinct']} 種值且連續分段，像片號")
        if out["bin_col"] is None and p["all_int"] and 0 < p["distinct"] < 30 \
                and p["nums"] and Counter(p["nums"]).most_common(1)[0][0] == 1:
            out["bin_col"] = Candidate(
                c, 0.6, f"第 {c} 欄為小整數且眾數為 1，像 BIN")
    return out


INLINE_VALUE_PATTERN = r"[:：]\s*(.+)$"


def _is_label_cell(v) -> bool:
    """A cell that is itself a label ("LOT NAME  :"), not a value."""
    return _is_text(v) and str(v).strip().endswith((":", "："))


def _detect_metadata(grid: Grid, data_start: int,
                     header_rows: set[int]) -> dict[str, Optional[Candidate]]:
    """Locate the lot / product identifiers.

    The same word means two different things depending on where it sits. In the
    metadata block above the data, `LOT ID:` labels the cell beside it. In the
    header row, `LotID` names a *column* whose values are in the data rows —
    reading the neighbouring cell there returns the next column's heading
    ("ProductID" -> "LotID"), which is how the wizard first reported 徐州's
    product as the literal string "LotID".
    """
    out: dict[str, Optional[Candidate]] = {
        "lot_id_cell": None, "product_id_cell": None,
        "lot_id_col": None, "product_id_col": None,
    }
    for cell_key, col_key, pat, label in (
            ("lot_id_cell", "lot_id_col", LOT_HINTS, "批號"),
            ("product_id_cell", "product_id_col", PRODUCT_HINTS, "產品")):
        done = False
        for r in range(1, min(data_start, MAX_SCAN_ROWS)):
            for c in range(1, 12):
                v = grid.cell(r, c)
                if not _is_text(v):
                    continue
                # Match the label part only, so "Lot_ID:FA67-3634-01" counts.
                if not (pat.search(_norm(v)) or pat.search(_norm(re.split(r"[:：]", str(v))[0]))):
                    continue
                if r in header_rows:
                    sample = grid.cell(data_start, c)
                    out[col_key] = Candidate(
                        c, 0.9,
                        f'{label}：第 {r} 列第 {c} 欄標題為「{v}」'
                        + (f'，資料為「{sample}」' if sample is not None else ""))
                    done = True
                    break
                # "Lot_ID:FA67-3634-01" - label and value in one cell (大中).
                inline = re.match(r"^(.*?)[:：]\s*(\S.*)$", str(v).strip())
                if inline and pat.search(_norm(inline.group(1))):
                    out[cell_key] = Candidate(
                        f"{r},{c}", 0.85, f'{label}：第 {r} 列「{v}」標籤與值在同一格')
                    out[cell_key.replace("_cell", "_pattern")] = Candidate(
                        INLINE_VALUE_PATTERN, 0.85, "取冒號後的值")
                    done = True
                    break
                below = grid.cell(r + 1, c)
                if (below is not None and not _is_label_cell(below)
                        and not _is_label_cell(v)
                        and len(_row_texts(grid, r, 12)) >= 3
                        and not _is_key_value_row(grid, r, 12)
                        and not pat.search(_norm(below))):
                    # 茂矽: "LOT_ID | CUSTOMER_PART_NO | PRODUCT …" over
                    # "NP92384 | WAF009287_OP | …" - a table, read downwards.
                    out[cell_key] = Candidate(
                        f"{r + 1},{c}", 0.85, f'{label}：第 {r} 列「{v}」下方為「{below}」')
                    done = True
                    break
                for cc in range(c + 1, min(c + 6, MAX_SCAN_COLS)):
                    val = grid.cell(r, cc)
                    if val is None:
                        continue
                    if _is_label_cell(val):
                        # "DEVICE : | (blank) | LOT NAME :" - the value is
                        # missing; the next label is not it (元隆, 晶新微).
                        break
                    out[cell_key] = Candidate(
                        f"{r},{cc}", 0.9,
                        f'{label}：第 {r} 列「{v}」右方為「{val}」')
                    done = True
                    break
                if done:
                    break
            if done:
                break
    return out


# A wafer number carried as the tail of a lot-like id: CGLRX0-01, CGMAB1-01.
# Not a date: 2026-11-03 ends in "-03" too.
_WAFER_TAIL = re.compile(r"^(?!\d{2,4}-\d{1,2}-\d{1,2}$)(.+)-(\d{1,3})$")
WAFER_TAIL_PATTERN = r"-(\d+)$"
# 杰利 ends its lot with a stray mark: "64709223-01-11#".
WAFER_TAIL_PATTERN_LOOSE = r"-(\d+)\W*$"
LOT_HEAD_PATTERN_LOOSE = r"^(.*)-\d+\W*$"


def _tail_match(value):
    """Match "<lot>-<wafer>", tolerating trailing marks. Returns (match, loose)."""
    text = str(value).strip()
    core = re.sub(r"\W+$", "", text)
    m = _WAFER_TAIL.match(core)
    return m, (m is not None and core != text)
# Read only when no wafer label exists. 博盛 writes its wafer as "Serial ID:
# CGLRX0-01" and 绿星 as "LOT ID: CGMAB1-01"; the tail is the wafer, and the
# head is the lot (trimmed off the lot in detect_layout when they share a cell).
_TAIL_LABELS = ("Serial ID", "LOT ID", "Lot Id", "Lot No.", "Lot No", "Lot")


def _detect_wafer_source(grid: Grid, wafer_col: Optional[Candidate], data_start: int,
                         ) -> tuple[Candidate, Optional[Candidate], Optional[Candidate], list[str]]:
    """Decide where the wafer id comes from: (source, label, pattern, warnings).

    Never invents a column: when nothing is found the caller is told so
    explicitly, because guessing here is how electrical values ended up being
    displayed as wafer ids.
    """
    warnings: list[str] = []
    rows = min(data_start + 5, MAX_SCAN_ROWS)
    if wafer_col and wafer_col.confidence >= 0.9:
        return Candidate("column", wafer_col.confidence,
                         "資料列中有片號欄位"), None, None, warnings

    # 美格纳 states it as the sublot: "Datalog for SubLot Number: 01".
    for label in ("Wafer number", "Wafer ID", "WaferID", "片號", "片号", "SubLot Number"):
        pos = grid.find_label(label, search_rows=rows)
        if pos:
            val = grid.label_value(label, search_rows=rows)
            if val is not None:
                return (Candidate("label", 0.9, f'表頭有「{label}」標籤，值為「{val}」'),
                        Candidate(label, 0.9, "以標籤錨定，可容忍列位置浮動"),
                        None, warnings)

    for label in _TAIL_LABELS:
        val = grid.label_value(label, search_rows=rows) if grid.find_label(label, search_rows=rows) else None
        m, loose = _tail_match(val) if val is not None else (None, False)
        if m:
            why = f'表頭「{label}」的值「{val}」，取尾段「{m.group(2)}」為片號'
            return (Candidate("label", 0.8, why), Candidate(label, 0.8, why),
                    Candidate(WAFER_TAIL_PATTERN_LOOSE if loose else WAFER_TAIL_PATTERN, 0.8, why),
                    warnings)

    if wafer_col:
        return Candidate("column", wafer_col.confidence, wafer_col.evidence), None, None, warnings

    warnings.append(
        "檔案中找不到片號（Wafer ID）。請選擇來源：從檔名擷取、指定儲存格，"
        "或將整份檔案視為單一片。")
    return Candidate(None, 0.0, "檔案內找不到任何片號來源"), None, None, warnings


LOT_HEAD_PATTERN = r"^(.*)-\d+$"


def _lot_without_wafer(grid: Grid, det: "LayoutDetection", data_start: int) -> Optional[Candidate]:
    """Trim the wafer tail off the lot when both are read from one cell.

    绿星's "LOT ID: CGMAB1-01" is lot CGMAB1, wafer 01. Read whole, every wafer
    of the lot becomes its own lot — the split the wizard already warns about
    when the user picks the cell by hand ("去掉尾段").
    """
    if not det.value("wafer_id_pattern") or not det.value("wafer_id_label"):
        return None
    ref = det.value("lot_id_cell")
    try:
        r, c = (int(x) for x in str(ref).split(","))
    except (TypeError, ValueError):
        return None
    lot = grid.cell(r, c)
    wafer = grid.label_value(det.value("wafer_id_label"), search_rows=min(data_start + 5, MAX_SCAN_ROWS))
    if lot is None or str(lot).strip() != str(wafer).strip():
        return None
    m, loose = _tail_match(lot)
    if not m:
        return None
    head = m.group(1)
    return Candidate(LOT_HEAD_PATTERN_LOOSE if loose else LOT_HEAD_PATTERN, 0.8,
                     f'批號與片號同一格「{lot}」，批號取「{head}」')


# --- entry point --------------------------------------------------------
def detect_layout(grid: Grid) -> LayoutDetection:
    """Infer a VendorFormat descriptor from a sample file."""
    det = LayoutDetection()
    max_col = min(grid.n_cols or MAX_SCAN_COLS, MAX_SCAN_COLS)
    scan_to = min(grid.n_rows, DATA_SCAN_ROWS)
    sigs = [_signature(grid, r, max_col) for r in range(1, scan_to + 1)]

    data = _detect_data_start(grid, sigs, max_col)
    det.fields["data_start_row"] = data
    if not data:
        det.warnings.append("找不到資料區塊，無法自動辨識版面")
        det.missing = ["data_start_row"]
        return det
    data_start = data.value

    upper, lower, warns = _detect_limit_rows(grid, sigs, data_start, max_col)
    det.fields["upper_limit_row"] = upper
    det.fields["lower_limit_row"] = lower
    det.warnings.extend(warns)

    # Header rows are ranked first so the id columns can be named, because the
    # electrical block can only start after the last id column.
    hdr_candidates = _header_candidates(grid, data_start, max_col)
    # Closest to the data first: id columns are named right above the dies.
    # 杰利 has a summary block higher up ("TOTAL | BIN1 | BIN2") whose BIN1
    # out-ranked the die header and was taken for the bin column.
    labelled_cols = _label_id_columns(
        grid, sorted((r for r, _ in hdr_candidates if not _is_key_value_row(grid, r, max_col)),
                     reverse=True), max_col)
    after_col = _id_block_end(sorted(c for c, _r, _l in labelled_cols.values()))

    elec = _detect_electrical_start(grid, upper, lower, max_col, after_col=after_col)
    if elec is None:
        elec = _electrical_start_by_data(grid, data_start, after_col, max_col)
    det.fields["electrical_start_col"] = elec
    elec_start = elec.value if elec else None

    header, id_header = _split_header_rows(grid, hdr_candidates, elec_start, max_col, data_start)
    det.fields["header_row"] = header
    det.fields["id_header_row"] = id_header

    pc = detect_param_cols(grid, header.value if header else None, elec_start, max_col)
    det.fields["param_cols"] = (Candidate(pc, 0.85, "標題列的參數之間隔著空白欄，逐欄列出電性欄位")
                                if pc else None)

    unit_row = None
    from .limit_table import find_table
    vtable = find_table(grid, data_start)
    for r in range(max(1, data_start - HEADER_LOOKBACK), data_start):
        if vtable and r == vtable["row"]:
            continue   # 創圓's "ITEM … L-LIM | H-LIM | UNIT" names table columns
        hit = _row_matches(grid, r, max_col, UNIT_HINTS)
        if hit:
            unit_row = Candidate(r, 0.9, f'第 {r} 列標示「{hit}」')
            break
    det.fields["unit_row"] = unit_row

    cols = _detect_id_columns(grid, data_start, elec_start, labelled_cols, max_col)
    det.fields.update(cols)
    # 茂矽: X / Y follow the measurements. The default scan runs to the end of
    # the header and would read them as two more parameters.
    coords = [c.value for c in (cols.get("x_coord_col"), cols.get("y_coord_col")) if c]
    if elec_start and coords and min(coords) > elec_start:
        listed = (det.value("param_cols")
                  or list(range(elec_start, max_col + 1)))
        keep = [c for c in listed if c < min(coords) and _is_text(grid.cell(header.value, c))] \
            if header else []
        if keep:
            det.fields["param_cols"] = Candidate(keep, 0.85, "座標欄在電性欄之後，電性欄到座標欄前為止")

    die_ids = _die_id_wafer(grid, data_start)
    if die_ids and not cols.get("wafer_id_col"):
        cols["wafer_id_col"] = Candidate(1, 0.9, die_ids)
        det.fields["wafer_id_col"] = cols["wafer_id_col"]
    source, label, pattern, warns = _detect_wafer_source(grid, cols.get("wafer_id_col"), data_start)
    if die_ids and source and source.value == "column" and cols["wafer_id_col"].value == 1:
        pattern = Candidate(DIE_ID_WAFER_PATTERN, 0.9, die_ids)
    det.fields["wafer_id_source"] = source
    det.fields["wafer_id_label"] = label
    det.fields["wafer_id_pattern"] = pattern
    det.warnings.extend(warns)

    header_rows = {c.value for c in (header, id_header) if c}
    det.fields.update(_detect_metadata(grid, data_start, header_rows))
    trimmed = _lot_without_wafer(grid, det, data_start)
    if trimmed or not det.value("lot_id_pattern"):
        det.fields["lot_id_pattern"] = trimmed

    # Only when bin 1 is genuinely absent, so no existing vendor changes.
    bin_c = cols.get("bin_col")
    # Always present, usually null — the other optional fields behave the same
    # way, and a response whose shape depends on the answer is harder to read
    # than one that always says what it looked for.
    det.fields.setdefault("pass_rule", None)
    det.fields.setdefault("pass_col", None)
    det.fields.setdefault("pass_value", None)
    coord = {c.value for c in (cols.get("x_coord_col"), cols.get("y_coord_col")) if c}
    rule = detect_pass_rule(grid, sorted(header_rows), data_start,
                            bin_c.value if bin_c else None, max_col,
                            skip_cols=coord, has_limits=bool(upper or lower))
    if rule:
        det.fields["pass_rule"] = Candidate(rule["pass_rule"], 0.9, rule["why"])
        det.fields["pass_col"] = Candidate(rule["pass_col"], 0.9, rule["why"])
        det.fields["pass_value"] = Candidate(rule["pass_value"], 0.9, rule["why"])
        det.warnings.append(
            "這個檔案沒有 bin 1，良率改由「%s」判定。若不正確請於進階欄位修改。"
            % rule["why"])
        if rule["pass_rule"] == "limits" and not bin_c and det.fields.get("electrical_start_col"):
            # Same need as below: the judged readings stand in for a bin
            # column, and the rule turns them into good (1) / failed (0).
            col = det.fields["electrical_start_col"].value
            det.fields["bin_col"] = Candidate(col, 0.8, rule["why"])
            det.fields["pass_col"] = Candidate(col, 0.8, rule["why"])
        if rule["pass_rule"] == "filled" and not bin_c:
            # A template must name a bin column; the judged column serves, and
            # the pass rule turns its readings into good (1) / failed (0).
            det.fields["bin_col"] = Candidate(rule["pass_col"], 0.8, rule["why"])

    # Phenitec's Device column: "A5889N23  (A5889N23P A)" - the 型號 is the
    # first word; the rest is the vendor's description.
    pcol = det.fields.get("product_id_col")
    if pcol and pcol.value and not det.fields.get("product_id_pattern"):
        vals = [str(grid.cell(r, pcol.value)).strip() for r in range(data_start, min(grid.n_rows, data_start + 50))
                if grid.cell(r, pcol.value) not in (None, "")]
        if vals and all(re.match(r"^\S+\s+\(", v) for v in vals):
            det.fields["product_id_pattern"] = Candidate(r"^(\S+)", 0.8, "型號欄是「代碼 (說明)」，取第一段")

    required = ["data_start_row", "header_row", "electrical_start_col", "bin_col"]
    det.missing = [k for k in required if not det.fields.get(k)]
    if source.value is None:
        det.missing.append("wafer_id_source")
    return det
