"""Turn a VBA workbook's limits into review rules.

Two questions per workbook:

1. Which product? The VBA names the chip by its WAF number. The product is
   found by that number (set by the ERP import), else by the chip model the
   ERP report gives for it; if neither exists yet, it is created under the
   chip model so the CP files that name it later land on it.

2. Which 測項 is each VBA item? The VBA records the CP-file column it reads
   (欄位). Running a vendor's template over its own sample gives the 測項 name
   at every column - the same name an upload will store - so the column maps
   the item exactly. The template whose columns best agree with the item names
   also identifies the vendor.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.config import settings
from app.models.erp_bom import ErpBomItem
from app.models.product import Product, ProductGroup
from app.models.review import ReviewRule
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.services.erp_bom import chip_model
from app.services.wafer_part import same_chip
from app.services.vba_rules import pj_types_from_name, VbaSpec


def _core(s: str) -> str:
    """'3 Igss_8' -> 'IGSS8'; 'RXDATA4--ZZT' -> 'RXDATA4'; 'VTH1_250uA' -> 'VTH1250UA'."""
    t = str(s or "").strip()
    t = re.sub(r"^\d+\s+", "", t)          # leading test number
    t = t.split("--")[0]
    return re.sub(r"[^0-9A-Za-z]", "", t).upper()


def _family(s: str) -> tuple[str, str]:
    """('IGSS', '2') for 'IGSS2_20V'; ('RXDATA', '7') for 'RXDATA7--VZ2'."""
    m = re.match(r"([A-Z]+)(\d*)", _core(s))
    return (m.group(1), m.group(2)) if m else ("", "")


def resembles(item: str, param: str) -> bool:
    a, b = _core(item), _core(param)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    # Same family of test ("IGSS2_20V" / "IGSS_OS") - but RXDATA7 is not RXDATA1.
    (la, da), (lb, db_) = _family(item), _family(param)
    return len(la) >= 2 and la == lb and (da == db_ or not da or not db_)


_COLMAP_CACHE: dict = {}


def template_columns(fmt: VendorFormat) -> dict[int, str]:
    """CP-file column -> 測項 name, from the template run over its sample."""
    key = (fmt.id, str(fmt.updated_at))
    if key in _COLMAP_CACHE:
        return _COLMAP_CACHE[key]
    from sqlalchemy.orm import object_session
    from app.services.parser.dynamic_parser import DynamicParser
    out: dict[int, str] = {}
    db = object_session(fmt)
    sample = (db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.id.desc()).first()) if db else None
    path = os.path.join(settings.UPLOAD_DIR, sample.stored_name) if sample else None
    if path and os.path.exists(path):
        try:
            p = DynamicParser.from_vendor_format("X", fmt)
            grid = p._open(path)
            p._realign(grid)
            p._follow_row_labels(grid)
            cols = p._param_columns(grid)
            names = p._param_names(grid, cols)
            cols, names = p._drop_graded_copies(grid, cols, names)
            out = dict(zip(cols, names))
        except Exception:  # noqa: BLE001
            out = {}
    _COLMAP_CACHE[key] = out
    return out


@dataclass
class ItemMatch:
    item: str
    column: int | None
    param: str | None
    scale: float | None
    sure: bool          # column and name agree


@dataclass
class Resolution:
    spec: VbaSpec
    product: Product | None = None
    product_code: str | None = None      # to create, when product is None
    vendor: Vendor | None = None
    fmt: VendorFormat | None = None
    matches: list[ItemMatch] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    # The vendor was inferred from the templates alone - say so.
    vendor_guessed: bool = False


# Traditional -> simplified, for the characters in supplier names: the ERP
# report writes 廣閎 / 綠星 / 新順微, the vendor list 广闳 / 绿星 / 新顺微.
_T2S = str.maketrans("廣閎綠順東強創圓陽漢蘭華電體導達實億鴻聯興門進發業國際龍長豐輝與韓觀傑銳邁場勝佳鈞納潔錫蘇寧開環灣廠臺訊樣規數據號"
                     , "广闳绿顺东强创圆阳汉兰华电体导达实亿鸿联兴门进发业国际龙长丰辉与韩观杰锐迈场胜佳钧纳洁锡苏宁开环湾厂台讯样规数据号")


def _name_key(name: str | None) -> str:
    return re.sub(r"\s+", "", (name or "").translate(_T2S)).lower()


def vendor_by_name(db: Session, domain: str, name: str | None) -> Vendor | None:
    """The site's vendor whose name is the ERP report's supplier name."""
    key = _name_key(name)
    if not key:
        return None
    from app.models.vendor import VendorDomain
    # Vendors are shared by all sites; one linked to this site is preferred,
    # but 广闳 linked only to 無錫 is still 岡山's 廣閎.
    same = [v for v in db.query(Vendor).all() if _name_key(v.name) == key]
    for v in same:
        sites = [d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == v.id)]
        if not sites or domain in sites:
            return v
    return same[0] if same else None


def _site_formats(db: Session, domain: str) -> list[VendorFormat]:
    from app.dependencies import formats_for_site
    return formats_for_site(db.query(VendorFormat), domain).all()


def _same_name(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and re.sub(r"\s+", "", a).lower() == re.sub(r"\s+", "", b).lower()


def _match_with(fmt: VendorFormat, spec: VbaSpec) -> tuple[int, list[ItemMatch]]:
    colmap = template_columns(fmt)
    matches, agree = [], 0
    for it in spec.items:
        param = colmap.get(it.column) if it.column else None
        sure = bool(param) and resembles(it.name, param)
        if not sure:
            # The column may have moved; a same-named 測項 elsewhere will do.
            alt = next((p for p in colmap.values() if resembles(it.name, p)), None)
            if alt and not param:
                param = alt
        agree += sure
        matches.append(ItemMatch(it.name, it.column, param, it.scale, sure))
    return agree, matches


def resolve(db: Session, domain: str, spec: VbaSpec) -> Resolution:
    res = Resolution(spec=spec)
    if spec.problems:
        res.problems = list(spec.problems)
        return res
    waf = spec.wafer_part_no
    if not waf:
        res.problems.append("找不到晶片料號（WAF）")
        return res

    product = (db.query(Product)
               .filter(Product.domain == domain, same_chip(Product.wafer_part_no, waf)).first())
    erp = (db.query(ErpBomItem)
           .filter(ErpBomItem.domain == domain, same_chip(ErpBomItem.wafer_part_no, waf)).first())
    model = chip_model(erp.wafer_type) if erp else None
    if product is None and model:
        product = (db.query(Product)
                   .filter(Product.domain == domain, Product.product_code == model).first())
    res.product = product
    res.product_code = product.product_code if product else model

    # The vendor: the product's, else the supplier the ERP report names. MOS
    # test names (IGSS, VTH) are the same at every supplier, so templates are
    # not asked who made the chip unless nothing else can say.
    vendor = product.vendor if product is not None and product.vendor else None
    if vendor is None and erp is not None:
        vendor = vendor_by_name(db, domain, erp.wafer_vendor)
    res.vendor = vendor
    # Which template reads the files this VBA reads. The VBA's item names are
    # the CP file's own column titles, so a template whose 測項 carry exactly
    # those names is the one - even another vendor's: 莫迅's "-Data.xls" files
    # are read by 新順微's template (same tester), and mapping through 莫迅's
    # own csv template gave names ("Igs_20") the uploaded lots never carry
    # ("3 Igss_20"), so no rule was ever applied. Same score: the vendor's own.
    best = ((0, 0, False), None, [])
    for f in _site_formats(db, domain):
        own = vendor is None or f.vendor_id == vendor.id
        agree, matches = _match_with(f, spec)
        exact = sum(1 for m in matches if _same_name(m.item, m.param))
        if not own and not exact:
            continue
        score = (exact, agree, own)
        if score > best[0] and (exact or agree):
            best = (score, f, matches)
    _score, fmt, matches = best
    if fmt is None and vendor is not None and spec.items and all(
            re.match(r"^\d+\s+\S", i.name or "") for i in spec.items):
        # No template's sample carries these tests (the sample is another
        # chip, tested at other conditions: 莫迅 MMN7230 runs "3 Igss_12", the
        # sample "Igs_20"). The VBA's items are the CP file's own column
        # titles - "<item no> <name>" - so they name the rules as they are.
        res.matches = [ItemMatch(i.name, i.column, i.name, i.scale, False) for i in spec.items]
    elif fmt is None:
        res.matches = [ItemMatch(i.name, i.column, None, i.scale, False) for i in spec.items]
        res.problems.append(
            "廠商 %s 在本廠區沒有可對應測項的模板（請先建立或共用模板）" % vendor.code if vendor
            else "找不到能對應這些測項的廠商模板")
    else:
        res.fmt = fmt
        res.matches = matches
        if vendor is None:
            res.vendor = db.get(Vendor, fmt.vendor_id)
            res.vendor_guessed = True
    if res.product is None and not res.product_code:
        res.problems.append("系統裡沒有這個晶片的型號，ERP 用料表也查不到，請先匯入用料表")
    return res


@dataclass
class RulePlan:
    group: str | None          # None = the product's own rules
    param: str
    q2: tuple
    q3: tuple
    scale: float | None
    status: str                # new | changed | same
    before: dict | None = None


def plan_rules(db: Session, res: Resolution) -> list[RulePlan]:
    """What importing would write. Nothing is changed."""
    if res.problems and not res.matches:
        return []
    groups = res.spec.groups
    single = len(groups) == 1
    own_group, _pjs = group_of(res.spec)
    existing: dict[tuple, ReviewRule] = {}
    if res.product is not None:
        gname = {g.id: g.name for g in res.product.groups}
        for r in db.query(ReviewRule).filter(ReviewRule.product_id == res.product.id):
            existing[(gname.get(r.group_id) if r.group_id else None, r.param_name)] = r
    plans = []
    for g in groups:
        # 岡山: one workbook per finished product, several finished products
        # on one chip - each its own group, or the second would overwrite the
        # first. 莫迅's one-workbook-many-products keeps its own group names.
        gkey = own_group if own_group else (None if single else g.name)
        for j, m in enumerate(res.matches):
            if not m.param:
                continue
            q2 = g.q2.get(j, (None, None))
            q3 = g.q3.get(j, (None, None))
            if q2 == (None, None) and q3 == (None, None):
                continue
            scale = m.scale if m.scale not in (None, 1, 1.0) else None
            old = existing.get((gkey, m.param))
            if old is None:
                status, before = "new", None
            else:
                cur = ((old.q2_lower, old.q2_upper), (old.q3_lower, old.q3_upper), old.scale)
                status = "same" if cur == (q2, q3, scale) else "changed"
                before = {"q2": list(cur[0]), "q3": list(cur[1]), "scale": cur[2]}
            plans.append(RulePlan(gkey, m.param, q2, q3, scale, status, before))
    return plans


def apply_rules(db: Session, domain: str, res: Resolution, plans: list[RulePlan],
                user_id: int | None) -> dict:
    """Write the plan. Creates the product (and groups) when needed."""
    product = res.product
    if product is None:
        product = Product(product_code=res.product_code, domain=domain,
                          vendor_id=res.vendor.id if res.vendor else None,
                          wafer_part_no=res.spec.wafer_part_no)
        db.add(product)
        db.flush()
        res.product = product
    elif not product.wafer_part_no:
        product.wafer_part_no = res.spec.wafer_part_no
    for key, (_before, after) in settings_changes(product, res.spec).items():
        setattr(product, key, after)
    _record_aliases(db, product.id, res.matches)
    groups = {g.name: g for g in product.groups}
    created = updated = 0
    for pl in plans:
        if pl.status == "same":
            continue
        gid = None
        if pl.group:
            g = groups.get(pl.group)
            if g is None:
                import json
                spec_group = next((x for x in res.spec.groups if x.name == pl.group), None)
                pjs = spec_group.pj_types if spec_group is not None else group_of(res.spec)[1]
                g = ProductGroup(product_id=product.id, name=pl.group[:200],
                                 pj_types=json.dumps(pjs, ensure_ascii=False),
                                 sort_order=len(groups))
                # Through the relationship, so the next workbook for this chip
                # in the same import sees it.
                product.groups.append(g)
                db.add(g)
                db.flush()
                groups[pl.group] = g
            gid = g.id
        rule = (db.query(ReviewRule)
                .filter(ReviewRule.product_id == product.id, ReviewRule.param_name == pl.param,
                        (ReviewRule.group_id == gid) if gid else ReviewRule.group_id.is_(None))
                .first())
        if rule is None:
            rule = ReviewRule(product_id=product.id, param_name=pl.param, group_id=gid,
                              created_by=user_id)
            db.add(rule)
            created += 1
        else:
            updated += 1
        rule.q2_lower, rule.q2_upper = pl.q2
        rule.q3_lower, rule.q3_upper = pl.q3
        rule.scale = pl.scale
    own_group, _pjs = group_of(res.spec)
    accept = _accept(res.spec)
    if own_group and accept is not None and own_group in groups:
        groups[own_group].accept_yield = accept
    db.flush()
    return {"product_code": product.product_code, "created": created, "updated": updated}


def _accept(spec):
    a = spec.acceptance_yield
    return a if a and 0 < a <= 1 else None


def group_of(spec) -> tuple:
    """(group name, PJ Types) a single-product workbook's rules are filed
    under: its finished product, from the file name. (None, []) for a
    workbook that names its own groups (莫迅) or no product at all."""
    groups = getattr(spec, "groups", None) or []
    if getattr(spec, "multi_group", False) and len(groups) != 1:
        return None, []
    # 莫迅's many-products layout holding one product (岡山 use it for single
    # products too: PZ1AL9V1B, SV5100) is a single-product workbook.
    label = spec.product_label or (groups[0].name if groups else None)
    pjs = pj_types_from_name(spec.file_name, label)
    return ("/".join(pjs)[:200] or None), pjs


def group_settings(product, spec) -> dict:
    """{field: (now, from VBA)} for the finished product's own settings: its
    允收良率 (85% / 90% / 95% differ by finished product)."""
    name, _ = group_of(spec)
    accept = _accept(spec)
    if not name or accept is None:
        return {}
    group = next((g for g in (product.groups if product is not None else []) if g.name == name), None)
    now = group.accept_yield if group is not None else None
    if now is not None and abs(float(now) - accept) < 1e-9:
        return {}
    return {"group_accept_yield": (now, accept)}


def settings_changes(product, spec) -> dict:
    """{field: (now, from VBA)} for the chip's die settings the workbook would
    change: CP 總Die數, edge bins, and - for a workbook of several products -
    晶片允收良率. A blank in the workbook changes nothing.

    One workbook per finished product (岡山): the chip's settings are shared by
    all of them, so a second workbook does not overwrite the first - edge bins
    are added to (33 in one, 47 in another: both are edge), the total die is
    kept once set, and the 允收良率 goes to the finished product's group.
    """
    per_product = group_of(spec)[0] is not None
    bins = [str(b) for b in spec.edge_bins]
    if per_product and product is not None and product.edge_bins:
        have = [b.strip() for b in str(product.edge_bins).split(",") if b.strip()]
        bins = have + [b for b in bins if b not in have]
    want = {
        "total_die": None if (per_product and product is not None and product.total_die) else spec.total_die,
        "edge_bins": ",".join(bins) or None,
        "accept_yield": None if per_product else _accept(spec),
    }
    out = {}
    for key, value in want.items():
        if value is None:
            continue
        now = getattr(product, key, None) if product is not None else None
        if now is None or (str(now) != str(value) and not (
                isinstance(value, float) and now is not None and abs(float(now) - value) < 1e-9)):
            out[key] = (now, value)
    return out


def _record_aliases(db: Session, product_id: int, matches) -> None:
    """The VBA's own item name is the column title in the vendor's other file
    layout (莫迅: csv "Igs_20", -Data.xls "3 Igss_20"). Recorded as another
    spelling of the rule's test, so lots read from either layout are judged."""
    from app.models.param_alias import ParamAlias
    for m in matches:
        if not m.param or not m.item or _same_name(m.item, m.param):
            continue
        row = (db.query(ParamAlias)
               .filter(ParamAlias.product_id == product_id, ParamAlias.sheet_name == m.item).first())
        if row is None:
            db.add(ParamAlias(product_id=product_id, sheet_name=m.item[:100], param_name=m.param[:50]))
        else:
            row.param_name = m.param[:50]
