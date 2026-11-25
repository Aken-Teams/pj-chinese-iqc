# -*- coding: utf-8 -*-
"""Which rule answers for which measured parameter.

A spec sheet names a measurement the way a datasheet does — "BVDSS @250uA" —
and a test program names a test: "BVDS1_250uA&Bin5". Both are right in their own
document. The review engine resolves one to the other when it judges, and the
rule itself is never rewritten: a CP upload must not edit the specification it
is judged against.

This lives on its own because two places need the same answer and they were
disagreeing. The engine resolved the name and applied the limit; the rules list
checked for an exact match and marked the very same rule as never checked. The
customer was then asked to correct a name that was already working.

One rule per parameter, or none. Two rules that could both mean a parameter is a
question about which test the limit was for, and only the person who wrote it
can answer that.
"""
from __future__ import annotations

import re

from app.services.rules_import_parser import (
    fuzzy_match_param, match_datasheet_heading,
)


def resolve(rule_names, measured_names) -> dict[str, str]:
    """{measured parameter: the rule name that answers for it}.

    Exact names map to themselves. Everything else is matched structurally —
    family, magnitude, unit, and the polarity taken from the product's own
    tests — which is what bridges a heading to a test name.
    """
    rules = list(rule_names)
    measured = list(measured_names)
    exact = {n for n in rules if n in measured}
    out = {n: n for n in exact}
    if not measured:
        return out

    spare = [n for n in rules if n not in exact]
    if not spare:
        return out

    for pname in measured:
        if pname in out:
            continue
        hits = [n for n in spare
                if match_datasheet_heading(n, [pname])
                or fuzzy_match_param(n, [pname])[1] >= 0.95]
        if len(hits) == 1:
            out[pname] = hits[0]
    return out


def same_measurement(name: str, candidates) -> str | None:
    """The one candidate that names the same test as `name`, or None.

    Two of 徐州's documents name one measurement two ways — the control
    standard writes a test name, `VTH1_250uA&Bin6`, and the handling note
    writes a datasheet heading, `VTH  @250uA`. Importing the second after the
    first matched on the stored name, found nothing, and filed a second rule:
    seven products ended up holding both, the test-named one answering because
    the CP files report that name, and the heading-named one — carrying the
    newer limits — inert. The later document had, in effect, no effect.

    Family and bias are what identify a test across the two spellings. They
    also keep apart the ones that only look alike: RDSON @2.5V and RDSON @4.5V
    are different tests at different gate voltages and must not be merged.

    One candidate or none, the same rule the rest of this module follows: two
    that could both be it is a question only the person who wrote the sheet can
    answer, and guessing would silently move a limit.
    """
    names = [c for c in candidates if c]
    if name in names:
        return name
    mine = family_and_bias(name)
    if mine is None:
        return None
    # Family and bias bridge a datasheet heading and a test name — two
    # spellings of one measurement. Between two test names they prove nothing:
    # the match ignores the test number and the sign, so VTH1_250UA and
    # VTH2_250UA, or IGS1_12V&Bin3 and IGS2_-12V&Bin3, read as one test when
    # they are two. Treated as one, the import kept one rule and deleted the
    # other. Two test names are the same test only when they are the same name.
    heading = is_heading(name)
    hits = [c for c in names
            if family_and_bias(c) == mine and (heading or is_heading(c))]
    return hits[0] if len(hits) == 1 else None


def is_heading(name: str | None) -> bool:
    """A datasheet heading ("VTH  @250uA") rather than a CP test name
    ("VTH1_250uA&Bin6"). Headings name a condition with "@"; test names never do."""
    return "@" in (name or "")


def unresolved_rules(rule_names, measured_names) -> list[str]:
    """Rules that answer for nothing — the ones genuinely not in use.

    Empty when the product has no CP data: there is nothing to be unmatched
    against yet, and saying otherwise asks the customer to fix something that is
    neither their mistake nor yet fixable.
    """
    measured = list(measured_names)
    if not measured:
        return []
    used = set(resolve(rule_names, measured).values())
    return [n for n in rule_names if n not in used]


# The measurement a name is about, ignoring how it is spelled. "RDSON  @10V",
# "RDS1_10V&Bin7" and "RDS_-10V&Bin7" are all the 10V on-resistance.
def family_and_bias(name: str):
    """(family, bias) or None — enough to tell "not tested" from "misnamed"."""
    m = re.match(r"^\s*(VTH|BVDSS|BVDS|RDSON|RDS|IDSS|IDS|IGSS|IGS)\s*[0-9]*\s*[@_]\s*"
                 r"-?([\d.]+)\s*(uA|mA|A|V|nA)", name or "", re.I)
    if not m:
        return None
    fam = m.group(1).upper().rstrip("0123456789")
    fam = {"RDSON": "RDS", "BVDSS": "BVDS", "IDSS": "IDS", "IGSS": "IGS"}.get(fam, fam)
    return fam, (m.group(2) + m.group(3)).lower()


def was_tested(rule_name: str, measured_names) -> bool:
    """Whether this CP program ran the measurement at all.

    A limit on a test the program does not run is not a mistake and not
    something anyone can fix by renaming: JA30070B carries eight limits and its
    file reports two tests. Telling the customer those six need correcting
    sends them looking for an error that is not there.
    """
    want = family_and_bias(rule_name)
    if want is None:
        return True
    return any(family_and_bias(n) == want for n in measured_names)
