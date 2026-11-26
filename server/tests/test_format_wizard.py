"""End-to-end tests for the template wizard endpoints.

Auth is stubbed; no database is touched. The point is the wizard contract:
a sample file in, a usable template out, and a dry-run that reports a bad
template as data rather than as an exception.
"""
import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import settings  # noqa: E402
from app.dependencies import get_current_user, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User  # noqa: E402

from tests.test_real_formats import _find, JJW_FILE  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    # The wizard only reads user.id, so a detached instance is enough.
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, employee_id="t", name="Tester", password_hash="x", role="admin")
    # Constructed without a `with` block on purpose: entering the context would
    # run the app lifespan, which connects to MySQL and seeds it. These tests
    # touch no database.
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def dongbu_file():
    path = _find("东部高科")
    if not path:
        pytest.skip("东部高科 sample not available")
    return path


def _upload(client, path, **form):
    with open(path, "rb") as fh:
        return client.post("/api/format-wizard/detect",
                           files={"file": (os.path.basename(path), fh.read())},
                           data={"use_ai": "false", **form})


class TestDetect:
    def test_returns_a_usable_template(self, client, dongbu_file):
        r = _upload(client, dongbu_file)
        assert r.status_code == 200, r.text
        body = r.json()
        t = body["template"]
        assert t["data_start_row"] == 15
        assert t["header_row"] == 10
        assert t["lower_limit_row"] == 11
        assert t["upper_limit_row"] == 12
        assert t["electrical_start_col"] == 7
        assert t["wafer_id_source"] == "column"

    def test_every_field_carries_evidence(self, client, dongbu_file):
        fields = _upload(client, dongbu_file).json()["fields"]
        populated = [f for f in fields.values() if f]
        assert populated
        for f in populated:
            assert f["evidence"]
            assert 0.0 <= f["confidence"] <= 1.0
            assert f["source"] in ("rule", "ai", "user")

    def test_preview_grid_is_returned(self, client, dongbu_file):
        preview = _upload(client, dongbu_file).json()["preview"]
        assert preview["nRows"] > 100
        assert preview["rows"][13][0] == "WAFER ID"   # r14, the id header row

    def test_missing_wafer_id_is_read_from_the_name_not_guessed(self, client):
        """世界先进 ships no wafer id column; nothing in the sheet is guessed at.
        Its name says 「号01」, so the source is the file name, and the wizard
        says so. (A name with no wafer number still leaves the choice to the
        user — tests/test_wafer_from_filename.py.)"""
        path = _find("世界先进")
        if not path:
            pytest.skip("世界先进 sample not available")
        body = _upload(client, path).json()
        tpl = body["template"]
        assert tpl["wafer_id_source"] == "filename"
        assert "wafer_id_col" not in tpl
        stem = os.path.splitext(os.path.basename(path))[0]
        assert re.search(tpl["wafer_id_pattern"], stem).group(1) == "01"
        assert "wafer_id_source" not in body["missing"]
        assert any("片號" in w and "01" in w for w in body["warnings"])

    def test_rejects_unsupported_extension(self, client, tmp_path):
        p = tmp_path / "notes.pdf"
        p.write_bytes(b"%PDF-1.4")
        with open(p, "rb") as fh:
            r = client.post("/api/format-wizard/detect",
                            files={"file": ("notes.pdf", fh.read())},
                            data={"use_ai": "false"})
        assert r.status_code == 400
        assert "不支援" in r.json()["detail"]


class TestDryRun:
    def _detect_then_dry_run(self, client, path, **overrides):
        body = _upload(client, path).json()
        template = dict(body["template"], **overrides)
        return client.post("/api/format-wizard/dry-run", json={
            "file_token": body["fileToken"], "template": template}).json()

    def test_detected_template_actually_parses(self, client, dongbu_file):
        out = self._detect_then_dry_run(client, dongbu_file)
        assert out["ok"], out
        assert out["waferCount"] >= 1
        assert out["dataRows"] > 100
        assert out["productId"] == "PJ0120N600G1"
        assert out["lotId"] == "1ACX01"
        assert out["paramNames"][0] == "OS"
        assert out["sampleRows"]

    def test_reports_spec_limits(self, client, dongbu_file):
        out = self._detect_then_dry_run(client, dongbu_file)
        assert any(s["lower"] is not None or s["upper"] is not None
                   for s in out["specs"])

    def test_incomplete_template_is_reported_as_data(self, client, dongbu_file):
        """A half-filled form is a normal state in this screen, not a 500."""
        body = _upload(client, dongbu_file).json()
        r = client.post("/api/format-wizard/dry-run", json={
            "file_token": body["fileToken"], "template": {"header_row": 10}})
        assert r.status_code == 200
        assert r.json()["ok"] is False
        assert "尚未設定" in r.json()["error"]

    def test_column_source_requires_a_column(self, client, dongbu_file):
        out = self._detect_then_dry_run(
            client, dongbu_file, wafer_id_source="column", wafer_id_col=None)
        assert out["ok"] is False
        assert "WAFER ID" in out["error"]

    def test_unset_source_asks_for_a_choice(self, client, dongbu_file):
        """世界先进's files resolve to no source at all; the dry-run must name
        the decision rather than complain about a column nobody chose."""
        out = self._detect_then_dry_run(client, dongbu_file, wafer_id_source=None)
        assert out["ok"] is False
        assert "片號來源" in out["error"]

    def test_wrong_wafer_column_surfaces_an_issue(self, client, dongbu_file):
        """Pointing the wafer id at an electrical column is exactly the mistake
        that used to reach production as wafer ids like "1.4728"."""
        out = self._detect_then_dry_run(client, dongbu_file, wafer_id_col=7)
        assert out["ok"]
        assert any("電性資料區" in i for i in out["issues"]), out["issues"]

    def test_bad_limit_rows_surface_an_issue(self, client, dongbu_file):
        out = self._detect_then_dry_run(
            client, dongbu_file, lower_limit_row=1, upper_limit_row=2)
        assert any("規格上下限" in i for i in out["issues"])

    def test_file_token_cannot_escape_the_upload_directory(self, client):
        r = client.post("/api/format-wizard/dry-run", json={
            "file_token": "../../../../etc/passwd",
            "template": {"header_row": 1, "data_start_row": 2,
                         "electrical_start_col": 1, "wafer_id_col": 1}})
        assert r.status_code == 400


