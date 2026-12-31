"""Context steps shown before an answer."""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.core.db import SessionLocal
from app.models.chat import Message, Role
from app.models.user import AuditEvent, User
from app.services import chat as chat_service
from app.services import prompt_tier, search_consent
from app.services.credits import settle
from app.services.workspace_context import ContextFile, WorkspaceContext


def _skill_step(event: dict | None) -> dict | None:
    if not event:
        return None
    names = [str(skill.get("name") or "") for skill in event.get("skills") or []]
    return {
        "id": "skills-applied",
        "type": "thinking",
        "label": f"스킬 {len(names)}개 적용",
        "status": "done",
        # structured fields for audit
        "skills": list(event.get("skills") or []),
        "estimatedTokens": int(event.get("estimatedTokens") or 0),
        "detail": (" · ".join(names) + f" · 약 {int(event.get('estimatedTokens') or 0):,} 토큰"),
    }


#: Per-file detail line by `ContextFile.state`.
_FILE_NOTE = {
    "truncated": "{name} · {kept:,}자만 반영",
    "omitted": "{name} · 분량 초과로 제외",
    "unreadable": "{name} · 읽지 못함",
    "picture_unseen": "{name} · 이 모델은 이미지를 볼 수 없음",
    "reading": "{name} 텍스트 인식 중",
    "watching": "{name} 영상 분석 중",
}
#: A state without its own line (a newer `ContextFile` state) still names the file.
_FILE_NOTE_OTHER = "{name}"

_NAMES_SHOWN = 6


def _named(notes: list[str], unit: str) -> str:
    """Detail line naming some files and counting the rest."""
    shown = notes[:_NAMES_SHOWN]
    line = " · ".join(shown)
    if len(notes) > len(shown):
        line += f" 외 {len(notes) - len(shown)}{unit}"
    return line


def _file_context_step(step_id: str, subject: str, files: tuple[ContextFile, ...]) -> dict | None:
    if not files:
        return None
    whole = {"included", "picture"}
    short = [file for file in files if file.state not in whole]
    cut = sum(1 for file in short if file.state == "truncated")
    reading = sum(1 for file in short if file.state == "reading")
    watching = sum(1 for file in short if file.state == "watching")
    dropped = len(short) - cut - reading - watching
    fates = [f"{cut}개 일부 반영"] if cut else []
    if reading:
        fates.append(f"{reading}개 텍스트 인식 중")
    if watching:
        fates.append(f"{watching}개 영상 분석 중")
    if dropped:
        fates.append(f"{dropped}개 제외")
    label = (
        f"{subject} {len(files)}개 중 " + ", ".join(fates)
        if fates
        else f"{subject} {len(files)}개 반영"
    )
    notes = [
        _FILE_NOTE.get(file.state, _FILE_NOTE_OTHER).format(name=file.name, kept=file.kept_chars)
        for file in short
    ]
    detail = _named(notes or [file.name for file in files], "개")
    return {
        "id": step_id,
        "type": "thinking",
        "label": label,
        "status": "done",
        "detail": detail,
        # structured, for audit
        "files": [
            {
                "name": file.name,
                "state": file.state,
                "keptChars": file.kept_chars,
                "totalChars": file.total_chars,
            }
            for file in files
        ],
    }


def _memory_context_step(workspace: WorkspaceContext) -> dict | None:
    names = list(workspace.loaded_memories)
    if not names:
        return None
    detail = _named(names, "건")
    if workspace.total_memories > len(names):
        detail += f" · 저장된 {workspace.total_memories}건 중 최근 {len(names)}건"
    return {
        "id": "context-memories",
        "type": "thinking",
        "label": f"메모리 {len(names)}건 참고",
        "status": "done",
        "detail": detail,
        # names only, never bodies
        "memories": names,
        # client re-renders in reader's language
        "totalMemories": workspace.total_memories,
    }


def _personal_context_step(workspace: WorkspaceContext) -> dict | None:
    """One line: which personal settings shaped the turn, never the text."""
    block = next((b for b in workspace.blocks if b.source == "user.instructions"), None)
    if block is None:
        return None
    parts = []
    if "# 사용자에 대해" in block.text:
        parts.append("나에 대해")
    if "# 사용자가 바라는 답변 방식" in block.text:
        parts.append("답변 방식")
    return {
        "id": "context-personal",
        "type": "thinking",
        "label": "개인 맞춤 설정 적용",
        "status": "done",
        "detail": " · ".join(parts),
        "personal": parts,
    }


