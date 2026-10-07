"""Re-uploading a wafer has to remove everything written about the old one.

捷捷微's JJW.xlsx is 13 wafers and 2,639 dies. Uploading it a second time
replaces each wafer, and that went wrong in two ways at once:

  * db.delete(wafer) let the ORM cascade walk every die and every electrical
    value into the session and delete them one row at a time, so the confirm
    step sat on "處理中…" for minutes;
  * the cascade only knows the two relationships declared on the model, so an
    AI summary written for a wafer held the foreign key and the whole upload
    came back 1451 after that wait.

There is no database in these tests, so what is checked here is the thing that
actually went wrong: a table that points at a wafer and is not in the purge
list. Anyone adding one gets told here rather than in production.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: F401,E402  (registers every table on the metadata)
from app.database import Base  # noqa: E402
from app.routers.upload import _WAFER_CHILDREN  # noqa: E402


def _tables_pointing_at(name: str) -> set:
    out = set()
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            for fk in col.foreign_keys:
                if fk.column.table.name == name:
                    out.add(table.name)
    return out


class TestNothingIsLeftPointingAtAReplacedWafer:

    def test_every_child_table_is_purged(self):
        # die_data is handled first and by name, together with the electrical
        # values hanging off it, so it is not in the list.
        children = _tables_pointing_at("wafers") - {"die_data"}
        missing = children - set(_WAFER_CHILDREN)
        assert not missing, (
            "these point at wafers but are not cleared on replacement, so a "
            "re-upload will fail with a foreign key error: %s" % sorted(missing))

    def test_the_list_names_only_real_tables(self):
        known = {t.name for t in Base.metadata.sorted_tables}
        assert set(_WAFER_CHILDREN) <= known

    def test_electrical_values_hang_off_dies_not_wafers(self):
        """If that ever changes, the join in _purge_wafer stops being right."""
        assert _tables_pointing_at("die_data") == {"electrical_values"}
