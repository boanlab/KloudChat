"""Document action acknowledgements without a model-accuracy disclaimer (route contract)."""

from __future__ import annotations

import copy
import json

import pytest
from patching import patch_package

from app.models.chat import ChatSession, Message, Role, SessionKind
from app.models.user import User
from app.routers import sessions

MODEL = {
    "id": "synthetic/document-model",
    "creditCost": 0,
    "inputCreditCost": 0,
    "knowledgeCutoff": "2024-06",
}
SOURCES = [{"title": "Synthetic reference", "url": "https://example.test/source"}]
SECTIONS = [{"id": "s1", "heading": "Synthetic section", "content": "Source-based body [1]."}]
SLIDES = [{"id": "p1", "layout": "bullets", "title": "Synthetic slide", "bullets": ["Fact [1]"]}]
SURFACES = ["report", "slides"]


class _Store:
    def __init__(self, surface, *, session_exists=True):
        kind = SessionKind.report if surface == "report" else SessionKind.slides
        self.session = ChatSession(id="synthetic-session", user_id="synthetic-user", kind=kind)
        self.user = User(id="synthetic-user", email="synthetic@example.test", password_hash="hash")
        self.session_exists = session_exists
        self.rows = []
        self.artifacts = []
        self.plans = []
        self.settlements = []
        self.commits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, model, _key):
        if model is ChatSession:
            return self.session if self.session_exists else None
        return self.user if model is User else None

    def add(self, row):
        self.rows.append(row)

    async def commit(self):
        self.commits += 1


async def _run(monkeypatch, surface, *, outcome="complete", question="근거에 따라 문서를 작성해줘"):
    store = _Store(surface, session_exists=outcome != "missing_session")
    service, driver = {
        "report": (sessions.send.report_service, sessions.reports._run_report),
        "slides": (sessions.common.deck_service, sessions.decks._run_deck),
    }[surface]
    payload = {
        "report": {"type": "report", "sections": copy.deepcopy(SECTIONS)},
        "slides": {"type": "deck", "slides": copy.deepcopy(SLIDES)},
    }[surface]
    original_payload = copy.deepcopy(payload)

    async def writer(**_kwargs):
        if outcome == "failure":
            raise RuntimeError("synthetic empty writer failure")
        if outcome == "proposal":
            yield {"type": "proposal", "plan": {"title": "Synthetic plan", "sections": []}}
            return
        if outcome == "needs":
            yield {"type": "needs", "questions": [{"id": "q1", "text": "Which scope?"}]}
            return
        if outcome == "empty":
            return
        yield {"type": "sources", "sources": copy.deepcopy(SOURCES)}
        yield payload
        yield {"type": "usage", "inputTokens": 2, "outputTokens": 3}

    async def artifact(_db, _session, **kwargs):
        store.artifacts.append(copy.deepcopy(kwargs))
        return "synthetic-artifact"

    async def plan(**kwargs):
        store.plans.append(copy.deepcopy(kwargs))

    monkeypatch.setattr(service.writing, "write", writer)
    patch_package(monkeypatch, sessions, "SessionLocal", lambda: store)
    patch_package(monkeypatch, sessions, "_store_document", artifact)

    async def kept_web(*_args):
        # the conversation's existing web document: edited as one, not made a file
        return None

    monkeypatch.setattr(sessions.documents, "_office_target", kept_web)
    patch_package(monkeypatch, sessions, "_deck_office_target", kept_web)
    patch_package(monkeypatch, sessions, "_settle_plan_turn", plan)
    patch_package(
        monkeypatch, sessions, "settle", lambda *_args, **kwargs: store.settlements.append(kwargs)
    )
    patch_package(monkeypatch, sessions, "record_searches", lambda *_args, **_kwargs: None)
    kwargs = {
        "user_id": store.user.id,
        "api_key": "synthetic-not-a-credential",
        "session_id": store.session.id,
        "model": MODEL,
        "request": question,
        "project_id": None,
        "web_search": False,
    }
    events = [
        json.loads(chunk.removeprefix("data: ").strip())
        async for chunk in driver(**kwargs)
    ]
    assert payload == original_payload
    return store, events


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize(
    "question",
    [
        "근거에 따라 문서를 작성해줘",
        "Write a source-based document.",
        'Translate "안녕하세요" into English and create a document.',
    ],
)
async def test_completed_document_action_acknowledgement_has_no_accuracy_notice(
    monkeypatch, surface, question
):
    store, events = await _run(monkeypatch, surface, question=question)
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == []
    assert [event["type"] for event in events][-3:] == ["artifact", "usage", "done"]
    completions = [
        row for row in store.rows if isinstance(row, Message) and row.role is Role.assistant
    ]
    assert len(completions) == 1
    assert completions[0].content.strip()
    assert "학습 기준" not in completions[0].content
    assert "training cutoff" not in completions[0].content
    assert completions[0].model == MODEL["id"]
    assert completions[0].usage == {"inputTokens": 2, "outputTokens": 3, "credits": 0}
    assert len(store.artifacts) == store.commits == 1

    artifact = store.artifacts[0]["data"]
    assert "학습 기준" not in json.dumps(artifact, ensure_ascii=False)
    if surface == "report":
        assert artifact["sources"] == SOURCES
        assert artifact["sections"] == [{**SECTIONS[0], "level": 1, "status": "done"}]
    else:
        assert artifact["slides"] == SLIDES
    assert len(store.settlements) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("outcome", ["proposal", "needs", "empty", "failure", "missing_session"])
async def test_uncompleted_document_does_not_emit_or_persist_a_success_notice(
    monkeypatch, surface, outcome
):
    store, events = await _run(monkeypatch, surface, outcome=outcome)
    assert store.artifacts == []
    assert not any(event["type"] in ("artifact", "delta") for event in events)
    assert all(
        not isinstance(row, Message) or (not row.content and row.failure is not None)
        for row in store.rows
    )
    assert len(store.plans) == int(outcome in ("proposal", "needs"))
    assert store.settlements == []
    assert events[-1]["type"] == "done"
