"""Side calls (fact-check, title, memory extractor) report their tokens and reach the ledger."""

from __future__ import annotations

import pytest
from patching import patch_package

from app.models.chat import ChatSession
from app.models.user import CreditLedger, User
from app.models.workspace import Memory, MemoryType
from app.routers import sessions as sessions_router
from app.services import auto_memory, chat


def _reply(text: str, prompt_tokens: int, completion_tokens: int) -> dict:
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }


class _Response:
    def __init__(self, payload: dict):
        self.status_code = 200
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


_SLIDE = {
    "id": "s_1",
    "title": "전기차 현황",
    "bullets": ["2024년 등록대수는 60만 대를 넘었다", "국내 점유율은 12%다"],
}


class _TitleClient:
    def __init__(self, payload: dict, **_kwargs):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, _path: str, *, json: dict):
        return _Response(self.payload)


@pytest.mark.asyncio
async def test_a_generated_title_comes_back_with_what_it_cost(monkeypatch) -> None:
    async def litellm_config():
        return "http://litellm.test", "master"

    monkeypatch.setattr(chat.settings_store, "litellm_config", litellm_config)
    monkeypatch.setattr(
        chat.httpx,
        "AsyncClient",
        lambda **kw: _TitleClient(_reply("전기차 등록 현황", 220, 8), **kw),
    )

    title, usage = await chat.generate_title(
        "local/small", "질문", "답변", "key"
    )

    assert title == "전기차 등록 현황"
    assert usage == {"inputTokens": 220, "outputTokens": 8}


@pytest.mark.asyncio
async def test_a_title_the_model_refused_to_write_still_cost_tokens(monkeypatch) -> None:
    async def litellm_config():
        return "http://litellm.test", "master"

    monkeypatch.setattr(chat.settings_store, "litellm_config", litellm_config)
    monkeypatch.setattr(
        chat.httpx,
        "AsyncClient",
        lambda **kw: _TitleClient(_reply("   ", 220, 4), **kw),
    )

    title, usage = await chat.generate_title("local/small", "질문", "답변", "key")

    assert title is None
    assert usage == {"inputTokens": 220, "outputTokens": 4}


@pytest.mark.parametrize(
    ("reply", "title"),
    [
        ("**전기차** 등록 현황", "전기차 등록 현황"),
        ("\n## “`git` 사용법”\n설명", "git 사용법"),
        ("__init__ 메서드", "__init__ 메서드"),
    ],
)
def test_a_title_keeps_no_markdown_marks(reply, title) -> None:
    assert chat._plain_title(reply) == title


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("asked", "language"),
    [("How do I renew my passport?", "영어로"), ("여권 갱신 방법 알려줘", "한국어로")],
)
async def test_a_title_is_asked_for_in_the_language_of_the_question(
    monkeypatch, asked, language
) -> None:
    sent: list[dict] = []

    async def litellm_config():
        return "http://litellm.test", "master"

    class Client(_TitleClient):
        async def post(self, *args, **kwargs):
            sent.append(kwargs["json"])
            return await super().post(*args, **kwargs)

    monkeypatch.setattr(chat.settings_store, "litellm_config", litellm_config)
    monkeypatch.setattr(chat.httpx, "AsyncClient", lambda **kw: Client(_reply("t", 1, 1), **kw))

    await chat.generate_title("local/small", asked, "answer", "key")

    assert f"반드시 {language}" in sent[0]["messages"][0]["content"]


class _MemoryDb:
    """Enough of a session for the extractor: one query and a few adds."""

    def __init__(self, rows: list[Memory]):
        self.rows = rows
        self.added: list[object] = []

    async def exec(self, _statement):
        rows = self.rows

        class _Result:
            def all(self):
                return rows

        return _Result()

    def add(self, value) -> None:
        self.added.append(value)


@pytest.mark.asyncio
async def test_a_turn_worth_remembering_nothing_from_still_cost_a_call(
    monkeypatch,
) -> None:
    """An empty extraction still reports the call's tokens."""

    async def litellm_config():
        return "http://litellm.test", "master"

    monkeypatch.setattr(auto_memory.settings_store, "litellm_config", litellm_config)
    monkeypatch.setattr(
        auto_memory.httpx,
        "AsyncClient",
        lambda **kw: _TitleClient(_reply("[]", 640, 3), **kw),
    )

    user = User(email="person@example.test", password_hash="hash", name="Person")
    written, usage = await auto_memory.extract(
        _MemoryDb([]),
        user,
        user_message="저는 단국대 보안랩 소속입니다",
        assistant_message="알겠습니다",
        api_key="key",
        model="local/small",
    )

    assert written == 0
    assert usage == {"inputTokens": 640, "outputTokens": 3}


class _TurnDb:
    """The connections a turn opens for itself, once the streaming is over."""

    def __init__(self, session: ChatSession, user: User):
        self.session = session
        self.user = user
        self.added: list[object] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, model, key):
        if model is ChatSession and key == self.session.id:
            return self.session
        if model is User and key == self.user.id:
            return self.user
        return None

    def add(self, value) -> None:
        self.added.append(value)

    async def commit(self) -> None:
        return None


