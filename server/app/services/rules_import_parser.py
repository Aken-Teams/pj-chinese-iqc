"""Parse PJXZ review rules Excel and fuzzy-match param names to DB data."""

from __future__ import annotations

import re
from typing import Any

import openpyxl
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.product import Product, ProductPackageCode
from app.models.vendor import Vendor
from app.models.param_alias import ParamAlias
from app.models.review import ReviewRule


# ---------------------------------------------------------------------------
# Excel parsing
# ---------------------------------------------------------------------------

def parse_review_rules_excel(file_path: str) -> dict[str, Any]:
    """Parse the PJXZ review rules Excel file.

    Returns dict with keys: sheets_parsed, rules (list of raw rule dicts).
    """
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    all_rules: list[dict] = []
    sheets_parsed: list[str] = []

    for sheet_name in wb.sheetnames:
        code = sheet_name.strip().upper()
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 5:
            continue
        sheets_parsed.append(code)
        all_rules.extend(_parse_sheet(rows, code))

    wb.close()
    return {"sheets_parsed": sheets_parsed, "rules": all_rules}


# The same three levels, spelled two ways. This system's exporter writes
# Q1 / Q2 / Q3 over L LIMIT / U LIMIT; 徐州's 電性管控表 heads the identical
# columns CP / TMTT / 特規 over Min / Max. Reading only the first spelling did
# not fail loudly — the level scan found nothing, fell back to "assume 2
# levels", and then stepped 4 columns through a 6-column parameter, so every
# parameter after the first was read off the wrong cells. A silent misread of
# a limits table is worse than a rejected file.
_Q_LEVELS = {
    "Q1": 1, "CP": 1,
    "Q2": 2, "TMTT": 2,
    "Q3": 3, "特规": 3, "特規": 3,
}
_LIMIT_LABELS = {"L LIMIT", "U LIMIT", "MIN", "MAX", "LOWER", "UPPER", "下限", "上限"}


def _q_level(value) -> int | None:
    """Which Q level this header cell names, or None if it names nothing."""
    if value is None:
        return None
    return _Q_LEVELS.get(str(value).strip().upper())


def _is_structural_label(text: str) -> bool:
    """True for a header cell that belongs to the table's own scaffolding
    rather than naming an electrical parameter."""
    key = text.strip().upper()
    return key in _Q_LEVELS or key in _LIMIT_LABELS


# --- identifier columns -----------------------------------------------------
#
# The first three columns identify the product, and two sheets in use lay them
# out differently:
#
#   exporter / 徐州 JJW 管控表   產品型號 | JJW Product ID | JJW 對外型號
#   徐州 MOS 電性管控表          晶片供應商 | 晶片型號      | 強茂型號
#
# The system keys products on the vendor's own Product ID (J018A, A050A …) —
# the middle column of the first layout. Cross-checking both sheets against the
# codes real CP files actually carry confirmed it: 強茂型號 maps to 產品型號 and
# 晶片型號 maps to 對外型號, and neither is the key. Reading these by position
# is how a sheet can be parsed confidently into the wrong product entirely, so
# they are found by header, and a sheet carrying no Product ID column is
# rejected rather than guessed at.
_VENDOR_HEADERS = ("晶片供應商", "晶片供应商", "供應商", "供应商", "vendor", "supplier")
_PRODUCT_ID_HEADERS = ("product id", "productid", "料號", "料号")
_PJXZ_HEADERS = ("產品型號", "产品型号", "強茂型號", "强茂型号")
# The vendor's public model number. 徐州's 電性管控表 heads it 晶片型號; the
# control standard and the exporter head the same values 對外型號.
_EXTERNAL_HEADERS = ("對外型號", "对外型号", "晶片型號", "晶片型号")


class SheetLayoutError(Exception):
    """The sheet's identifier columns could not be resolved."""


