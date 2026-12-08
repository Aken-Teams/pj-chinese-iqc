"""Read 強茂's PJ Type 測規 PDF (PAN JIT INTERNATIONAL INC. INTERNAL SPEC.).

One page per spec (two for a dual part: N-MOS / P-MOS), a header block -
TYPE, S. NO (the document number the ERP 用料表 cites), REVISION, PACKAGE,
FAMILY - and one row per test:

  T6  RDON1  VGS=4.5V, ID=1A  27~53  27~53  27~55  27~56  mΩ  V  V
      no     symbol / condition  PROBING FINAL TEST QC CUSTOMER  unit MIN MAX

The station columns differ between documents (PROBING / FINAL TEST / QC /
CUSTOMER, or PRO / QC / CUSTOMER, sometimes PAT columns too), so they are read
off the header row. A single number is a lower or an upper limit depending on
which of MIN / MAX is ticked, which only the ticks' positions on the page say -
so rows are read from the words with their x positions, not from the text.
Some rows come out of the PDF with every character doubled ("TT77 VVTTHH");
those are collapsed.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

_ROW = re.compile(r"^T+\d+$")
_VALUE = re.compile(r"^-?\d*\.?\d+(?:~-?\d*\.?\d+)?$")
_STATIONS = [("probing", ("PROBING", "PRO")), ("final", ("FINAL",)), ("qc", ("QC",)),
             ("customer", ("CUSTOMER",))]


@dataclass
class SpecItem:
    no: str
    symbol: str
    condition: str
    limits: dict = field(default_factory=dict)   # station -> [lower, upper]
    unit: str | None = None


@dataclass
class SpecSection:
    doc_no: str | None
    revision: str | None
    pj_type: str | None
    family: str | None
    package: str | None
    section: str = ""                            # "N-MOS" / "P-MOS" / ""
    items: list[SpecItem] = field(default_factory=list)


def _undouble(text: str) -> str:
    """"VVTTHH" -> "VTH", "1100mAA" -> "10mA": collapse each doubled pair."""
    out, i = [], 0
    while i < len(text):
        out.append(text[i])
        i += 2 if i + 1 < len(text) and text[i + 1] == text[i] else 1
    return "".join(out)


def _doubled(token: str) -> bool:
    """Most of the token is doubled pairs: collapsing them shrinks it to well
    under its length ("VVGGSS=00VV," -> "VGS=0V,"), which an ordinary word
    ("BVDSS1", "ID=100uA") does not."""
    return len(token) >= 4 and len(_undouble(token)) <= 0.7 * len(token)


def _meta(text: str, label: str) -> str | None:
    m = re.search(label + r"\s*[：:]\s*([^\s：:]+)", text)
    return m.group(1).strip() if m else None


def _num(s: str):
    try:
        return float(s)
    except ValueError:
        return None


def _lines(words, tol=3.0):
    """Words grouped into lines by their top, left to right."""
    rows: list[list] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0]["top"] - w["top"]) <= tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [sorted(r, key=lambda w: w["x0"]) for r in rows]


def _centre(w):
    return (w["x0"] + w["x1"]) / 2


def parse_page(page, text: str) -> SpecSection | None:
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    lines = _lines(words)
    header = next((ln for ln in lines if any(w["text"] == "SYMBOL" for w in ln)), None)
    if header is None:
        return None
    # Station columns, in page order, by the header's words.
    stations = []
    for w in header:
        t = w["text"].upper()
        for key, names in _STATIONS:
            if t in names and key not in [k for k, _x in stations]:
                stations.append((key, _centre(w)))
    stations.sort(key=lambda s: s[1])
    # MIN / MAX tick columns: on the header line or the one below it.
    idx = lines.index(header)
    ticks = {}
    for ln in lines[max(0, idx - 2): idx + 3]:
        for w in ln:
            if w["text"].upper() in ("MIN", "MAX"):
                ticks[w["text"].upper()] = _centre(w)

    sec = SpecSection(doc_no=_meta(text, r"S\.\s*NO"), revision=_meta(text, "REVISION"),
                      pj_type=_meta(text, "TYPE"), family=_meta(text, "FAMILY"),
                      package=_meta(text, "PACKAGE"))
    for tag in ("N-MOS", "P-MOS"):
        if tag in text:
            sec.section = tag

    for ln in lines[idx + 1:]:
        first = ln[0]["text"]
        if not _ROW.match(first):
            continue
        # Doubled characters are collapsed word by word: a row can come out
        # doubled in its symbol and condition but not its number (T12 of
        # PJS6601-AU: "BBVVDDSSSS11  VVGGSS=00VV"). A value is collapsed only
        # with its tilde doubled too ("00.4422~~11.1144").
        toks = [dict(w, text=_undouble(w["text"]) if (
            "~~" in w["text"] or (not _VALUE.match(w["text"]) and _doubled(w["text"])))
            else w["text"]) for w in ln]
        no = toks[0]["text"]
        rest = toks[1:]
        # Symbol until the condition (a token with "=" or starting with "=").
        ci = next((i for i, w in enumerate(rest) if "=" in w["text"]), len(rest))
        symbol = " ".join(w["text"] for w in rest[:ci]).strip()
        vi = next((i for i in range(ci, len(rest))
                   if _VALUE.match(rest[i]["text"]) and "=" not in rest[i]["text"]
                   and not (i > ci and rest[i - 1]["text"].endswith(("=", "/", "-")))
                   and _centre(rest[i]) >= (stations[0][1] - 40 if stations else 0)), len(rest))
        condition = " ".join(w["text"] for w in rest[ci:vi]).strip()
        values = rest[vi:]
        item = SpecItem(no=no, symbol=symbol, condition=condition)
        # Station values by position: each value to the nearest station column.
        used = set()
        for w in values:
            t = w["text"]
            if _VALUE.match(t) and stations:
                key = min(stations, key=lambda s: abs(s[1] - _centre(w)))[0]
                if key in used:
                    continue
                used.add(key)
                if "~" in t:
                    lo, hi = (_num(x) for x in t.split("~", 1))
                    # P-MOS writes "-0.2~-2": the range, low end first.
                    if lo is not None and hi is not None and lo > hi:
                        lo, hi = hi, lo
                    item.limits[key] = [lo, hi]
                else:
                    item.limits[key] = [_num(t), None]       # side fixed below
        # Unit: the first non-value, non-dash word after the station values.
        tail = [w for w in values if not _VALUE.match(w["text"]) and w["text"] not in ("-", "--")]
        tick_x = list(ticks.values())
        unit_words = [w for w in tail if not (tick_x and min(abs(_centre(w) - x) for x in tick_x) < 14
                                              and w["text"].upper() == "V")]
        if unit_words:
            item.unit = unit_words[0]["text"]
        elif tail:
            item.unit = tail[0]["text"]
        u = item.unit or ""
        if len(u) >= 2 and len(u) % 2 == 0 and all(u[i] == u[i + 1] for i in range(0, len(u), 2)):
            item.unit = _undouble(u)                      # "VV" on a doubled row
        # A single number: lower or upper by the tick under MIN / MAX.
        if ticks:
            ticked = {k for k, x in ticks.items()
                      if any(w["text"].upper() == "V" and abs(_centre(w) - x) < 14 for w in tail)}
            only_max = ticked == {"MAX"}
            for key, lim in item.limits.items():
                if lim[1] is None and lim[0] is not None and only_max:
                    item.limits[key] = [None, lim[0]]
        sec.items.append(item)
    return sec if sec.items else None


def parse(path: str) -> list[SpecSection]:
    import pdfplumber
    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if "SYMBOL" not in text:
                continue
            sec = parse_page(page, text)
            if sec is not None:
                if not sec.doc_no:
                    m = re.search(r"\b([A-Z]{2}\d{2}[A-Z]*-QI\d+)\b", os.path.basename(path))
                    sec.doc_no = m.group(1) if m else None
                out.append(sec)
    return out
