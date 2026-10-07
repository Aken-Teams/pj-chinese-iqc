"""Build the review-rule spreadsheet a site fills in and sends back.

There is one template, modelled on 徐州's 晶片CP data審核管控標準: a sheet per
vendor, one row per product, and each electrical item spanning Q1/Q2/Q3 with an
L and U limit each. `rules_import_parser` reads exactly this shape, so what goes
out comes back in without translation.

Two things are filled in before the file leaves, and they are the point of the
exercise:

* The parameter rows carry the names the vendor's own CP files use — VTH1,
  VTH2, VTH3 as separate columns, not one generic "VTH". 無錫's own sheet named
  items generically and only 4 of 30 rows could be matched to a real parameter;
  naming them here removes the guesswork at source.

* Q1 is pre-filled from the CP files. Q1 is defined as the vendor's own CP
  limits, so the system already knows it — 9 of 10 stored Q1 rules match their
  CP file exactly. That leaves the site with only Q2 (and optionally Q3) to
  enter, which is the part only they know.
"""

from __future__ import annotations

import io
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.spec import CpSpec
from app.models.vendor import Vendor

# CP | TMTT | 特規, each with a lower and an upper limit.
#
# These used to be headed Q1 | Q2 | Q3 over L LIMIT | U LIMIT. 徐州 asked for
# one vocabulary across the system (CP coding test-MBU3.pptx p4), and their
# own 電性管控表 already heads these columns CP / TMTT / 特規 over Min / Max,
# so the sheet now goes out in the names the people filling it in use. The
# importer reads both spellings, which is what lets this change land without
# stranding every sheet exported before it.
Q_LEVELS = ("CP", "TMTT", "特規")
LIMIT_LABELS = ("Min", "Max")
COLS_PER_PARAM = len(Q_LEVELS) * 2
FIRST_DATA_COL = 4          # column D, matching the importer

HEADER_NOTE = (
    "電性管控項目：\n"
    "CP L&U Limit 與供應商 CP data 管控一致（系統已依 CP 檔案帶出，可修改）\n"
    "TMTT L&U Limit 由本廠自行制定，看管控項目的良率\n"
    "特規 選填"
)

_HEAD_FILL = PatternFill("solid", fgColor="EFE9E1")
_LEVEL_FILL = PatternFill("solid", fgColor="F7F4F0")
_BORDER = Border(*[Side(style="thin", color="C9C1B6")] * 4)


def current_version(db: Session, domain: Optional[str]) -> int:
    """The site's ruleset version — 0 until the first import."""
    latest = (db.query(RuleRevision)
              .filter(RuleRevision.domain == domain)
              .order_by(RuleRevision.version.desc())
              .first())
    return latest.version if latest else 0


def _params_for_product(db: Session, product: Product) -> list[str]:
    """Parameter names as the vendor's CP files spell them.

    Taken from the most recent lot: a fab that renames a parameter between
    programs should have the sheet follow the newer file, not the oldest one.

    Falls back to the names the stored rules already use when there is no lot.
    A product can carry limits with no CP data behind it — 無錫 entered 16 rules
    for PJ0074N600F1R3 whose upload then failed — and returning nothing here
    dropped that product out of the site's own round-trip file, so the limits
    they had typed in could not be edited and came back empty on re-import.
    """
    lot = (db.query(Lot)
           .filter(Lot.product_id == product.id)
           .order_by(Lot.upload_time.desc(), Lot.id.desc())
           .first())
    seen, names = set(), []
    if lot:
        for spec in db.query(CpSpec).filter(CpSpec.lot_id == lot.id).all():
            if spec.param_name not in seen:
                seen.add(spec.param_name)
                names.append(spec.param_name)
    if names:
        return names
    for rule in (db.query(ReviewRule)
                 .filter(ReviewRule.product_id == product.id)
                 .order_by(ReviewRule.id).all()):
        if rule.param_name not in seen:
            seen.add(rule.param_name)
            names.append(rule.param_name)
    return names


def _cp_limits(db: Session, product: Product) -> dict[str, tuple]:
    lot = (db.query(Lot)
           .filter(Lot.product_id == product.id)
           .order_by(Lot.upload_time.desc(), Lot.id.desc())
           .first())
    if not lot:
        return {}
    return {s.param_name: (s.lower_limit, s.upper_limit)
            for s in db.query(CpSpec).filter(CpSpec.lot_id == lot.id).all()}


