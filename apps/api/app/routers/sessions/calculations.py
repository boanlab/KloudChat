"""Tables and calculations a turn must work out with a tool."""

from __future__ import annotations

from fastapi import HTTPException

from app.models.chat import Message, Role
from app.models.workspace import StoredFile
from app.services import calculation_policy, file_schema
from app.services import files as file_service
from app.services.tools.base import Tool

_CALCULATION_INSTRUCTION = (
    "이 요청은 수치 계산이 필요합니다. 답변 전에 지정된 계산 도구를 호출하세요. "
    "계산이 아닌 질문(절차·조언·설명)이 함께 있어도 첫 응답은 계산 도구 호출이어야 하며, "
    "나머지 질문에는 계산 결과를 받은 뒤 함께 답하세요. "
    "문제에 주어진 값·분모·가중치·단위를 보존하여 식을 작성하고, 없는 조건을 만들지 마세요. "
    "계산 결과를 설명할 때 도구의 값과 대조하고, 검산하지 않은 다른 수치를 "
    "해설에 보태지 마세요. 도구는 입력한 식의 산술만 검증하며 문제 해석까지 보증하지 않습니다."
)


def _calculation_followup_required(
    history: list[Message], outbound_bodies: list[str], session_id: str, content: str,
) -> bool:
    """Binds up to eight completed arithmetic pairs without certifying the answer."""
    if (
        not calculation_policy.is_calculation_followup(content)
        or len(history) != len(outbound_bodies)
    ):
        return False
    for index in range(len(history) - 2, max(-1, len(history) - 18), -2):
        question, answer = history[index:index + 2]
        if (
            question.session_id != session_id or answer.session_id != session_id
            or question.role is not Role.user or answer.role is not Role.assistant
            or not answer.model
            or (answer.routing or {}).get("answerOrigin") not in {None, "model"}
            or any(
                row.attachments or row.variants or row.artifact_ids or row.failure
                for row in (question, answer)
            )
            or not calculation_policy.is_plain_numeric_answer(outbound_bodies[index + 1])
        ):
            return False
        # only privacy-processed bodies establish a seed or continuation
        if calculation_policy.requires_calculation(outbound_bodies[index]):
            return True
        if not calculation_policy.is_calculation_followup(outbound_bodies[index]):
            return False
    return False


def _material_text(messages: list[dict]) -> str:
    """What the person gave this conversation (turns, attached text), for grounding."""
    parts = []
    for one in messages:
        if one.get("role") in ("assistant", "system"):
            continue
        content = one.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        parts.append(str(content or ""))
    return "\n".join(parts)


def _calculation_preflight_tool(tools: list[Tool]) -> str:
    available = {tool.name for tool in tools if tool.source == "builtin" and tool.read_only}
    if "calculate" in available:
        return "calculate"
    raise HTTPException(status_code=409, detail="calculation_tool_unavailable")


_TABLE_SUFFIXES = (".csv", ".tsv", ".xlsx", ".xlsm", ".xls")
_TABLE_MIMES = frozenset({
    "text/csv",
    "text/tab-separated-values",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroenabled.12",
})


def _table_attachments(rows: list[StoredFile]) -> list[StoredFile]:
    """This turn's data-table attachments, by name or detected type."""
    return [
        row for row in rows
        if row.storage_key
        and (row.name.lower().endswith(_TABLE_SUFFIXES) or (row.mime or "").lower() in _TABLE_MIMES)
    ]


def _blob_or_none(key: str) -> bytes | None:
    try:
        return file_service.read_blob(key)
    except OSError:
        return None


def _table_analysis_instruction(files: list[tuple[str, bytes | None]]) -> str:
    """Forced run_code hop's brief: files to read and their columns."""
    lines = []
    for name, data in files[:6]:
        schema = file_schema.describe(name, data) if data is not None else ""
        # names and headers only: model must not copy preview rows
        heads = [
            line.strip() for line in schema.splitlines()[1:]
            if line.lstrip().startswith(("열(", "- 시트", "시트 "))
        ][:6]
        lines.append(f"- {name}" + (": " + " / ".join(heads) if heads else ""))
    return (
        "이 요청은 첨부한 표의 수치를 다룹니다. 첫 응답은 run_code 도구 호출이어야 합니다. 표의 "
        "값을 답에 옮겨 적어 손으로 계산하지 말고, task 에 어느 파일의 어느 열로 무엇을 계산해 "
        "print 로 보여 줄지 적으세요(files 에 파일 이름). 요청한 항목은 모두 한 번의 실행에 담아 "
        "(task 에 번호대로 적고 전부 print) 한 번에 구하세요. 항목마다 한 번씩 나눠 부르면 호출 "
        "한도에 닿아 나머지를 손으로 더하게 됩니다. 결과를 받은 뒤 답의 수치는 실행 결과에 "
        "나온 값만 쓰세요. 결과에 없는 수치가 필요하면 한 번 더 실행해 구하고, "
        "파일로 구할 수 없는 값은 지어내지 말고 그 값 없이도 맞는 문장으로 쓰세요.\n"
        "샌드박스 현재 디렉터리에 있는 파일:\n" + "\n".join(lines)
    )