class TestJjwRoundTrip:
    @pytest.mark.skipif(not os.path.exists(JJW_FILE), reason="JJW sample missing")
    def test_xuzhou_production_format(self, client):
        body = _upload(client, JJW_FILE).json()
        t = body["template"]
        assert (t["header_row"], t["data_start_row"]) == (8, 9)
        assert (t["lower_limit_row"], t["upper_limit_row"]) == (2, 3)
        assert t["electrical_start_col"] == 15
        out = client.post("/api/format-wizard/dry-run", json={
            "file_token": body["fileToken"], "template": t}).json()
        assert out["ok"]
        assert out["productId"] == "JI30050A"
        assert out["lotId"] == "PD03414"


class TestSaveDoesNotDemandAPassRule:
    """捷苯微 needs a pass rule; nobody else does.

    Listing the three pass fields as required blocked every other vendor from
    saving at all — JSX, whose SOFT_BIN genuinely holds bin 1, came back
    "尚未設定：通過判定方式、通過判定欄、通過判定值" on a template that was
    otherwise complete and parsing correctly.

    The database is replaced with one that refuses to be used: validation runs
    before the endpoint touches it, so a draft that gets as far as a query is a
    draft that passed. Running these against the real session wrote six junk
    templates under 捷苯微 before this was noticed.
    """

    BASE = {"header_row": 1, "data_start_row": 6,
            "electrical_start_col": 8, "bin_col": 5,
            "wafer_id_source": "single"}

    class _Refused(Exception):
        pass

    @pytest.fixture
    def nodb(self, client):
        def _db():
            class Sealed:
                def __getattr__(self, name):
                    raise TestSaveDoesNotDemandAPassRule._Refused(name)
            yield Sealed()
        app.dependency_overrides[get_db] = _db
        yield client
        app.dependency_overrides.pop(get_db, None)

    def _blocked_on(self, nodb, **extra):
        """The validation message, or None when the draft got past validation."""
        try:
            r = nodb.post("/api/format-wizard/save", json={
                "vendor_id": 1, "template": {**self.BASE, **extra}})
        except self._Refused:
            return None          # reached the database, so nothing was missing
        if r.status_code != 400:
            return None
        detail = r.json().get("detail", "")
        return detail if "判定" in detail else None

    def test_bin_1_template_is_not_blocked(self, nodb):
        assert self._blocked_on(nodb) is None

    def test_a_rule_without_its_column_is_refused(self, nodb):
        msg = self._blocked_on(nodb, pass_rule="prefix", pass_value="P")
        assert msg and "通過判定欄" in msg

    def test_a_rule_without_its_value_is_refused(self, nodb):
        msg = self._blocked_on(nodb, pass_rule="prefix", pass_col=1)
        assert msg and "通過判定值" in msg

    def test_a_complete_rule_is_accepted(self, nodb):
        assert self._blocked_on(
            nodb, pass_rule="prefix", pass_col=1, pass_value="P") is None


class TestThePassRuleSurvivesTheRoundTrip:
    """A setting the wizard shows but the schema drops is worse than no setting.

    pass_rule / pass_col / pass_value existed on the model, the detector and the
    parser, but not on TemplateDraft — so the dry run and the save both read
    them as None, and 捷苯微's template reported a yield of 0% however it was
    filled in.
    """

    def test_the_draft_schema_carries_them(self):
        from app.schemas.format_wizard import TemplateDraft
        d = TemplateDraft(pass_rule="prefix", pass_col=1, pass_value="P")
        assert (d.pass_rule, d.pass_col, d.pass_value) == ("prefix", 1, "P")

    def test_the_dry_run_applies_them(self, client):
        path = _find("捷苯微") or JJW_FILE
        if not path or not os.path.exists(path):
            pytest.skip("捷苯微 sample not available")
        body = _upload(client, path).json()
        tpl = {**body["template"], "pass_rule": "prefix",
               "pass_col": 1, "pass_value": "P"}
        out = client.post("/api/format-wizard/dry-run", json={
            "file_token": body["fileToken"], "template": tpl}).json()
        assert out["ok"], out.get("error")


class TestASheetQualifiedCellFits:
    """"Summary information!A5" is 22 characters; the column held 20.

    The wizard showed the value read correctly, the dry run parsed it, and then
    the save came back 500 — so every sign said the setting was right and the
    system was broken. Checked here because the ceiling is invisible until a
    sheet name pushes past it.
    """

    CELLS = ("product_id_cell", "lot_id_cell", "wafer_id_cell", "test_date_cell")

    def test_every_cell_column_holds_a_sheet_name(self):
        from app.models.vendor import VendorFormat
        # 31 is Excel's limit on a sheet name, plus "!" and a generous ref.
        for name in self.CELLS:
            length = getattr(VendorFormat, name).type.length
            assert length >= 31 + 1 + 20, f"{name} is only {length}"
