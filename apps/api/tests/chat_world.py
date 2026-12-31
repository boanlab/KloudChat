"""A small signed-in instance over real HTTP and SQLite, for tests that need whole turns."""


from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from patching import patch_package
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import db as core_db
from app.core.db import get_session
from app.core.deps import current_user, require_admin
from app.models.governance import Governance
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import Agent, Memory, StoredFile
from app.routers import search, sessions
from app.routers import workspace as ws
from app.services import agent as agent_service
from app.services import settings_store

_LOCAL = {"id": "local/m", "label": "로컬 모델", "dataBoundary": "hybrid",
          "strictLocal": False, "openrouterTwin": "openrouter/m", "kinds": ["chat"],
          "creditCost": 0, "inputCreditCost": 0, "supportsTools": True, "contextWindow": 64000}
_CLOUD = {"id": "cloud/big", "label": "외부 모델", "dataBoundary": "external",
          "strictLocal": False, "kinds": ["chat"], "creditCost": 2, "inputCreditCost": 1,
          "supportsTools": True, "contextWindow": 64000}

_RULES = """학사 운영 규정
[시행 2025. 3. 1.]
제1조(목적) 이 규정은 학사 운영에 필요한 사항을 정한다.
제12조(휴학) ① 휴학은 학기 개시일 전까지 신청한다. ② 질병 휴학은 진단서를 낸다.
제13조(복학) 복학은 휴학 기간이 끝나는 학기 개시 30일 전까지 신청한다.
"""


@pytest.fixture
async def world(monkeypatch, tmp_path):
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copied = table.to_metadata(metadata)
        for column in copied.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    names = ["users", "agents", "sessions", "messages", "files", "artifacts",
             "artifact_versions", "credit_ledger", "audit_events", "skills", "pipeline_runs",
             "memories", "projects", "design_systems", "user_pipelines",
             "user_templates", "connectors", "connector_tools"]
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=[metadata.tables[n] for n in names])

    def local():
        return AsyncSession(engine, expire_on_commit=False)

    patch_package(monkeypatch, sessions, "SessionLocal", local)
    monkeypatch.setattr(core_db, "SessionLocal", local)
    patch_package(monkeypatch, sessions, "_STOPPING", {})

    state = SimpleNamespace(
        catalogue=[_LOCAL, _CLOUD],
        policy=Governance(internal_data_strict_local=False, external_data_guard=False,
                          privacy_safe_model_ids=[]),
        calls=[], memory_calls=[], answer="휴학은 학기 개시일 전까지 신청합니다 [1].",
        search=True, user=None, side_models=[], gateway=True,
    )

    async def catalogue(*_args, **_kwargs):
        return {"models": list(state.catalogue) if state.gateway else [],
                "litellmAvailable": state.gateway}

    async def policy(*_args, **_kwargs):
        return state.policy

    async def no_backends():
        return settings_store.ToolBackends()

    async def key(*_args, **_kwargs):
        return "fixture"

    async def credentials(*_args, **_kwargs):
        return "http://litellm.invalid", "sk-fixture"

    async def title(model, *_args, **kwargs):
        state.side_models.append(("title", model, kwargs.get("strict_local")))
        return "휴학 문의", {"inputTokens": 5, "outputTokens": 2}

    async def memory(**kwargs):
        state.memory_calls.append(kwargs)
        return None

    async def run_turn(model, messages, tools, ctx, **kwargs):
        state.calls.append({"model": model, "messages": messages,
                            "tools": sorted(t.name for t in tools), "ctx": ctx,
                            "strict": kwargs.get("strict_local"),
                            "preset": kwargs.get("preset_call")})
        knowledge = next((t for t in tools if t.name == "search_knowledge"), None)
        if knowledge is not None and state.search:
            found = await knowledge.run({"query": "휴학 신청"})
            ctx.outputs.append(found.content)
        yield {"type": "delta", "text": state.answer}
        yield {"type": "usage", "inputTokens": 120, "outputTokens": 30}

    monkeypatch.setattr(sessions.answer.model_service, "list_models_for_egress", catalogue)
    monkeypatch.setattr(sessions.answer.model_service, "list_models", catalogue)
    monkeypatch.setattr(sessions.answer.governance, "current_for_egress", policy)
    monkeypatch.setattr(settings_store, "tools_config", no_backends)
    monkeypatch.setattr(sessions.send.litellm_service, "ensure_key", key)
    monkeypatch.setattr(sessions.send.litellm_service, "credentials_for", credentials)
    monkeypatch.setattr(sessions.answer.chat_service, "generate_title", title)
    patch_package(monkeypatch, sessions, "_enrich_memory", memory)
    monkeypatch.setattr(sessions.send.answer_plan, "wanted", lambda *_a, **_k: False)
    monkeypatch.setattr(agent_service, "run_turn", run_turn)
    owner = User(id="owner", email="owner@example.test", name="만든 사람", password_hash="x",
                 monthly_credits=1000, preferences={"aboutMe": "나는 회계팀 김철수다",
                                                    "autoMemory": True})
    member = User(id="member", email="member@example.test", name="구성원", password_hash="x",
                  monthly_credits=1000)
    other = User(id="other", email="other@example.test", name="다른 사람", password_hash="x",
                 monthly_credits=1000)
    admin = User(id="admin", email="admin@example.test", name="관리자", password_hash="x",
                 role=UserRole.admin, monthly_credits=1000)
    for user in (owner, member, other, admin):
        user.status = UserStatus.active
    agent = Agent(id="agent-1", owner_id=owner.id, name="학사 안내", slug="haksa",
                  model="local/m", kinds=["chat"], surface="chat",
                  system_prompt="규정에서 찾아 답한다.", tools=["search_knowledge", "calculate",
                                                              "web_search"],
                  contact="학사지원팀 02-760-1234, haksa-desk@example.ac.kr",
                  check_skills=["answer-hold", "pii-mask"],
                  starters=["휴학은 언제까지 하나요?"])
    rules = StoredFile(id="rules", user_id=owner.id, agent_id=agent.id, name="학사규정.pdf",
                       text=_RULES, size=len(_RULES), mime="application/pdf")
    secret = StoredFile(id="secret", user_id=owner.id, name="급여대장.xlsx",
                        text="김철수 급여 9,000,000원", size=10)
    remembered = Memory(user_id=owner.id, name="급여 비밀", body="대표 급여는 1억이다")
    async with local() as db:
        db.add_all([owner, member, other, admin, agent, rules, secret, remembered])
        await db.commit()

    app = FastAPI()
    for router in (sessions.router, ws.router, search.router):
        app.include_router(router)

    async def db_session():
        async with local() as db:
            yield db

    app.dependency_overrides[get_session] = db_session
    app.dependency_overrides[current_user] = lambda: state.user
    app.dependency_overrides[require_admin] = lambda: state.user
    state.app = app
    state.users = {"owner": owner, "member": member, "other": other, "admin": admin}
    state.local = local

    def as_(name: str):
        state.user = state.users[name]

    state.as_ = as_
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        state.client = client
        try:
            yield state
        finally:
            await engine.dispose()


async def ask(w, text: str, who: str = "owner") -> tuple[str, str]:
    """One question to 학사 안내 in a new conversation; its id and the stream."""
    w.as_(who)
    made = await w.client.post("/sessions", json={"kind": "chat", "agentId": "agent-1"})
    assert made.status_code in (200, 201), made.text
    sid = made.json()["id"]
    reply = await w.client.post(f"/sessions/{sid}/messages", json={"content": text})
    assert reply.status_code == 200, reply.text
    return sid, reply.text