def build_rules_workbook(db: Session, domain: Optional[str]) -> tuple[bytes, int]:
    """Return (xlsx bytes, version) for one site.

    A product is written when it has CP data or when someone has already set
    limits for it.

    The first half of that was the original rule, and on its own it was wrong:
    it also dropped products the site had configured deliberately. 無錫 entered
    16 rules for PJ0074N600F1R3 and its upload then failed, so the product had
    no lot, so the export left it out entirely — the one file they edit their
    limits in did not contain the limits they had just entered. A product that
    has neither data nor rules is still skipped; that is the case the rule was
    written for (無錫 once held 32 rules for 捷捷微 products it has no files
    for — those have rules, so they now appear, which is correct: they are
    visible in 審核規則 and the export should agree with it).
    """
    version = current_version(db, domain)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    vendors = db.query(Vendor).order_by(Vendor.code).all()
    wrote_any = False

    for vendor in vendors:
        # `_params_for_product` decides this now: it returns the CP file's
        # parameter names, or the stored rules' names when there is no file.
        # Empty means the product has neither, and there is nothing to write a
        # column for.
        products = [
            p for p in db.query(Product)
            .filter(Product.vendor_id == vendor.id, Product.domain == domain)
            .order_by(Product.product_code).all()
            # Neither "XRW_default" nor a blank code is a product. The first is
            # the bucket an upload lands in when the parser could not read a
            # code — 徐州's holds 17 unrelated lots, and a limit set on it would
            # be checked against all of them at once. The second is what is left
            # when it could not read one at all, and it wrote a row of limits
            # into the sheet under no name, floating above the real data.
            if (p.product_code or '').strip()
            and not p.product_code.endswith('_default')
            and _params_for_product(db, p)
        ]
        if not products:
            continue

        # Every product's parameters, in first-seen order, so one row per
        # product lines up under a shared set of columns.
        params: list[str] = []
        for p in products:
            for name in _params_for_product(db, p):
                if name not in params:
                    params.append(name)

        ws = wb.create_sheet(vendor.code)
        ws.cell(1, 1, "產品型號")
        ws.cell(1, 2, "%s Product ID" % vendor.code)
        ws.cell(1, 3, "%s 對外型號" % vendor.code)
        note = ws.cell(1, FIRST_DATA_COL, HEADER_NOTE)
        note.alignment = Alignment(wrap_text=True, vertical="top")
        for col in range(1, 4):
            ws.cell(1, col).font = Font(bold=True)

        for i, name in enumerate(params):
            base = FIRST_DATA_COL + i * COLS_PER_PARAM
            cell = ws.cell(2, base, name)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center")
            ws.merge_cells(start_row=2, start_column=base,
                           end_row=2, end_column=base + COLS_PER_PARAM - 1)
            for j, level in enumerate(Q_LEVELS):
                lc = base + j * 2
                lv = ws.cell(3, lc, level)
                lv.font = Font(bold=True)
                lv.alignment = Alignment(horizontal="center")
                lv.fill = _LEVEL_FILL
                ws.merge_cells(start_row=3, start_column=lc,
                               end_row=3, end_column=lc + 1)
                for k, label in enumerate(LIMIT_LABELS):
                    h = ws.cell(4, lc + k, label)
                    h.font = Font(size=9)
                    h.fill = _HEAD_FILL
                    h.alignment = Alignment(horizontal="center")

        for r, product in enumerate(products, start=5):
            # Column A is only a label; the importer keys on column B.
            ws.cell(r, 1, product.product_code)
            ws.cell(r, 2, product.product_code).font = Font(bold=True)
            # The column has always been headed 對外型號 and always left empty.
            # Writing it means an exported sheet carries the mapping back out
            # again, instead of the knowledge living only in 徐州's own file.
            if product.external_code:
                ws.cell(r, 3, product.external_code)
            rules = {rule.param_name: rule for rule in db.query(ReviewRule)
                     .filter(ReviewRule.product_id == product.id).all()}
            cp = _cp_limits(db, product)
            own = set(_params_for_product(db, product))
            for i, name in enumerate(params):
                base = FIRST_DATA_COL + i * COLS_PER_PARAM
                if name not in own:
                    # This vendor has the parameter, this product does not.
                    ws.cell(r, base, "/")
                    continue
                rule = rules.get(name)
                q1 = ((rule.q1_lower, rule.q1_upper) if rule
                      and (rule.q1_lower is not None or rule.q1_upper is not None)
                      else cp.get(name, (None, None)))
                pairs = [q1,
                         (rule.q2_lower, rule.q2_upper) if rule else (None, None),
                         (rule.q3_lower, rule.q3_upper) if rule else (None, None)]
                for j, (lo, hi) in enumerate(pairs):
                    for k, v in enumerate((lo, hi)):
                        c = ws.cell(r, base + j * 2 + k,
                                    float(v) if v is not None else None)
                        c.border = _BORDER

        ws.freeze_panes = "D5"
        ws.column_dimensions["A"].width = 22
        ws.column_dimensions["B"].width = 20
        ws.column_dimensions["C"].width = 20
        ws.row_dimensions[1].height = 62
        for i in range(len(params) * COLS_PER_PARAM):
            ws.column_dimensions[get_column_letter(FIRST_DATA_COL + i)].width = 13
        wrote_any = True

    if not wrote_any:
        ws = wb.create_sheet("EMPTY")
        ws.cell(1, 1, "此廠區目前沒有任何有資料的產品，請先上傳 CP 檔案。")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), version