def _data_start_col(rows: list[tuple]) -> int:
    """Where the limits block begins — the first column naming a parameter in
    row 2. Everything to its left identifies the product.

    Derived rather than fixed at column D for two reasons. A sheet may carry a
    fourth identifier column (徐州 adding a Product ID to their 電性管控表 would
    naturally append it rather than insert it at the front), and a fixed
    boundary would read it as a parameter. And reading row 2 rather than row 1
    steps around the exporter's own explanatory note, which sits in D1 and
    contains the word 供應商 — searching row 1 that far identified the note as
    the vendor column and dropped every data row.
    """
    row2 = rows[1] if len(rows) > 1 else ()
    for j, v in enumerate(row2):
        if v is not None and str(v).strip() and not _is_structural_label(str(v)):
            return j if j >= 1 else 3
    return 3


def _header_index(header: tuple, needles: tuple, limit: int) -> int | None:
    for j, v in enumerate(header[:limit]):
        if v and any(n in str(v).strip().lower() for n in needles):
            return j
    return None


def _identifier_columns(rows: list[tuple]) -> dict:
    """Resolve {vendor, product, pjxz} column indices from the header row.

    Falls back to the historical positions (A = 產品型號, B = Product ID) only
    when the header names nothing recognisable, so existing unheadered sheets
    keep working.
    """
    header = rows[0] if rows else ()
    limit = _data_start_col(rows)
    vendor = _header_index(header, _VENDOR_HEADERS, limit)
    product = _header_index(header, _PRODUCT_ID_HEADERS, limit)
    pjxz = _header_index(header, _PJXZ_HEADERS, limit)
    external = _header_index(header, _EXTERNAL_HEADERS, limit)

    if vendor is None and product is None and pjxz is None and external is None:
        return {"vendor": None, "product": 1, "pjxz": 0, "external": 2}

    if product is None and external is None:
        raise SheetLayoutError(
            "找不到可識別產品的欄位。請確認表中含「Product ID」或「對外型號」其中一欄。"
        )
    return {"vendor": vendor, "product": product, "pjxz": pjxz, "external": external}


def _vendor_code_from(cell) -> str:
    """"JJW捷捷微" -> "JJW". The code and the Chinese name share one cell."""
    text = str(cell).strip()
    m = re.match(r"[A-Za-z0-9_-]+", text)
    return (m.group(0) if m else text).upper()


