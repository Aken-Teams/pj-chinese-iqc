"""Turn the PJ Type 測規 of a chip's finished products into its review rules.

What 岡山's engineers do by hand (checked against MMN7230's VBA, built from
the very PDFs in 資料彙整/2.審查規格範例/PJ Type測規):

  1. The ERP 用料表 lists the chip's finished products, each with its PJ Type,
     package and 測規 document number.
  2. A 測規 test is taken when the chip's CP program runs the same test under
     the same condition: IGSS1 VGS=12V answers "3 Igss_12", VTH ID=250uA
     "8 Vth_250", RDON4 VGS=1.8V "16 Rds_1.8", BVDSS2 ID=250uA "13 Bvds0_250",
     VFSD "19 Vdson". Continuity checks, ABSDEL / DIVID and tests the CP
     program does not run at that condition are left out.
  3. PROBING becomes 內規, QC becomes QC.
  4. RDS is a finished-product figure: the package adds resistance, so the
     chip's limit is the 測規's less the 封裝阻抗 (PJA3412 on SOT-23: RDON4
     45~90 -> 35~80 with 10 mΩ; PJC7406 on SOT-323 with 30).
  5. The 測規 is in nA / mΩ, the CP file in A / Ω: the multiplier converts.
  6. PJ Types whose resulting rules are the same are one group
     (測規內容相同的 PJ Type 視為同一組).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.models.erp_bom import ErpBomItem
from app.services.wafer_part import same_chip
from app.models.pat import PjTypeSpec
from app.models.product import Product
from app.models.review import ReviewRule

_SKIP = re.compile(r"^(CONT|ABS|DIVID|DEL)", re.I)


def spec_family(symbol: str) -> str | None:
    s = re.sub(r"[^A-Z]", "", (symbol or "").upper())
    if _SKIP.match(s):
        return None
    for fam, pre in (("IGSS", "IGSS"), ("IDSS", "IDSS"), ("VTH", "VTH"), ("RDS", "RDON"),
                     ("RDS", "RDS"), ("BV", "BVDSS"), ("VF", "VFSD"), ("VF", "VSD")):
        if s.startswith(pre):
            return fam
    return None


def cp_family(name: str) -> str | None:
    s = re.sub(r"^\d+\s+", "", (name or "").strip()).lower()
    for fam, pre in (("IGSS", "igs"), ("IDSS", "ids"), ("VTH", "vth"), ("RDS", "rds"),
                     ("BV", "bvd"), ("VF", "vdson"), ("VF", "vfsd"), ("VF", "vsd"), ("VF", "vf")):
        if s.startswith(pre):
            return fam
    return None


def _cond_value(cond: str, key: str):
    """The number given for KEY in a condition: "VGS=4.5V, ID=1A" -> 4.5 for VGS."""
    m = re.search(key + r"\s*=\s*(-?\d*\.?\d+)\s*([munpk]?)", cond or "", re.I)
    if not m:
        return None
    return float(m.group(1)), m.group(2).lower()


_SPEC_KEY = {"IGSS": "VGS", "IDSS": "VDS", "VTH": "ID", "RDS": "VGS", "BV": "ID", "VF": "IS"}


def spec_key(item: dict):
    fam = spec_family(item["symbol"])
    if fam is None:
        return None
    return fam, _cond_value(item["condition"], _SPEC_KEY[fam])


def cp_key(name: str):
    """("IGSS", (-12.0, "")) for "4 Igss_-12"; "Ids_Inv40" is -40; "Rds_4p5" 4.5;
    "Bvds1_10m" (10, "m"). No number (Vdson): (fam, None)."""
    fam = cp_family(name)
    if fam is None:
        return None
    tail = re.sub(r"^\d+\s+", "", name.strip())
    m = re.search(r"_(inv)?(-?\d+(?:[.p]\d+)?)([munpk]?)", tail, re.I)
    if not m:
        return fam, None
    v = float(m.group(2).replace("p", "."))
    if m.group(1):
        v = -v
    return fam, (v, m.group(3).lower())


def _same(a, b, fam: str) -> bool:
    if a is None or b is None:
        return False
    va, ua = a
    vb, ub = b
    if abs(va - vb) > 1e-9:
        return False
    # BV current: "10mA" against "10m", "250uA" against "250" (µA by default).
    if fam == "BV":
        return (ua or "u") == (ub or "u")
    return True


# The 測規's unit against the CP file's, per test family: multiply a reading
# by this to have it in the 測規's unit.
_UNIT = {"na": 1e9, "ua": 1e6, "ma": 1e3, "a": 1.0, "mω": 1e3, "mohm": 1e3, "ω": 1.0, "v": 1.0, "mv": 1e3}


def default_scale(spec_unit: str | None, fam: str) -> float | None:
    u = (spec_unit or "").strip().lower().replace("ohm", "ω")
    s = _UNIT.get(u)
    return s if s not in (None, 1.0) else None


@dataclass
class Proposal:
    groups: list = field(default_factory=list)       # {name, pjTypes, parts, rules}
    missing: list = field(default_factory=list)      # PJ Types without a 測規
    unmatched: list = field(default_factory=list)    # 測規 tests no CP test answers
    impedance: dict = field(default_factory=dict)    # PJ Type -> mΩ used
    packages: dict = field(default_factory=dict)     # PJ Type -> package
    cp_tests: list = field(default_factory=list)


def _latest_specs(db: Session, domain: str | None, doc_nos) -> dict[str, list[PjTypeSpec]]:
    q = db.query(PjTypeSpec).filter(PjTypeSpec.doc_no.in_(list(doc_nos) or [""]))
    if domain:
        q = q.filter((PjTypeSpec.domain == domain) | PjTypeSpec.domain.is_(None))
    best: dict[tuple, PjTypeSpec] = {}
    for s in q.order_by(PjTypeSpec.id):
        k = (s.doc_no, s.section or "")
        if k not in best or (s.revision or "") >= (best[k].revision or ""):
            best[k] = s
    out: dict[str, list] = {}
    for (doc, _sec), s in best.items():
        out.setdefault(doc, []).append(s)
    return out


def cp_tests_for(db: Session, product: Product) -> list[str]:
    """The chip's CP tests: what its lots measured, else its rules' names and
    their recorded spellings."""
    from sqlalchemy import text
    from app.models.param_alias import ParamAlias
    names = [r[0] for r in db.execute(text("""
        SELECT DISTINCT ev.param_name FROM electrical_values ev
        JOIN die_data d ON ev.die_id = d.id JOIN wafers w ON d.wafer_id = w.id
        JOIN lots l ON w.lot_id = l.id WHERE l.product_id = :p"""), {"p": product.id})]
    if not names:
        names = sorted({r[0] for r in db.query(ReviewRule.param_name)
                        .filter(ReviewRule.product_id == product.id)}
                       | {a.sheet_name for a in db.query(ParamAlias)
                          .filter(ParamAlias.product_id == product.id)})
    if not names and product.vendor_id:
        # Nothing uploaded for this chip yet: the tests its vendor's templates
        # read, which is what its CP files will carry.
        from app.models.vendor import VendorFormat
        from app.services.vba_import import template_columns
        seen: list[str] = []
        for fmt in db.query(VendorFormat).filter(VendorFormat.vendor_id == product.vendor_id):
            try:
                cols = template_columns(fmt)
            except Exception:  # noqa: BLE001 - a template without a readable sample
                continue
            seen += [n for n in cols.values() if n and n not in seen]
        names = seen
    return names


def _match(items: list[dict], cp_names: list[str]):
    """{cp name: 測規 item} and the 測規 items left over."""
    keyed = [(n, cp_key(n)) for n in cp_names]
    keyed = [(n, k) for n, k in keyed if k]
    taken, used, left = {}, set(), []
    for it in items:
        sk = spec_key(it)
        if sk is None:
            continue
        fam, val = sk
        hit = None
        for n, (cfam, cval) in keyed:
            if cfam != fam or n in taken:
                continue
            if cval is None and fam == "VF":
                hit = n
                break
            if _same(val, cval, fam):
                hit = n
                break
        if hit:
            taken[hit] = it
            used.add(id(it))
        elif not any(spec_key(x) == sk and id(x) in used for x in items):
            left.append(it)
    return taken, left


def _limits(item: dict, station: str, fam: str, imp: float) -> list:
    lo, hi = (item.get("limits", {}).get(station) or [None, None])
    if fam == "RDS" and imp:
        lo = lo - imp if lo is not None else None
        hi = hi - imp if hi is not None else None
    r = lambda v: None if v is None else round(v, 6)  # noqa: E731
    return [r(lo), r(hi)]


def propose(db: Session, product: Product, impedance: dict | None = None,
            cp_names: list[str] | None = None) -> Proposal:
    out = Proposal()
    saved = json.loads(product.package_impedance) if product.package_impedance else {}
    imp_in = {**saved, **(impedance or {})}
    out.cp_tests = cp_names if cp_names is not None else cp_tests_for(db, product)
    # By item number, as the CP program lists them: "3 Igss_12" before "13 Bvds0_250".
    out.cp_tests = sorted(out.cp_tests, key=lambda n: [int(x) if x.isdigit() else x.lower()
                                                       for x in re.split(r"(\d+)", n)])
    if not product.wafer_part_no:
        return out
    erp = (db.query(ErpBomItem)
           .filter(ErpBomItem.domain == product.domain, same_chip(ErpBomItem.wafer_part_no, product.wafer_part_no))
           .all())
    erp = [e for e in erp if e.pj_type and e.pj_type.upper() != "N/A"]
    by_type: dict[str, dict] = {}
    for e in erp:
        t = by_type.setdefault(e.pj_type, {"parts": set(), "package": e.pj_package, "docs": set()})
        t["parts"].add(e.product_part_no)
        if e.doc_no:
            t["docs"].add(e.doc_no)
    specs = _latest_specs(db, product.domain, {d for t in by_type.values() for d in t["docs"]})
    existing = {r.param_name: r for r in db.query(ReviewRule).filter(ReviewRule.product_id == product.id)}

    rulesets: dict[str, list] = {}
    for pj, info in sorted(by_type.items()):
        out.packages[pj] = info["package"]
        sections = [s for d in info["docs"] for s in specs.get(d, [])]
        if not sections:
            out.missing.append({"pjType": pj, "docNos": sorted(info["docs"]), "package": info["package"]})
            continue
        # A dual part's section: the one the chip's tests answer best.
        best = max(sections, key=lambda s: len(_match(json.loads(s.items or "[]"), out.cp_tests)[0]))
        items = json.loads(best.items or "[]")
        taken, left = _match(items, out.cp_tests)
        imp = float(imp_in.get(pj, 0) or 0)
        out.impedance[pj] = imp
        rules = []
        for name in out.cp_tests:
            it = taken.get(name)
            if not it:
                continue
            fam = spec_family(it["symbol"])
            prev = existing.get(name)
            scale = float(prev.scale) if prev is not None and prev.scale not in (None, 0) else \
                default_scale(it.get("unit"), fam)
            rules.append({"param": name, "item": f'{it["no"]} {it["symbol"]} {it["condition"]}'.strip(),
                          "unit": it.get("unit"), "q2": _limits(it, "probing", fam, imp),
                          "q3": _limits(it, "qc", fam, imp), "scale": scale})
        rulesets[pj] = rules
        out.unmatched += [{"pjType": pj, "item": f'{it["no"]} {it["symbol"]} {it["condition"]}'.strip()}
                          for it in left]

    # PJ Types with the same rules are one group.
    groups: dict[str, dict] = {}
    for pj, rules in rulesets.items():
        sig = json.dumps([(r["param"], r["q2"], r["q3"], r["scale"]) for r in rules])
        g = groups.setdefault(sig, {"pjTypes": [], "parts": [], "rules": rules})
        g["pjTypes"].append(pj)
        g["parts"] += sorted(by_type[pj]["parts"])
    for g in groups.values():
        g["name"] = "/".join(sorted(g["parts"]))[:200]
        out.groups.append(g)
    out.groups.sort(key=lambda g: g["name"])
    return out
