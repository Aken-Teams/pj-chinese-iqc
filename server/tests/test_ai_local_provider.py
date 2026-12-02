# -*- coding: utf-8 -*-
"""AI summary and anomaly detection on the on-premise model, and honest failure.

DeepSeek's key lapsed (2026-12). The summary then stored "AI summary generation
failed: …401…" as the wafer's summary — served from the database ever after —
and anomaly detection reported 「未檢測到異常」 for lots it never looked at.
Both features now default to the local gateway, and a failure is a 503 that
leaves nothing behind.
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
import app.services.ai_service as ai_mod
from app.database import Base
from app.models.ai import AiAnomaly, AiReviewSummary, AiTokenUsage
from app.models.lot import Lot
from app.models.review import ReviewResult
from app.models.user import User
from app.models.wafer import Wafer
from app.routers import ai as ai_router
from app.schemas.ai import AnomalyDetectRequest, ReviewSummaryRequest
from app.services.ai_service import AIService, AIUnavailable, parse_json_list

SITE = "PJXZ"


# ---------------------------------------------------------------------------
# Which model
# ---------------------------------------------------------------------------

def _service(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setattr(ai_mod.settings, k, v)
    return AIService()


def test_local_gateway_is_the_default(monkeypatch):
    svc = _service(monkeypatch, AI_PROVIDER="local", LLM_BASE_URL="http://llm.local/v1",
                   LLM_CHAT_MODEL="", LLM_DETECT_MODEL="org/Qwen3-Coder")
    assert svc.local is True
    assert svc.model == "org/Qwen3-Coder"


def test_a_chat_model_can_be_chosen(monkeypatch):
    svc = _service(monkeypatch, AI_PROVIDER="local", LLM_BASE_URL="http://llm.local/v1",
                   LLM_CHAT_MODEL="org/other", LLM_DETECT_MODEL="org/Qwen3-Coder")
    assert svc.model == "org/other"


def test_deepseek_only_when_asked_or_no_gateway(monkeypatch):
    assert _service(monkeypatch, AI_PROVIDER="deepseek", LLM_BASE_URL="http://llm.local/v1").model == "deepseek-chat"
    assert _service(monkeypatch, AI_PROVIDER="local", LLM_BASE_URL="").model == "deepseek-chat"


def test_the_local_call_sends_no_response_format(monkeypatch):
    """An OpenAI-compatible gateway may reject json_object mode."""
    svc = _service(monkeypatch, AI_PROVIDER="local", LLM_BASE_URL="http://llm.local/v1")
    sent = {}

    def create(**kw):
        sent.update(kw)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content="[]"))])
    svc.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert svc.detect_anomalies("L1", {"VTH": {"avg": 1, "stdev": 0.1, "min": 0.8, "max": 1.2}}, 1) == []
    assert "response_format" not in sent


# ---------------------------------------------------------------------------
# Reading the model's JSON
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    '[{"param_name": "VTH"}]',
    '```json\n[{"param_name": "VTH"}]\n```',
    '{"anomalies": [{"param_name": "VTH"}]}',
    '<think>let me see</think>\n[{"param_name": "VTH"}]',
    '以下是結果：\n[{"param_name": "VTH"}]\n以上。',
])
def test_json_is_read_however_it_is_wrapped(text):
    assert parse_json_list(text) == [{"param_name": "VTH"}]


def test_an_empty_array_is_no_anomalies():
    assert parse_json_list("[]") == []


def test_prose_is_not_no_anomalies():
    with pytest.raises(AIUnavailable):
        parse_json_list("抱歉，我無法分析這些數據。")


# ---------------------------------------------------------------------------
# The routes
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


@pytest.fixture
def lot(db):
    lot = Lot(lot_id="APAE37", domain=SITE, status="reviewed")
    db.add(lot)
    db.flush()
    w = Wafer(lot_id=lot.id, wafer_id="01")
    db.add(w)
    db.flush()
    db.add(ReviewResult(wafer_id=w.id, param_name="VTH", average=1.6, stdev=0.03, min_val=1.5, max_val=1.7))
    db.commit()
    return lot


@pytest.fixture
def user(db):
    u = User(employee_id="xz", name="測試員", password_hash="x", role="user", domain=SITE)
    db.add(u)
    db.commit()
    return u


def _fail(*a, **k):
    raise AIUnavailable("Error code: 401")


def test_a_failed_summary_is_a_503_and_stores_nothing(db, lot, user, monkeypatch):
    monkeypatch.setattr(ai_router.ai_service, "generate_review_summary", _fail)
    with pytest.raises(HTTPException) as e:
        ai_router.generate_summary(ReviewSummaryRequest(lot_id=lot.id, lang="zh-CN"), db=db, current=user)
    assert e.value.status_code == 503
    assert db.query(AiReviewSummary).count() == 0


def test_a_good_summary_is_stored(db, lot, user, monkeypatch):
    monkeypatch.setattr(ai_router.ai_service, "generate_review_summary", lambda **k: "**良率正常**")
    out = ai_router.generate_summary(ReviewSummaryRequest(lot_id=lot.id, lang="zh-CN"), db=db, current=user)
    assert out.summary == "**良率正常**"
    assert db.query(AiReviewSummary).one().summary == "**良率正常**"


def test_an_error_stored_before_the_fix_is_not_served(db, lot, user):
    """Rows saved as summaries while the key was failing: regenerate, don't show."""
    w = db.query(Wafer).first()
    db.add(AiReviewSummary(lot_id=lot.id, wafer_id=w.id, lang="zh-CN",
                           summary="AI summary generation failed: Error code: 401 - ..."))
    db.commit()
    with pytest.raises(HTTPException) as e:
        ai_router.get_summary(lot.id, "01", lang="zh-CN", db=db, current=user)
    assert e.value.status_code == 404