def _parse_sheet(rows: list[tuple], vendor_code: str) -> list[dict]:
    """Parse a single sheet from the review rules Excel."""
    row2 = rows[1]  # param names
    row3 = rows[2]  # Q-level labels: Q1/Q2/Q3 or CP/TMTT/特規

    # Detect param positions by scanning row2 from wherever the limits block
    # actually starts, not from a fixed column D.
    param_columns: list[dict] = []
    col = _data_start_col(rows)
    max_col = len(row2)
    while col < max_col:
        val = row2[col]
        if val is not None and str(val).strip() and not _is_structural_label(str(val)):
            param_name = str(val).strip()
            # Count levels by scanning row3 for a sequential 1, 2, 3 — in
            # whichever vocabulary this sheet uses.
            q_count = 0
            expected_q = 1
            for qc in range(col, min(col + 18, len(row3) if row3 else 0), 2):
                if _q_level(row3[qc]) == expected_q:
                    q_count += 1
                    expected_q += 1
                else:
                    break
            if q_count == 0:
                q_count = 2  # default
            param_columns.append({
                "name": param_name,
                "col_start": col,
                "q_count": q_count,
            })
            col += q_count * 2
        else:
            col += 1

    # Parse data rows (row 5+, index 4+)
    cols = _identifier_columns(rows)
    rules: list[dict] = []

    def cell(row, idx):
        if idx is None or idx >= len(row) or row[idx] is None:
            return ""
        return str(row[idx]).strip()

    # A vendor column is written once per group and left blank down the rest of
    # the group (a merged cell, as far as the reader is concerned), so it is
    # carried forward. Dropping rows with a blank first column — the old rule —
    # threw away 20 of 徐州's 22 products without a word.
    current_vendor = None
    # The rules emitted for the last row that named its chip. A package-variant
    # row below it adds its package code to these rather than being dropped.
    group_rules: list[dict] = []

    for row_idx in range(4, len(rows)):
        row = rows[row_idx]
        if not row:
            continue

        if cols["vendor"] is not None:
            raw_vendor = cell(row, cols["vendor"])
            if raw_vendor:
                current_vendor = _vendor_code_from(raw_vendor)
            row_vendor = current_vendor
        else:
            row_vendor = vendor_code
        if not row_vendor:
            continue

        product_code_pjxz = cell(row, cols["pjxz"])
        product_id_vendor = cell(row, cols["product"])
        external_code = cell(row, cols.get("external"))

        # A sheet keyed only on the model number leaves product_code empty for
        # the DB layer to resolve through Product.external_code. A row with
        # neither is a package variant sharing the row above's Product ID (a
        # merged cell): its limits are already carried by that row, but its
        # package code is not. Skipping the row whole is what left J007A
        # knowing PJA3405 and not PJA3407 or PJA3407E, so a sheet keyed on
        # either could not find the chip.
        if not product_id_vendor and not external_code:
            if product_code_pjxz:
                for r in group_rules:
                    if product_code_pjxz not in r["package_codes"]:
                        r["package_codes"].append(product_code_pjxz)
            continue

        group_rules = []
        # One list shared by this row's rules, so a variant row below adds its
        # code once and every one of them carries it.
        package_codes = [product_code_pjxz] if product_code_pjxz else []

        for param_info in param_columns:
            cs = param_info["col_start"]
            qc = param_info["q_count"]

            limits: dict[str, float | None] = {}
            has_any = False
            for qi in range(qc):
                base = cs + qi * 2
                lo = _parse_limit(row[base] if base < len(row) else None)
                hi = _parse_limit(row[base + 1] if base + 1 < len(row) else None)
                limits[f"q{qi + 1}_lower"] = lo
                limits[f"q{qi + 1}_upper"] = hi
                if lo is not None or hi is not None:
                    has_any = True

            # Fill missing Q-levels with None
            for qi in range(qc, 3):
                limits[f"q{qi + 1}_lower"] = None
                limits[f"q{qi + 1}_upper"] = None

            if not has_any:
                continue

            rule = {
                "product_code": product_id_vendor,
                "product_code_pjxz": product_code_pjxz,
                "package_codes": package_codes,
                "external_code": external_code,
                "vendor_code": row_vendor,
                "param_name_excel": param_info["name"],
                **limits,
            }
            rules.append(rule)
            group_rules.append(rule)

    return rules


def _parse_limit(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if s in ("/", "", "-", "N/A", "n/a"):
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Fuzzy matching
# ---------------------------------------------------------------------------

def _normalize_param_name(name: str) -> str:
    """Normalize for fuzzy comparison:
    - lowercase
    - strip digit between alpha prefix and _ (rds1_ -> rds_)
    - strip leading minus after _ (_-250 -> _250)
    """
    s = name.strip().lower()
    s = re.sub(r"^([a-z]+)\d+_", r"\1_", s)
    s = re.sub(r"_-(\d)", r"_\1", s)
    return s


_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _test_conditions(normalized: str) -> list[str]:
    """The numbers in a parameter name are its test condition, not noise.

    RDS at -10V and RDS at -1.8V are different measurements, but normalising
    away the sign and the index digit leaves "rds_10v" and "rds_1.8v" two edits
    apart — close enough for the Levenshtein tier to call them a 76% match and
    import -10V's limits onto the -1.8V parameter. 徐州's JJW sheet hits this:
    their P-channel parts have no -10V column at all.

    The Bin suffix is dropped first — that is an index, not a condition.
    """
    return _NUMBER_RE.findall(normalized.split("&")[0])


def _conditions_conflict(a: str, b: str) -> bool:
    """True when both names state a test condition and the two disagree.
    Silent on names that carry no number, so nothing else tightens."""
    ca, cb = _test_conditions(a), _test_conditions(b)
    return bool(ca) and bool(cb) and ca != cb


def _levenshtein(s1: str, s2: str) -> int:
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (c1 != c2)))
        prev = curr
    return prev[-1]