def _context_steps(workspace: WorkspaceContext) -> list[dict]:
    """Timeline lines for silently supplied context: memories, attachments, knowledge."""
    steps = [
        _personal_context_step(workspace),
        _memory_context_step(workspace),
        _file_context_step("context-attachments", "첨부", workspace.attachments),
        _file_context_step("context-earlier", "이전 메시지 첨부", workspace.carried),
        _file_context_step("context-knowledge", "프로젝트 지식", workspace.knowledge),
    ]
    return [step for step in steps if step]


def _summary_context_step(dropped: int, *, summarised: bool) -> dict:
    """Timeline line for earlier turns the window could not hold."""
    return {
        "id": "context-summary",
        "type": "thinking",
        "label": (
            f"앞선 대화 {dropped}개 메시지를 요약해 전달"
            if summarised
            else f"앞선 대화 {dropped}개 메시지는 길이 때문에 생략"
        ),
        "status": "done",
        "detail": (
            "대화가 모델이 처리할 수 있는 길이를 넘어 오래된 메시지는 요약해 전달했습니다."
            if summarised
            else "요약을 만들지 못해 오래된 메시지는 전달하지 않았습니다."
        ),
        "summarisedTurns": dropped,
        "summarised": summarised,
    }


def _memory_saved_step(written: int) -> dict:
    return {
        "id": "memory-saved",
        "type": "thinking",
        "label": f"메모리 {written}건 저장",
        "status": "done",
        "detail": "자동 메모리에 추가됨",
        "memoriesWritten": written,
    }


def _setup_step(model_id: str) -> dict:
    """Timeline line: the writer got the light setup (`model_tier.strong`)."""
    return {"id": "setup-light", "type": "thinking", "label": prompt_tier.SETUP_LABEL,
            "status": "done", "detail": f"{prompt_tier.SETUP_DETAIL} · {model_id}"}


def _step_event(step: dict) -> dict:
    """Stored step for the wire: `type` → event name, display category → `category`."""
    return {**step, "type": "step", "category": step["type"]}


def _searches_in(research_log: dict | None) -> int:
    """Queries a document's research step sent; 0 when none."""
    if not research_log or not research_log.get("searched"):
        return 0
    return len(research_log.get("queries") or [])


def _prelude_steps(skills_event: dict | None, context_steps: list[dict] | None) -> list[dict]:
    """Steps a turn opens with: applied skills, then context."""
    applied = _skill_step(skills_event)
    return ([applied] if applied else []) + list(context_steps or [])


async def _search_card(*, user_id: str, session_id: str, card: dict, routing: dict | None,
                       model: str, usage: dict, credits: int) -> AsyncIterator[str]:
    """A strict-local document's turn that stops at the search card: the card is stored on
    the answer row (it survives a reload and any replica answers it) and nothing is sent."""
    stored = {**(routing or {}), "searchConsent": card}
    async with SessionLocal() as db:
        answer = Message(
            session_id=session_id, role=Role.assistant, content=search_consent.PAUSE_TEXT,
            routing=stored, model=model, usage={**usage, "credits": credits},
        )
        db.add(answer)
        user = await db.get(User, user_id)
        if user is not None and credits:
            settle(db, user, credits, reason="chat.completion", session_id=session_id, model=model)
        db.add(AuditEvent(
            actor_id=user_id, action=search_consent.AUDIT_ACTIONS["pending"], target=session_id,
            detail=f"{len(card.get('queries') or [])}",
            event_metadata={"sessionId": session_id, "messageId": answer.id,
                            "queries": [q.get("text") for q in card.get("queries") or []]},
        ))
        await db.commit()
    yield chat_service.sse({"type": "search_consent", "messageId": answer.id,
                            "content": search_consent.PAUSE_TEXT, "routing": stored})
    yield chat_service.sse({"type": "usage", **usage, "credits": credits})
    yield chat_service.sse({"type": "done", "messageId": answer.id})
