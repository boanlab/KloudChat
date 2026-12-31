"""Chat-turn egress rules for document edits."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from patching import patch_package

from app.models.chat import ChatSession, SessionKind
from app.models.governance import Governance
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind
from app.routers import sessions, workspace

EXTERNAL = {"id": "vendor/big", "kinds": ["chat", "report"], "dataBoundary": "external",
            "creditCost": 5}
CHEAP = {"id": "vendor/cheap", "kinds": ["chat", "report"], "dataBoundary": "external",
         "creditCost": 1}
#: a local model with an OpenRouter twin: it may leave when saturated, unless the turn is strict
LOCAL = {"id": "local/qwen", "kinds": ["chat", "report"], "dataBoundary": "hybrid",
         "strictLocal": False, "openrouterTwin": "qwen/qwen", "creditCost": 0}
#: local models without a twin: strict everywhere
STRICT = {"id": "local/qwen-27b", "kinds": ["chat", "report"],
          "dataBoundary": "self_hosted", "strictLocal": True, "creditCost": 0}
OTHER_STRICT = {"id": "local/aaa", "kinds": ["chat", "report"],
                "dataBoundary": "self_hosted", "strictLocal": True, "creditCost": 0}
EVERYTHING = [EXTERNAL, CHEAP, LOCAL, STRICT, OTHER_STRICT]
OUTSIDE_ONLY = [EXTERNAL, CHEAP]


class _Db:
    def __init__(self, session: ChatSession | None):
        self.session = session

    async def get(self, _model, _key):
        return self.session


def _user(allowed: list[str] | None = None) -> User:
    return User(id="u-edit", email="person@example.test", password_hash="hash",
                name="Person", allowed_models=allowed or [])


def _artifact() -> Artifact:
    return Artifact(id="a-edit", user_id="u-edit", session_id="s-edit",
                    kind=ArtifactKind.report, title="보고서", data={})


def _session(model: str = EXTERNAL["id"], project: str | None = None) -> ChatSession:
    return ChatSession(id="s-edit", user_id="u-edit", kind=SessionKind.report, model=model,
                       project_id=project)


@pytest.fixture
def boundary(monkeypatch):
    holder = {"policy": Governance(internal_data_strict_local=True, external_data_guard=True)}
    audits: list[str] = []

    async def policy():
        return holder["policy"]

    async def no_history(db, session_id):
        return []

    async def audit(user, request, action, detail, *, metadata=None):
        audits.append(action)

    patch_package(monkeypatch, sessions, "_require_egress_policy", policy)
    patch_package(monkeypatch, sessions, "_history", no_history)
    patch_package(monkeypatch, sessions, "_opened_files", no_history)
    patch_package(monkeypatch, sessions, "_audit_policy", audit)
    holder["audits"] = audits
    return holder


async def _pick(db, catalogue, *, user=None, text="본문", **kwargs):
    return await workspace._edit_model(
        db, user or _user(), None, _artifact(), catalogue, kind="report", text=text, **kwargs
    )


@pytest.mark.asyncio
async def test_internal_material_is_edited_on_strict_local_only(boundary) -> None:
    db = _Db(_session(LOCAL["id"], project="p1"))
    # the conversation's local/ model, used strictly (never moved to its twin)
    picked = await _pick(db, EVERYTHING)
    assert picked["id"] == LOCAL["id"] and picked["strictLocal"] is True
    assert picked["dataBoundary"] == "self_hosted"
    assert boundary["audits"][-1] == "privacy.internal_strict_local"
    with pytest.raises(HTTPException) as refused:
        await _pick(db, OUTSIDE_ONLY)
    assert refused.value.status_code == 409
    assert refused.value.detail == "internal_data_requires_strict_local"
    assert boundary["audits"][-1] == "privacy.internal_data_requires_strict_local"


@pytest.mark.asyncio
async def test_a_strict_local_conversation_keeps_its_edits_inside(boundary) -> None:
    db = _Db(_session(STRICT["id"]))
    assert await _pick(db, EVERYTHING) is STRICT


@pytest.mark.asyncio
async def test_personal_data_goes_to_strict_local_not_masked(boundary) -> None:
    db = _Db(_session())
    said = "담당 홍길동 010-1234-5678"
    picked = await _pick(db, EVERYTHING, text=said)
    assert picked.get("strictLocal") is True
    assert boundary["audits"][-1] == "privacy.strict_local"
    with pytest.raises(HTTPException) as refused:
        await _pick(db, OUTSIDE_ONLY, text=said)
    assert refused.value.detail == "internal_data_requires_strict_local"
    # protection off: the conversation's model
    boundary["policy"] = Governance(internal_data_strict_local=True,
                                    external_data_guard=False, pii_masking=False)
    assert await _pick(db, EVERYTHING, text=said) is EXTERNAL


@pytest.mark.asyncio
async def test_a_plain_edit_keeps_the_conversations_model_within_the_allowlist(
    boundary,
) -> None:
    db = _Db(_session())
    assert await _pick(db, EVERYTHING) is EXTERNAL
    # conversation model not allowed: the first allowed one
    narrow = _user([CHEAP["id"]])
    assert await _pick(db, EVERYTHING, user=narrow) is CHEAP
    assert await _pick(_Db(None), EVERYTHING, user=narrow) is CHEAP