def fuzzy_match_param(
    excel_name: str,
    db_params: list[str],
) -> tuple[str | None, float]:
    """Return (best_match, confidence) for an Excel param against DB params."""
    if not db_params:
        return None, 0.0

    # 1) Exact (case-insensitive)
    el = excel_name.strip().lower()
    for p in db_params:
        if p.strip().lower() == el:
            return p, 1.0

    # 2) Normalized exact
    en = _normalize_param_name(excel_name)
    for p in db_params:
        if _normalize_param_name(p) == en:
            return p, 0.95

    # 3) Normalized containment
    #
    # Containment is the loosest rule here and the one that gets looser as a
    # product accumulates parameters: "IDSS" is contained in IDSS1, IDSS_OS,
    # IDSS_Pre_H, IDSS_Pre_L and IDSS_Post_H alike. Taking the first was how
    # 無錫's "IDSS" column landed on IDSS_OS with four equally good candidates
    # behind it — a limit on the wrong test, indistinguishable on screen from a
    # correct one.
    #
    # So several candidates means no match. The importer then says it cannot
    # tell, which is true, and a person picks once.
    contained = [p for p in db_params
                 if not _conditions_conflict(en, _normalize_param_name(p))
                 and (en in _normalize_param_name(p) or _normalize_param_name(p) in en)]
    best, best_score = None, 0.0
    if len(contained) == 1:
        best, best_score = contained[0], 0.8
    elif len(contained) > 1:
        # Ambiguous, and nothing looser can honestly break the tie. Edit
        # distance would hand "IDSS" to IDSS1 over IDSS_OS on one character,
        # which is a ranking, not knowledge. Say nothing and let a person
        # answer — their answer is then kept and never asked again.
        return None, 0.0

    # 4) Levenshtein on normalized
    if best_score < 0.8:
        scored = []
        for p in db_params:
            pn = _normalize_param_name(p)
            if _conditions_conflict(en, pn):
                continue
            d = _levenshtein(en, pn)
            mx = max(len(en), len(pn))
            if mx == 0:
                continue
            scored.append(((1.0 - d / mx) * 0.9, p))
        scored.sort(key=lambda x: -x[0])
        # A clear winner, or nothing. Two names the same distance from the
        # heading are two answers, and picking either is a coin toss dressed up
        # as a confidence score.
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            best_score, best = scored[0]

    if best_score >= 0.6:
        return best, round(best_score, 2)
    return None, 0.0


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

# A datasheet heading names a measurement; a CP file names a test. 徐州's
# 電性管控表 heads its columns "RDSON  @10V" while their test program reports
# "RDS1_-10V&Bin7", and the fuzzy matcher scores those at zero — so every row of
# the sheet they actually maintain came back unmatched.
#
# These are not spelling variants, so string similarity cannot bridge them. What
# does bridge them is that both name the same three things: a family (VTH,
# RDSON, BVDSS), a magnitude and a unit (10V, 250uA). Match on those and the
# question becomes answerable.
_HEADING = re.compile(
    r"^\s*(VTH|BVDSS|BVDS|RDSON|RDS|IDSS|IGSS)\s*@\s*([\d.]+)\s*(uA|mA|A|V|nA)\s*$",
    re.I,
)

