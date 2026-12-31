"""Tool definitions a turn offers, and which stay inside."""

from __future__ import annotations

import json
from typing import Any

from app.services import governance
from app.services.tools.base import Tool, openai_snapshot

_STRICT_LOCAL_TOOL_NAMES = frozenset(
    {
        # no network egress; "builtin" source alone not proof
        "calculate",
        "search_knowledge",
        "create_artifact",
        "create_chart",
        "use_skill",
        # self-hosted sandbox, networking off; offered only when `sandbox_in_boundary`
        "run_skill_script",
        "run_code",
        # the conversation's own HWP, Word, PowerPoint or sheet file, edited in process
        "hwp_read",
        "hwp_edit",
        "hwp_write",
        "hwp_restore",
        "docx_read",
        "docx_edit",
        "docx_write",
        "docx_restore",
        "pptx_read",
        "pptx_edit",
        "pptx_write",
        "pptx_restore",
        "xlsx_read",
        "xlsx_edit",
        "xlsx_write",
        "xlsx_restore",
        # a project paper's own figures, cut in process
        "pdf_figures",
    }
)


def _strict_local_tools(tools: list[Tool]) -> list[Tool]:
    """Keeps only tools with no network egress; admin HTTP endpoints don't qualify."""
    return [
        tool for tool in tools if tool.source == "builtin" and tool.name in _STRICT_LOCAL_TOOL_NAMES
    ]


def _serialized_tool_definitions(definitions: list[dict[str, Any]]) -> str:
    """Stable text for both privacy inspection and decision-token hashing."""
    return json.dumps(
        definitions,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _tool_definition_source(tools: list[Tool]) -> str:
    """The exact ordered schema array the OpenAI request would carry."""
    return _serialized_tool_definitions(openai_snapshot(tools))


def _drop_sensitive_tool_definitions(tools: list[Tool], *, legacy: bool = False) -> list[Tool]:
    """Drops whole tools whose schema has a finding; renaming keys desyncs the registry."""
    return [
        tool
        for tool in tools
        if not governance.findings(
            {"tool_definitions": _tool_definition_source([tool])},
            legacy=legacy,
        )
    ]
