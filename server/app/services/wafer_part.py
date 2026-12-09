"""強茂 chip part numbers (WAF…).

Purchasing orders the same chip under two numbers: a "k" number and a "pcs"
number, differing only in the first digit after WAF - WAF903665 (k) and
WAF003665 (pcs). The ERP 用料表 lists k numbers, VBA files and POs use either.
They are folded to one canonical form (the pcs form) so they meet.
"""
from __future__ import annotations

import re

_WAF = re.compile(r"^\s*(WAF)\s*(\d)(\d{4,})(\S*?)\s*$", re.I)


def canonical(code: str | None) -> str | None:
    """WAF903665 -> WAF003665; WAF003665 -> WAF003665; anything else as is."""
    if code is None:
        return None
    text = str(code).strip()
    if not text:
        return None
    m = _WAF.match(text)
    if not m:
        return text.upper()
    first = "0" if m.group(2) == "9" else m.group(2)
    # A suffix ("WAF912256_CP" in the ERP report) is kept, the number folded.
    return f"WAF{first}{m.group(3)}{m.group(4).upper()}"


def find_all(text: str | None) -> list[str]:
    """Every WAF number in a free-text cell or folder name, canonical."""
    if not text:
        return []
    return [canonical(m.group(0)) for m in re.finditer(r"WAF\d{5,}", str(text), re.I)]


def chip_base(code: str | None) -> str | None:
    """The chip number without its stage suffix: WAF002568_CP -> WAF002568.

    岡山's ERP 用料表 writes about half its chips with "_CP" (1,847 of 3,516),
    VBA workbooks, CP files and products write the bare number. Compared as
    written, 352 chips of 璟茂's VBA "were not in the ERP" though they were.
    """
    c = canonical(code)
    if not c or not c.startswith("WAF"):
        return c
    return c.split("_", 1)[0]


def same_chip(column, code: str | None):
    """SQL condition: `column` holds this chip, with or without a suffix."""
    from sqlalchemy import false, or_
    base = chip_base(code)
    if not base:
        return false()
    return or_(column == base, column.like(base + "!_%", escape="!"))
