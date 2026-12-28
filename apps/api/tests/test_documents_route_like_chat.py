"""Report and deck turns routed like chat: strict-local internal material, the Auto lane."""

import pytest

from app.models.chat import ChatSession, RoutingMode, SessionKind
from app.models.governance import Governance
from app.models.user import User
from app.routers import sessions
from app.services.workspace_context import ContextBlock


def _model(model_id: str, **extra) -> dict:
    return {"id": model_id, "label": model_id, "kinds": ["chat", "report", "slides"],
            "dataBoundary": "hybrid", "strictLocal": False, **extra}


#: a local model with an OpenRouter twin
HYBRID = _model("local/qwen", openrouterTwin="qwen/qwen")
#: a local model without a twin
STRICT = _model("local/qwen-27b", dataBoundary="self_hosted", strictLocal=True)
EXTERNAL = _model("vendor/big", dataBoundary="external")
USER = User(id="u-doc", email="person@example.test", password_hash="hash", name="Person")


def _session(kind=SessionKind.report, mode=RoutingMode.manual) -> ChatSession:
    return ChatSession(
        id="s-doc", user_id=USER.id, kind=kind, model=HYBRID["id"], routing_mode=mode
    )


@pytest.mark.asyncio
async def test_a_document_with_an_attachment_is_written_strict_local():
    blocks = [ContextBlock(source="attachment", text="사내 매출표", trusted=False)]
    for kind in (SessionKind.report, SessionKind.slides):
        model, strict, note = await sessions._document_route(
            db=None, user=USER, session=_session(kind),
            policy=Governance(internal_data_strict_local=True),
            catalogue=[HYBRID, STRICT, EXTERNAL], model=HYBRID, blocks=blocks,
            attachments=["f1"], history=[], request="첨부 자료로 보고서를 써 줘",
        )
        # the conversation's own local model, used strictly (never moved to its twin)
        assert model["id"] == HYBRID["id"] and model["strictLocal"] and strict
        assert note["action"] == "internal_strict_local"


@pytest.mark.asyncio
async def test_internal_material_with_no_strict_model_is_refused():
    out = await sessions._document_route(
        db=None, user=USER, session=_session(), policy=Governance(internal_data_strict_local=True),
        catalogue=[EXTERNAL], model=EXTERNAL, blocks=[], attachments=["f1"], history=[],
        request="첨부로 써 줘",
    )
    assert out.status_code == 409


@pytest.mark.asyncio
async def test_an_auto_document_without_internal_material_goes_through_the_lane(monkeypatch):
    calls = {}

    async def lane(**kwargs):
        calls.update(kwargs)
        return EXTERNAL, {"mode": "auto_quality", "decision": "routed"}

    monkeypatch.setattr(sessions, "_resolve_cost_routing", lane)
    model, strict, note = await sessions._document_route(
        db=None, user=USER, session=_session(SessionKind.slides, RoutingMode.auto_quality),
        policy=Governance(internal_data_strict_local=True), catalogue=[HYBRID, STRICT, EXTERNAL],
        model=HYBRID, blocks=[], attachments=None, history=[], request="양자 컴퓨팅 동향 발표",
    )
    assert model["id"] == "vendor/big" and not strict
    assert note == {"costRouting": {"mode": "auto_quality", "decision": "routed"}}
    assert calls["quality_model"]["id"] == "local/qwen"
    # A manual session is left on the model it chose.
    model, _, note = await sessions._document_route(
        db=None, user=USER, session=_session(), policy=Governance(internal_data_strict_local=True),
        catalogue=[HYBRID, STRICT, EXTERNAL], model=HYBRID, blocks=[], attachments=None,
        history=[], request="보고서",
    )
    assert model["id"] == "local/qwen" and note is None


def test_auto_is_accepted_for_reports_and_decks():
    assert {SessionKind.report, SessionKind.slides} <= sessions._AUTO_KINDS


@pytest.mark.asyncio
async def test_a_document_over_personal_data_stays_on_its_writers_strict_view():
    """Guard on, personal data found: never the twin; the same local model, used strictly."""
    for kind in (SessionKind.report, SessionKind.slides):
        model, strict, note = await sessions._document_route(
            db=None, user=USER, session=_session(kind),
            policy=Governance(external_data_guard=True, internal_data_strict_local=False),
            catalogue=[HYBRID, STRICT, EXTERNAL], model=HYBRID, blocks=[], attachments=None,
            history=[], request="보고서", personal_data=True,
        )
        assert model["id"] == HYBRID["id"] and model["strictLocal"] and strict
        assert note["action"] == "route_strict_local"
    # an outside writer has no strict view: left as picked, for the caller to mask
    model, strict, note = await sessions._document_route(
        db=None, user=USER, session=_session(), policy=Governance(external_data_guard=True),
        catalogue=[HYBRID, STRICT, EXTERNAL], model=EXTERNAL, blocks=[], attachments=None,
        history=[], request="보고서", personal_data=True,
    )
    assert model["id"] == EXTERNAL["id"] and not strict and note is None


@pytest.mark.asyncio
async def test_a_super_agent_document_over_personal_data_moves_a_hybrid_pick_inside(monkeypatch):
    async def route(**_kwargs):
        return HYBRID, {"mode": "super"}, "low"

    monkeypatch.setattr(sessions, "_super_route", route)
    monkeypatch.setattr(sessions, "_document_stage_ids", lambda **_kwargs: [])
    session = _session(mode=next(iter(sessions._SUPER_MODES)))
    model, strict, note = await sessions._document_route(
        db=None, user=USER, session=session,
        policy=Governance(external_data_guard=True, internal_data_strict_local=False),
        catalogue=[HYBRID, STRICT, EXTERNAL], model=HYBRID, blocks=[], attachments=None,
        history=[], request="보고서", personal_data=True,
    )
    assert model["id"] == HYBRID["id"] and model["strictLocal"] and strict
    assert note["superAgent"]["strictReason"] == "personal_data"