# Which CP families a heading's family may land on. RDSON is reported as RDS
# with a channel index; VTH keeps its index too.
_FAMILIES = {
    "VTH": ("VTH", "VTH0", "VTH1", "VTH2", "VTH3"),
    "RDSON": ("RDS", "RDS1", "RDS2", "RDS3", "RDS4", "RDSON"),
    "RDS": ("RDS", "RDS1", "RDS2", "RDS3", "RDS4", "RDSON"),
    "BVDSS": ("BVDS", "BVDS1", "BVDS2", "BVDSS"),
    "BVDS": ("BVDS", "BVDS1", "BVDS2", "BVDSS"),
    "IDSS": ("IDS", "IDS0", "IDS1", "IDS2", "IDSS"),
    "IGSS": ("IGS", "IGS0", "IGS1", "IGS2", "IGS3", "IGS4", "IGSS"),
}


def match_datasheet_heading(heading: str, db_params: list[str]) -> str | None:
    """The CP parameter a datasheet heading means, or None if it is not certain.

    Returns a name only when exactly one CP parameter fits. Two candidates is
    not a near-miss to be broken by a score — it means the product measures that
    quantity twice and only the person reading the datasheet knows which one the
    limit is for. Guessing would attach a limit to the wrong test and still look
    configured.

    Polarity comes from the product, not from the value: RDSON is a resistance
    and is quoted positive on P-channel parts too, so matching it on the sign of
    the number rejects every P-channel row. A product's CP parameters are all
    one polarity, which settles it.
    """
    m = _HEADING.match(heading or "")
    if not m:
        return None
    family, magnitude, unit = m.group(1).upper(), m.group(2), m.group(3)
    allowed = _FAMILIES.get(family)
    if not allowed:
        return None

    token = (magnitude + unit).lower()
    negative = any(
        c.split("_", 1)[1].startswith("-")
        for c in db_params
        if "_" in c and c.split("_", 1)[0].upper() in allowed
    )

    hits = []
    for cand in db_params:
        if "_" not in cand:
            continue
        base, tail = cand.split("_", 1)
        if base.upper() not in allowed:
            continue
        if tail.startswith("-") != negative:
            continue
        if tail.lstrip("-").lower().startswith(token):
            hits.append(cand)
    return hits[0] if len(hits) == 1 else None


_COMBINED_PACKAGE = re.compile(r"^([A-Za-z]+)/([A-Za-z]+)(\w+)$")


def package_aliases(code: str | None) -> list[str]:
    """The package codes a 強茂型號 cell stands for.

    One row can cover two packages and write them folded together, without the
    revision suffix: 祥瑞微's handling note says "PJA/PJT138KA" where the
    system holds PJA138KA_R1_005A2. Unfolded, that is PJA138KA and PJT138KA,
    and the first is a prefix of what is on file.
    """
    code = (code or "").strip()
    if not code:
        return []
    m = _COMBINED_PACKAGE.match(code)
    if m:
        a, b, tail = m.groups()
        return [a + tail, b + tail]
    return [code]


def package_matches(row_code: str | None, product_code: str | None) -> bool:
    """Whether a row's 強茂型號 names the package a product is filed under.

    A prefix, because the sheet drops the revision suffix the system keeps.
    Not a loose contains: PJA3401 must not match PJA3401A, which is a different
    part with different limits.
    """
    on_file = (product_code or "").strip()
    if not on_file:
        return False
    return any(on_file == a or on_file.startswith(a + "_")
               for a in package_aliases(row_code))


def get_product_param_names(db: Session, product_id: int) -> list[str]:
    """Return distinct electrical param names for a product."""
    result = db.execute(
        text("""
            SELECT DISTINCT ev.param_name
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            JOIN wafers w ON dd.wafer_id = w.id
            JOIN lots l ON w.lot_id = l.id
            WHERE l.product_id = :pid
            ORDER BY ev.param_name
        """),
        {"pid": product_id},
    ).fetchall()
    return [r[0] for r in result]


