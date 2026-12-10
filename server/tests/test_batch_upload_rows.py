# -*- coding: utf-8 -*-
"""/upload/batch returns one row per file.

The parsed lots once went into the same variable as the rows to return, so
each file's row was appended to its own lot list and the response was the
last file's lots plus a row - or a 500 when FastAPI could not encode them.
The data was still written, so only the answer was wrong.
"""
import asyncio
from types import SimpleNamespace

import app.routers.upload as up


def test_one_row_per_file(monkeypatch):
    monkeypatch.setattr(up, "_upload_domain", lambda user, site, err: "PJTW")
    monkeypatch.setattr(up, "_save_upload", lambda f: "/tmp/" + f.filename)
    monkeypatch.setattr(up, "_resolve_parser",
                        lambda path, name, vendor, err, db, user, site=None: (SimpleNamespace(vendor_code="JM"), path))
    monkeypatch.setattr(up, "_parse_lots", lambda parser, path: [object(), object()])
    monkeypatch.setattr(up, "_require_product", lambda *a, **k: None)
    monkeypatch.setattr(up, "_persist_result",
                        lambda r, db, err, **k: {"success": True, "lotId": k["file_name"]})
    files = [SimpleNamespace(filename="a.xls"), SimpleNamespace(filename="b.xls")]
    rows = asyncio.run(up.batch_upload(files=files, vendor="", lang="zh-TW", site="", product="",
                                       on_duplicate="overwrite", db=None, user=None))
    assert [r["fileName"] for r in rows] == ["a.xls", "b.xls"]
    assert all(isinstance(r, dict) and r["success"] and len(r["lots"]) == 2 for r in rows)
