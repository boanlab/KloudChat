"""A self-hosted DeepSeek reads its own reasoning back between tool steps."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.services import agent
from app.services.tools.base import Tool, ToolContext, ToolResult

DEEPSEEK = "local/deepseek-v4-flash"
MATERIAL_ASK = "첨부한 3분기 실적 자료에서 매출이 줄어든 이유를 근거와 함께 정리해 줘"


class _Response:
    def __init__(self, lines: list[str], status: int = 200, stall: float = 0.0,
                 drop_after: int | None = None, headers: dict[str, str] | None = None) -> None:
        self.status_code, self._lines, self._stall, self._drop = status, lines, stall, drop_after
        self.headers: dict[str, str] = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args) -> None:
        return None

    async def aread(self) -> bytes:
        return b'{"error": {"type": "local_saturated", "code": "429"}}'

    async def aiter_lines(self):
        import httpx

        if self._stall:
            await asyncio.sleep(self._stall)
        for index, line in enumerate(self._lines):
            if self._drop is not None and index == self._drop:
                raise httpx.RemoteProtocolError("peer closed connection")
            yield line


def _said(text: str) -> str:
    return f"data: {json.dumps({'choices': [{'delta': {'content': text}}]})}"


_USAGE = 'data: {"choices":[],"usage":{"prompt_tokens":100,"completion_tokens":10}}'
_CALL = ('data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1",'
         '"function":{"name":"search_knowledge","arguments":"{\\"query\\":\\"매출\\"}"}}]}}]}')
ANSWER = "3분기 매출은 주요 고객사 발주 감소로 12% 줄었습니다."


class _Client:
    def __init__(self, seen: list[dict], deepseek) -> None:
        self._seen, self._deepseek = seen, deepseek

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args) -> None:
        return None

    def stream(self, _method: str, _path: str, *, json: dict) -> _Response:
        self._seen.append(json)
        if json["model"] == DEEPSEEK:
            return self._deepseek(len([s for s in self._seen if s["model"] == DEEPSEEK]))
        return _Response([_said(ANSWER), _USAGE, "data: [DONE]"])


async def _run(monkeypatch, deepseek):
    seen: list[dict] = []

    async def client(*_args, **_kwargs):
        return _Client(seen, deepseek)

    async def search(_args):
        return ToolResult(content="3분기 매출 120억 원, 전분기 136억 원. 주요 고객사 발주 감소.")

    monkeypatch.setattr(agent, "_client", client)
    tool = Tool(name="search_knowledge", description="자료 검색", parameters={"type": "object"},
                run=search, label="자료 찾기", read_only=True)
    events = [
        event async for event in agent.run_turn(
            DEEPSEEK,
            [{"role": "system", "content": "시스템"}, {"role": "user", "content": MATERIAL_ASK}],
            [tool],
            ToolContext(user_id="user", session_id="session", api_key="key",
                        request=MATERIAL_ASK),
            strict_local=True,
        )
    ]
    return events, seen


def _text(events: list[dict]) -> str:
    text = ""
    for event in events:
        if event["type"] == "delta":
            text += event["text"]
        elif event["type"] == "retract":
            text = text.replace(event["text"], "", 1)
    return text


_THOUGHT = 'data: {"choices":[{"delta":{"reasoning_content":"매출 감소 근거를 찾자."}}]}'


@pytest.mark.asyncio
async def test_deepseek_reads_its_own_reasoning_back_between_tool_steps(monkeypatch) -> None:
    def deepseek(n: int) -> _Response:
        if n == 1:
            return _Response([_THOUGHT, _CALL, _USAGE, "data: [DONE]"])
        return _Response([_said(ANSWER), _USAGE, "data: [DONE]"])

    events, seen = await _run(monkeypatch, deepseek)
    assert _text(events).strip() == ANSWER
    step = next(m for m in seen[1]["messages"] if m.get("tool_calls"))
    assert step["reasoning_content"] == "매출 감소 근거를 찾자."