def build_import_preview(
    db: Session,
    parsed_rules: list[dict],
    domain: str | None = None,
) -> list[dict]:
    """Enrich parsed rules with DB product matching and param fuzzy matching.

    `domain` is the 廠區 the sheet is being imported into. Products are keyed
    per site, so without it the lookup matched a product code in *any* site —
    and then import-confirm, seeing a product_id already resolved, wrote the
    rules straight into that row and never created the importer's own.

    That is how 無錫 imported PJ0074N600F1R3 under their own account and ended
    up with 16 rules hanging off a product with no 廠區, invisible to them.
    Worse, the lookup took `.first()` with no ordering, so when a code existed
    in two sites which one won was not defined.

    Returns list of preview row dicts with status field.
    """
    # Cache: vendor_code -> vendor_id
    vendors = {v.code: v.id for v in db.query(Vendor).all()}
    # Cache: (vendor_id, product_code) -> product
    product_cache: dict[tuple[int, str], Product | None] = {}
    # Cache: product_id -> param names
    param_cache: dict[int, list[str]] = {}
    # Cache: product_id -> existing rules
    existing_cache: dict[int, dict[str, ReviewRule]] = {}
    # Cache: product_id -> {sheet heading: CP parameter}
    alias_cache: dict[int, dict[str, str]] = {}

    preview: list[dict] = []
    for rule in parsed_rules:
        vendor_id = vendors.get(rule["vendor_code"])
        product_code = rule["product_code"]

        external_code = rule.get("external_code") or ""
        package_code = rule.get("product_code_pjxz") or ""

        # Neither plant's own sheet has a Product ID column — both head their
        # three identifier columns 晶片供應商 / 晶片型號 / 強茂型號 — and the
        # same column means different things at each:
        #
        #   無錫   晶片型號 PJ0120N600G1   is the Product ID; the CP files say so
        #   徐州   晶片型號 JMT3401AJ      is the vendor's model number, and the
        #                                 CP files report J006A instead
        #
        # So the names are tried as a Product ID first — which settles 無錫 with
        # no setup at all — and only then looked up as the alternate keys the
        # control standard records, which is the only thing that can settle 徐州.
        #
        # 封裝型號 outranks 對外型號 among those: one model number can cover
        # several packages and they do not share limits, so resolving by model
        # number alone would hand one package's numbers to another.
        if not product_code and (external_code or package_code):
            resolved = None
            # The package code is tried against the original column first, as
            # it always was, and then against every recorded package code — so
            # this only ever finds more than before, never less.
            attempts = [(Product.product_code, external_code),
                        (Product.product_code, package_code),
                        (Product.package_code, package_code),
                        (ProductPackageCode.package_code, package_code)]
            # Falling back to the model number is only safe while package codes
            # mean nothing here yet. Once the site has them recorded, a package
            # code that matches none of them is an unknown package — and one
            # model number can cover several, with different limits, so taking
            # the model number instead would write one package's numbers onto
            # another and call it an update.
            for column, value in attempts:
                if not value:
                    continue
                q = db.query(Product)
                if column is ProductPackageCode.package_code:
                    # Any of the product's package codes, not only the first.
                    q = q.join(ProductPackageCode,
                               ProductPackageCode.product_id == Product.id)
                q = q.filter(column == value, Product.domain == domain)
                if vendor_id:
                    q = q.filter(Product.vendor_id == vendor_id)
                resolved = q.first()
                if resolved:
                    break

            # Last resort: the model number, and only for a product whose
            # package the row actually names. One model number covers several
            # packages with different limits — JMT3401LJ covers both PJA3401
            # and PJA65P03 — so the model number alone would write one
            # package's numbers onto another and report it as an update.
            #
            # What this does settle is a row whose package code is the same
            # package written differently: 祥瑞微's handling note folds two
            # packages into "PJA/PJT138KA" and drops the revision suffix, so it
            # can never equal the PJA138KA_R1_005A2 on file, and that row asked
            # to be identified by hand on every single import.
            if resolved is None and external_code:
                q = db.query(Product).filter(
                    Product.external_code == external_code,
                    Product.domain == domain)
                if vendor_id:
                    q = q.filter(Product.vendor_id == vendor_id)
                def codes(c):
                    return {pc.package_code for pc in c.package_codes} | (
                        {c.package_code} if c.package_code else set())
                fits = [c for c in q.all()
                        if not package_code or not codes(c)
                        or any(package_matches(package_code, k) for k in codes(c))]
                if len(fits) == 1:
                    resolved = fits[0]
            if resolved:
                product_code = resolved.product_code
            else:
                # Creating a product keyed on a model number would never match
                # the CP files, which carry the Product ID. Say what is missing.
                preview.append({
                    **rule,
                    # The model number, not the package code, even though the
                    # package code is the key tried first: this is what a person
                    # reads to find the row in their own sheet, and both plants
                    # head that column 晶片型號.
                    "product_code": external_code or package_code,
                    "product_id": None,
                    "param_name_matched": None,
                    "match_confidence": 0.0,
                    "rename_from": None,
                    "status": "no_product_id",
                })
                continue

        # Lookup product, within the site being imported into.
        cache_key = (vendor_id or 0, product_code)
        if cache_key not in product_cache:
            q = db.query(Product).filter(
                Product.product_code == product_code,
                Product.domain == domain,
            )
            if vendor_id:
                q = q.filter(Product.vendor_id == vendor_id)
            product_cache[cache_key] = q.first()
        product = product_cache[cache_key]

        if not product:
            # Vendor known → can auto-create the product on confirm.
            # Vendor unknown → real error, cannot import.
            preview.append({
                **rule,
                "product_id": None,
                "param_name_matched": rule["param_name_excel"] if vendor_id else None,
                "match_confidence": 0.0,
                "rename_from": None,
                    "status": "auto_create" if vendor_id else "no_vendor",
            })
            continue

        # Get DB param names
        if product.id not in param_cache:
            param_cache[product.id] = get_product_param_names(db, product.id)
        db_params = param_cache[product.id]

        # An answer someone already gave for this exact heading on this exact
        # product outranks every rule below it. 無錫 head their columns by bias
        # ("VTH  @250uA") while their tester reports VTH1 / VTH2 / VTH3 — the
        # heading fits all three and nothing can choose but a person. Once they
        # have, it is not a guess any more.
        if product.id not in alias_cache:
            alias_cache[product.id] = {
                a.sheet_name: a.param_name for a in
                db.query(ParamAlias).filter(ParamAlias.product_id == product.id).all()
            }
        alias = alias_cache[product.id].get(rule["param_name_excel"])

        # Fuzzy match
        matched, confidence = (alias, 1.0) if alias else \
            fuzzy_match_param(rule["param_name_excel"], db_params)
        if not matched:
            # Then the structured reading, for sheets written in datasheet
            # headings rather than test names.
            heading = match_datasheet_heading(rule["param_name_excel"], db_params)
            if heading:
                matched, confidence = heading, 0.9

        # Check existing rule
        if product.id not in existing_cache:
            existing_rules = (
                db.query(ReviewRule)
                .filter(ReviewRule.product_id == product.id)
                .all()
            )
            existing_cache[product.id] = {r.param_name: r for r in existing_rules}

        final_param = matched or rule["param_name_excel"]
        has_existing = final_param in existing_cache[product.id]

        # A rule stored under a name no CP file reports is the same limit under
        # a wrong name, and until now it was invisible here: the sheet was only
        # ever matched against the CP file's names, so the importer found the
        # right name, saw no rule under it, and created a second one beside the
        # first. 徐州 ended up with VTH1_250uA&Bin6 and VTH1_-250uA&Bin6 on one
        # product — the same test, one of them never measured.
        #
        # This happens for a reason that is not anyone's mistake: a spec sheet
        # usually arrives before the first delivery, so the first import has no
        # parameter names to correct itself against. When the data finally
        # shows up, nothing goes back.
        #
        # So when the match is new, look for an existing rule that means the
        # same column and that no CP file reports. The CP file is the authority
        # on what a test is called, so the rule is renamed to it rather than
        # duplicated.
        rename_from = None
        if matched and not has_existing and db_params:
            stale = [name for name in existing_cache[product.id] if name not in db_params]
            twins = [name for name in stale
                     if fuzzy_match_param(name, [matched])[1] >= 0.95]
            # One candidate only. Two stale rules that both look like this
            # column is a question about which, and renaming either would
            # silently merge two different limits.
            if len(twins) == 1:
                rename_from = twins[0]
                has_existing = True

        # Before deciding the sheet names something this product has no test
        # for: it may already have a rule for exactly this measurement, filed
        # under the other document's spelling. 徐州 keep one test under two
        # names, so re-importing the handling note asked for six confirmations
        # on products whose rules were already on file — and the import exists
        # to correct those very rules.
        #
        # Matching on family and bias, the same way the import itself folds
        # them, so the preview and the import cannot disagree about what is a
        # duplicate.
        if not matched:
            from app.services.param_resolve import same_measurement
            twin = same_measurement(
                rule["param_name_excel"] or "", existing_cache[product.id])
            if twin is not None:
                matched = twin
                has_existing = True
                confidence = 1.0

        if matched:
            status = "update_existing" if has_existing else "ready"
        elif not db_params:
            # The product carries no parameter names yet because no CP file has
            # been uploaded for it. There is nothing to match against, and that
            # is the normal state for a product whose limits are being set up
            # ahead of its first delivery — 無錫 saw all 16 rows of a new
            # 東部高科 型號 flagged "無匹配" with nothing importable. The Excel
            # name is the only name there is, so take it.
            #
            # Unless the name is a datasheet heading. "RDSON  @10V" is not a
            # test under any circumstance, so this one is not waiting for data —
            # it will need renaming when the data arrives. Still imported, since
            # losing the limits would be worse, but it must not be reported as
            # the ordinary ahead-of-delivery case: 徐州 took 32 of these in one
            # import under a label that read as "fine, just early".
            status = ("new_param_heading"
                      if _HEADING.match(rule["param_name_excel"] or "")
                      else "new_param")
        elif _HEADING.match(rule["param_name_excel"] or ""):
            # A datasheet heading the product has no test for. Importing it
            # would create a rule named "RDSON  @2.5V" that no CP file will ever
            # report: the limit would read as configured and measure nothing, so
            # this one is refused rather than left to the operator to notice.
            status = "no_cp_param"
        else:
            # The product does have parameters and none of them look like this
            # one. Still importable under the Excel name, but worth a look: it
            # is usually a renamed or mistyped 電性項目.
            status = "no_param_match"

        # What this row would change on the rule it lands on. A blank cell
        # leaves the number on file alone, so only the cells the sheet fills
        # count — the same rule the confirm step writes by.
        on_file = existing_cache[product.id]
        target = (on_file.get(matched or "") or on_file.get(rename_from or "")
                  or on_file.get(rule.get("param_name_excel") or ""))
        current = ({f: _num(getattr(target, f)) for f in LIMIT_FIELDS}
                   if target is not None else None)
        if current is None:
            changed = [f for f in LIMIT_FIELDS if rule.get(f) is not None]
            change = "new"
        else:
            changed = [f for f in LIMIT_FIELDS
                       if rule.get(f) is not None and not _same_number(rule[f], current[f])]
            change = "update" if changed else "same"

        preview.append({
            **rule,
            "product_code": product_code,
            "product_id": product.id,
            "param_name_matched": matched,
            "match_confidence": confidence,
            "rename_from": rename_from,
            "status": status,
            "current": current,
            "changed_fields": changed,
            "change": change,
        })

    return preview


LIMIT_FIELDS = ["q1_lower", "q1_upper", "q2_lower", "q2_upper", "q3_lower", "q3_upper"]


def _num(v):
    return float(v) if v is not None else None


def _same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9