def test_a_failed_detection_is_not_no_anomalies(db, lot, user, monkeypatch):
    db.add(AiAnomaly(lot_id=lot.id, anomaly_type="高變異性", severity="warning", lang="zh-CN",
                     is_resolved=False))
    db.commit()
    monkeypatch.setattr(ai_router.ai_service, "detect_anomalies", _fail)
    with pytest.raises(HTTPException) as e:
        ai_router.detect_anomalies(AnomalyDetectRequest(lot_id=lot.id, lang="zh-CN"), db=db, current=user)
    assert e.value.status_code == 503
    # The earlier finding survives a failed re-check.
    assert db.query(AiAnomaly).count() == 1


def test_a_new_detection_replaces_the_old(db, lot, user, monkeypatch):
    db.add(AiAnomaly(lot_id=lot.id, anomaly_type="舊的", severity="warning", lang="zh-CN", is_resolved=False))
    db.commit()
    monkeypatch.setattr(ai_router.ai_service, "detect_anomalies",
                        lambda **k: [{"anomaly_type": "均值偏移", "severity": "warning", "param_name": "VTH"}])
    ai_router.detect_anomalies(AnomalyDetectRequest(lot_id=lot.id, lang="zh-CN"), db=db, current=user)
    assert [a.anomaly_type for a in db.query(AiAnomaly).all()] == ["均值偏移"]


# ---------------------------------------------------------------------------
# What the usage console prices
# ---------------------------------------------------------------------------

def test_only_paid_calls_are_priced(db, monkeypatch):
    from app.routers.admin import usage_summary
    monkeypatch.setattr(ai_mod.settings, "AI_PRICE_INPUT_PER_1M", 1.0)
    monkeypatch.setattr(ai_mod.settings, "AI_PRICE_OUTPUT_PER_1M", 1.0)
    db.add_all([
        AiTokenUsage(feature="review_summary", model="deepseek-chat",
                     prompt_tokens=1_000_000, completion_tokens=0, total_tokens=1_000_000),
        AiTokenUsage(feature="review_summary", model="mlx-community/Qwen3-Coder-30B-A3B-Instruct-4bit",
                     prompt_tokens=5_000_000, completion_tokens=0, total_tokens=5_000_000),
    ])
    db.commit()
    out = usage_summary(days=30, site="", db=db)
    assert out.totals.totalTokens == 6_000_000
    assert out.totals.estCost == 1.0
    by_model = {r.key: r.estCost for r in out.byModel}
    assert by_model["deepseek-chat"] == 1.0
    assert by_model["mlx-community/Qwen3-Coder-30B-A3B-Instruct-4bit"] == 0