@pytest.mark.asyncio
async def test_a_generated_title_gets_its_own_ledger_line(monkeypatch) -> None:
    """The title is a separate ledger line at the title model's price."""
    session = ChatSession(id="session-1", user_id="user-1")
    user = User(
        id="user-1",
        email="person@example.test",
        password_hash="hash",
        name="Person",
    )
    db = _TurnDb(session, user)
    turn_model = {"id": "vendor/dear", "creditCost": 40, "inputCreditCost": 20}
    cheap = {"id": "local/small", "kinds": ["chat"], "creditCost": 2, "inputCreditCost": 1}
    seen: dict = {}

    async def run_turn(*_args, **_kwargs):
        yield {"type": "delta", "text": "답변"}
        yield {"type": "usage", "inputTokens": 1_000, "outputTokens": 100}

    async def catalogue():
        return {"models": [cheap]}

    async def title(model_id, *_args, **_kwargs):
        seen["title"] = model_id
        return "전기차 등록 현황", {"inputTokens": 4_000, "outputTokens": 500}

    async def store_artifacts(**_kwargs):
        return None

    async def enrich_memory(**_kwargs):
        # The step is not looked at here.
        return None

    patch_package(monkeypatch, sessions_router, "SessionLocal", lambda: db)
    monkeypatch.setattr(sessions_router.answer.agent_service, "run_turn", run_turn)
    _helper_is(monkeypatch, [cheap["id"]])
    monkeypatch.setattr(sessions_router.answer.model_service, "list_models", catalogue)
    monkeypatch.setattr(sessions_router.answer.chat_service, "generate_title", title)
    patch_package(monkeypatch, sessions_router, "_store_artifacts", store_artifacts)
    patch_package(monkeypatch, sessions_router, "_enrich_memory", enrich_memory)

    async for _ in sessions_router.answer._run_turn(
        user_id=user.id,
        api_key="key",
        auto_memory=False,
        session_id=session.id,
        model=turn_model,
        messages=[],
        tools=[],
        first_user_message="질문",
        is_first_turn=True,
    ):
        pass

    assert seen["title"] == cheap["id"]
    assert session.title == "전기차 등록 현황"
    reasons = [row.reason for row in db.added if isinstance(row, CreditLedger)]
    assert reasons == ["chat.completion", "chat.title"]
    entries = {row.reason: row.delta for row in db.added if isinstance(row, CreditLedger)}
    # The answer at the answer's price, the title at the title's.
    assert entries["chat.completion"] == -24
    assert entries["chat.title"] == -5


@pytest.mark.asyncio
async def test_a_memory_extraction_is_billed_at_the_model_that_read_the_turn(
    monkeypatch,
) -> None:
    """The memory extraction is a separate ledger line at the enrichment model's price."""
    session = ChatSession(id="session-1", user_id="user-1")
    user = User(
        id="user-1",
        email="person@example.test",
        password_hash="hash",
        name="Person",
    )
    db = _TurnDb(session, user)
    turn_model = {"id": "vendor/dear", "creditCost": 40, "inputCreditCost": 20}
    cheap = {"id": "local/small", "kinds": ["chat"], "creditCost": 2, "inputCreditCost": 1}
    seen: dict = {}

    async def catalogue():
        return {"models": [cheap]}

    async def extract(_db, _user, **kwargs):
        seen.update(kwargs)
        return 0, {"inputTokens": 4_000, "outputTokens": 500}

    async def nothing(*_args, **_kwargs):
        return None

    patch_package(monkeypatch, sessions_router, "SessionLocal", lambda: db)
    monkeypatch.setattr(sessions_router.after.artifact_extract, "store_requested", nothing)
    _helper_is(monkeypatch, [cheap["id"]])
    monkeypatch.setattr(sessions_router.answer.model_service, "list_models", catalogue)
    monkeypatch.setattr(sessions_router.after.auto_memory_service, "extract", extract)

    await sessions_router.after._enrich_memory(
        user_id=user.id,
        session_id=session.id,
        content="답변",
        first_user_message="질문",
        api_key="key",
        model=turn_model,
        auto_memory=True,
    )

    assert seen["model"] == cheap["id"]
    entry = next(row for row in db.added if isinstance(row, CreditLedger))
    assert entry.reason == "chat.memory"
    assert entry.session_id == session.id
    # The extractor's own price, not the turn's.
    assert entry.delta == -5


@pytest.mark.asyncio
async def test_an_extraction_that_never_reached_the_model_costs_nothing(
    monkeypatch,
) -> None:
    """A full memory store means no call and no charge."""

    async def litellm_config():  # pragma: no cover - the point is it is unused
        raise AssertionError("a full memory store must not reach the gateway")

    monkeypatch.setattr(auto_memory.settings_store, "litellm_config", litellm_config)
    full = [
        Memory(user_id="u", name=f"m{n}", body=f"사실 {n}", type=MemoryType.user)
        for n in range(auto_memory._MAX_TOTAL)
    ]

    user = User(email="person@example.test", password_hash="hash", name="Person")
    written, usage = await auto_memory.extract(
        _MemoryDb(full),
        user,
        user_message="질문",
        assistant_message="답변",
        api_key="key",
        model="local/small",
    )

    assert (written, usage) == (0, {"inputTokens": 0, "outputTokens": 0})


def _helper_is(monkeypatch, models):
    """The helper models, fixed for the test."""
    monkeypatch.setattr(sessions_router.model_choice.helper_models, "ranked", lambda *_args: models)
