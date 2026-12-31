"""Boundaries checked before a deployment: an inactive account's keys, what a gateway request
may hand to a twin, tool results on their way outside, share pages, sign-in limits."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app import main
from app.models.chat import ChatSession, Message, Role
from app.models.governance import Governance
from app.models.user import User, UserStatus, utcnow
from app.models.workspace import Artifact, ArtifactKind
from app.routers import auth, llm, sessions
from app.schemas.chat import MessageOut, SharedMessageOut
from app.services import governance, litellm, llm_caller, mcp, saturation

RRN = "900101-1234568"


def _user(**extra) -> User:
    return User(id="u1", email="u@example.com", name="사람", password_hash="x",
                litellm_user_id="u1", **extra)


# ── keys of an ended account ─────────────────────────────────────────────


async def test_a_suspension_blocks_the_keys_the_account_issued_too(monkeypatch):
    calls: list[tuple[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        key = json.loads(request.content)["key"]
        calls.append((request.url.path, key))
        return httpx.Response(404 if key == "sk-gone" else 200, json={})

    async def yes():
        return True

    async def client():
        return httpx.AsyncClient(base_url="http://gw", transport=httpx.MockTransport(answer))

    monkeypatch.setattr(litellm, "_configured", yes)
    monkeypatch.setattr(litellm, "_client", client)
    monkeypatch.setattr(litellm, "user_key", lambda user: "sk-main")
    assert await litellm.set_key_blocked(_user(), True, ["sk-gone", "sk-named"])
    assert calls == [("/key/block", k) for k in ("sk-main", "sk-gone", "sk-named")]


@pytest.mark.parametrize(("owner", "user", "refused"), [
    (("u1", True), _user(status=UserStatus.active), False),
    (("u1", True), _user(status=UserStatus.suspended), True),
    (("u1", True), None, True),
    (("operator", False), None, False),
    (None, None, False),
])
async def test_the_proxy_refuses_only_keys_of_inactive_accounts(monkeypatch, owner, user, refused):
    async def owner_of(secret, *, fresh=False):
        return owner

    async def user_of(user_id):
        return user

    monkeypatch.setattr(llm_caller, "_owner_of", owner_of)
    monkeypatch.setattr(llm_caller, "_user_of", user_of)
    assert await llm_caller.owner_inactive("sk-x") is refused


# ── what a gateway request may hand to a twin ────────────────────────────


@pytest.fixture
def guarded(monkeypatch):
    async def policy():
        return Governance(external_data_guard=True, pii_masking=False)

    monkeypatch.setattr(governance, "current_for_egress", policy)


@pytest.mark.parametrize(("body", "leaves"), [
    ({"messages": [{"role": "user", "content": "수도가 어디인가요"}]}, True),
    ({"messages": [{"role": "user", "content": f"주민번호 {RRN}"}]}, False),
    ({"input": [{"role": "tool", "content": [{"type": "text", "text": RRN}]}]}, False),
    ({"system": f"고객 {RRN}", "messages": []}, False),
    ({"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}]}]}, False),
    ({"messages": [{"role": "user", "content": [
        {"type": "x", "source": "data:image/png;base64,AAAA"}]}]}, False),
])
async def test_a_request_with_personal_data_or_pictures_stays_on_the_local_model(
        guarded, body, leaves):
    assert await llm_caller.body_may_leave({"model": "local/q", **body}) is leaves


async def test_an_unreadable_policy_keeps_the_request_inside(monkeypatch):
    async def policy():
        raise governance.GovernanceUnavailable

    monkeypatch.setattr(governance, "current_for_egress", policy)
    assert not await llm_caller.body_may_leave({"messages": []})


@pytest.mark.parametrize("body", [
    b'{"a":[{"type" :  "audio"}]}', b'{"a":{"type":"\\u0061udio"}}',
    b'{"m":[{"input_audio":{}}]}', b'{"u":"data:audio/wav;base64,AA"}',
])
def test_audio_is_found_whatever_the_json_looks_like(body):
    assert llm._carries_audio(body)


def test_a_word_about_audio_is_no_audio():
    assert not llm._carries_audio(b'{"messages":[{"content":"audio_url, input_audio"}]}')


async def test_the_twins_refusal_reaches_a_caller_that_streams_it(monkeypatch):
    def answer(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] == "local/q":
            return httpx.Response(429, headers={"x-kloudllm-error": "local_saturated"},
                                  json={"error": {"type": "local_saturated"}})
        return httpx.Response(400, json={"error": "budget"})

    async def twin(model_id):
        return "or/q"

    monkeypatch.setattr(saturation, "twin_of", twin)
    monkeypatch.setattr(saturation, "may_leave", lambda: True)
    client = httpx.AsyncClient(transport=saturation.TwinTransport(httpx.MockTransport(answer)))
    response = await client.send(client.build_request(
        "POST", "http://gw/v1/chat/completions", json={"model": "local/q"}), stream=True)
    raw = b"".join([part async for part in response.aiter_raw()])
    assert response.status_code == 429 and b"local_saturated" in raw


# ── what the turn sends outside ──────────────────────────────────────────


def test_a_connectors_result_is_masked_and_a_public_page_keeps_its_contacts():
    text = "담당 010-1234-5678, hong.gildong@example.com"
    assert governance.mask_tool_output(text, "crm__find")[1] == 2
    assert governance.mask_tool_output(text, "fetch_url")[1] == 0


async def test_a_document_opened_from_a_file_counts_as_internal_material():
    class _Db:
        async def exec(self, query):
            rows = [Artifact(id="a", user_id="u1", session_id="s", kind=ArtifactKind.docx,
                             title="계약서", data={"sourceFileId": "f1"}),
                    Artifact(id="b", user_id="u1", session_id="s", kind=ArtifactKind.docx,
                             title="새 문서", data={})]
            return SimpleNamespace(all=lambda: rows)

    session = ChatSession(id="s", user_id="u1")
    opened = await sessions.privacy._opened_files(_Db(), session)
    assert opened == ["f1"]
    assert sessions.privacy._internal_data_present(session, None, opened, [])
    assert not sessions.privacy._internal_data_present(session, None, [], [])


def test_a_twin_the_person_cannot_pay_for_is_no_twin():
    model = {"id": "local/q", "dataBoundary": "hybrid", "openrouterTwin": "or/q"}
    catalogue = [model, {"id": "or/q", "kinds": ["chat"], "creditCost": 8}]
    rich, poor = _user(monthly_credits=100), _user(monthly_credits=100, credits_used=100)
    assert sessions.privacy._twin_writer(rich, model, catalogue)["id"] == "or/q"
    assert sessions.privacy._twin_writer(poor, model, catalogue) is None


async def test_personal_data_for_an_internal_model_stays_on_it_and_an_outside_pick_asks():
    inside = {"id": "local/q", "dataBoundary": "hybrid", "openrouterTwin": "or/q",
              "kinds": ["chat"]}
    outside = {"id": "or/q", "dataBoundary": "external", "kinds": ["chat"]}
    common = {
        "user": _user(), "session": ChatSession(id="s", user_id="u1"),
        "policy": Governance(external_data_guard=True, pii_masking=False),
        "catalogue": [inside, outside], "sources": {"current_input": RRN},
        "explicit_action": None, "decision_token": None,
    }
    kept = await sessions.privacy._resolve_privacy(requested=[inside], **common)
    assert kept.action == "strict_local" and kept.strict_local and not kept.mask_outbound
    assert (
        sessions.privacy._twin_writer(_user(monthly_credits=9), kept.models[0], [outside]) is None
    )
    asked = await sessions.privacy._resolve_privacy(requested=[outside], **common)
    assert asked.status_code == 409


# ── others ───────────────────────────────────────────────────────────────


def test_a_share_reader_gets_the_text_and_nothing_of_how_it_was_made():
    row = Message(id="m", session_id="s", role=Role.assistant, content="답변",
                  steps=[{"query": "내부 검색어"}], superseded=[{"content": "버린 답변"}],
                  usage={"credits": 3}, routing={"action": "none"}, created_at=utcnow())
    wire = SharedMessageOut.of(MessageOut.of(row)).model_dump(by_alias=True)
    assert set(wire) == {"id", "role", "content", "artifactIds", "artifactVersion", "startedFrom",
                         "createdAt"}


def test_a_credential_stays_one_argument_of_a_connectors_command():
    argv = mcp.command_argv("npx server --token ${KEY} '${KEY}'", {"KEY": "x --root /; rm"})
    assert argv == ["npx", "server", "--token", "x --root /; rm", "x --root /; rm"]


@pytest.mark.parametrize(("env", "secret", "starts"), [
    ("prod", "$(openssl rand -hex 32)", False),
    ("dev", "$(openssl rand -hex 32)", False),
    ("prod", "change-me", False),
    ("dev", "change-me", True),
    ("prod", "a" * 64, True),
])
def test_a_placeholder_secret_stops_the_start(monkeypatch, env, secret, starts):
    monkeypatch.setattr(main.settings, "env", env)
    monkeypatch.setattr(main.settings, "jwt_secret", secret)
    monkeypatch.setattr(main.settings, "secret_key", "")
    if starts:
        main._refuse_placeholder_secrets()
    else:
        with pytest.raises(RuntimeError, match="KCHAT_JWT_SECRET"):
            main._refuse_placeholder_secrets()


def test_one_address_is_limited_and_another_is_not(monkeypatch):
    monkeypatch.setattr(auth, "_ip_hits", {})
    monkeypatch.setitem(auth._IP_LIMITS, "forgot", 2)
    here = SimpleNamespace(headers={"X-Forwarded-For": "203.0.113.1"}, client=None)
    there = SimpleNamespace(headers={"X-Forwarded-For": "203.0.113.2"}, client=None)
    auth._check_ip(here, "forgot")
    auth._check_ip(here, "forgot")
    with pytest.raises(HTTPException) as refused:
        auth._check_ip(here, "forgot")
    assert refused.value.status_code == 429 and int(refused.value.headers["Retry-After"]) > 0
    auth._check_ip(there, "forgot")


async def test_the_refresh_grace_ends_with_the_session():
    class _Db:
        def __init__(self, live):
            self.live = live

        async def exec(self, query):
            return SimpleNamespace(first=lambda: self.live)

    row = SimpleNamespace(revoked_at=utcnow() - timedelta(seconds=1))
    assert auth._within_grace(row)
    assert await auth._family_alive(_Db("t2"), "f")
    assert not await auth._family_alive(_Db(None), "f")
