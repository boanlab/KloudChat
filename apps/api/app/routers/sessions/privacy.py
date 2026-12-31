"""What a turn may send outside: detection, masking, strict-local routing and its audit record."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.db import SessionLocal
from app.core.deps import DbSession, client_ip
from app.models.chat import ChatSession, Message, Role
from app.models.governance import Governance
from app.models.user import AuditEvent, User
from app.models.workspace import Artifact, ArtifactKind, StoredFile
from app.routers.sessions.common import _part_texts
from app.routers.sessions.model_choice import _allowed_models, _combined_boundary, _strict_model
from app.schemas.auth import Preferences
from app.services import (
    docx_edit,
    governance,
    hwpx_edit,
    office_doc,
    pptx_edit,
    sandbox,
    sheet_edit,
)
from app.services import models as model_service
from app.services.credits import has_headroom
from app.services.workspace_context import ContextBlock


@dataclass(slots=True)
class _PrivacyResolution:
    models: list[dict]
    action: str
    findings: list[governance.Finding]
    routing: dict[str, Any]
    mask_outbound: bool = False

    @property
    def strict_local(self) -> bool:
        return bool(self.models) and all(
            model.get("dataBoundary") == "self_hosted" and model.get("strictLocal") is True
            for model in self.models
        )


#: Context sources that are the organisation's own material.
_INTERNAL_SOURCES = (
    "attachment", "project.knowledge", "project.instructions", "project.design", "memory"
)


def _document_stays_inside(
    session: ChatSession, model: dict, policy, blocks, attachments: list[str] | None,
    history: list[Message],
) -> bool:
    """Whether a report or deck runs on strict-local models only (`_document_route`), so nothing is
    masked."""
    return bool(
        _strict_model(model)
        or _kept_inside(policy, session, blocks, attachments, history)
    )


def _kept_inside(
    policy, session: ChatSession, blocks, attachments: list[str] | None,
    history: list[Message],
) -> bool:
    """Whether the turn must stay on strict-local models: a local-only conversation always,
    internal material where the policy says so."""
    return bool(session.local_only) or bool(
        policy.internal_data_strict_local
        and _internal_data_present(session, blocks, attachments, history))


async def _opened_files(db: AsyncSession, session: ChatSession | None) -> list[str]:
    """File-box files the conversation's documents were opened from: internal material, as an
    attachment is."""
    if session is None or not session.id:
        return []
    rows = (await db.exec(select(Artifact).where(Artifact.session_id == session.id))).all()
    return [source for row in rows if (source := office_doc.source_of(row.data))]


_PLAIN_TEXT: dict[ArtifactKind, Callable[[bytes], str]] = {
    ArtifactKind.hwp: hwpx_edit.plain_text,
    ArtifactKind.docx: docx_edit.plain_text,
    ArtifactKind.pptx: pptx_edit.plain_text,
    ArtifactKind.xlsx: sheet_edit.plain_text,
}


def _strings_in(value: Any) -> list[str]:
    """Every string of a JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [s for item in value for s in _strings_in(item)] if isinstance(value, list) else []


async def _attached_texts(db: AsyncSession, user: User, session: ChatSession) -> list[str]:
    """The text of every file the conversation's messages carry."""
    ids = await sandbox.attached_ids(db, session.id)
    return [text for text in (await db.exec(select(StoredFile.text).where(
        col(StoredFile.id).in_(ids), StoredFile.user_id == user.id))).all() if text] if ids else []


async def _document_words(artifact: Artifact | None) -> str:
    """A document's own text for the privacy scan: what the turn's tools or revision send."""
    if artifact is None:
        return ""
    if artifact.kind in (ArtifactKind.report, ArtifactKind.deck):
        return "\n".join(_part_texts(artifact))
    reader = _PLAIN_TEXT.get(artifact.kind)
    if reader is None or not artifact.storage_key:
        return ""
    try:
        return await asyncio.to_thread(lambda: reader(office_doc.read(artifact)))
    except Exception:  # noqa: BLE001 — an unreadable file is not sent either
        return str((artifact.data or {}).get("text") or "")


def _internal_data_present(
    session: ChatSession,
    blocks: tuple[ContextBlock, ...] | list[ContextBlock] | None,
    attachment_ids: list[str] | None = None,
    history: list[Message] | None = None,
) -> bool:
    """Whether this turn handles internal material; once true for a session, stays true."""
    if attachment_ids or getattr(session, "project_id", None) \
            or getattr(session, "internal_data", False) is True:
        return True
    for message in history or []:
        if getattr(message, "attachments", None):
            return True
        routing = getattr(message, "routing", None)
        if isinstance(routing, dict) and routing.get("action") == "internal_strict_local":
            return True
    return any(block.source in _INTERNAL_SOURCES for block in blocks or [])


def _strict_route_possible(
    model: dict, catalogue: list[dict], policy: Governance, user: User,
) -> bool:
    """Whether privacy routing could go strict-local (in-boundary tools needed first): internal
    material, or personal data under the guard, moves to the same model's strict view."""
    if _strict_model(model):
        return True
    if (policy.internal_data_strict_local or policy.external_data_guard) \
            and _strict_twin(model, catalogue, set(user.allowed_models or [])):
        return True
    safe_ids = set(policy.privacy_safe_model_ids or [])
    return any(m.get("id") in safe_ids for m in model_service.strict_choices(catalogue))


def _strict_twin(model: dict, catalogue: list[dict], allowed: set[str]) -> dict | None:
    """The `local/` model itself as strict-local (no fallback to its OpenRouter twin), if
    listed and allowed; None for a model outside."""
    model_id = str(model.get("id") or "")
    if not model_service.is_local(model_id):
        return None
    listed = next((m for m in catalogue if m.get("id") == model_id), None)
    if listed is None or "chat" not in listed.get("kinds", []):
        return None
    strict = model_service.local_only_view(listed)
    if not _strict_model(strict):
        return None
    return strict if not allowed or model_id in allowed else None


def _twin_writer(user: User, model: dict, catalogue: list[dict]) -> dict | None:
    """The OpenRouter twin of a `local/` writer (`openrouterTwin`), when listed, chat-capable,
    allowed and affordable to this person; KloudChat, not KloudLLM, sends a saturated turn there.
    None for a strict-local row (a local-only conversation's view, `models.local_only_view`)."""
    twin_id = str(model.get("openrouterTwin") or "")
    if not twin_id or model.get("dataBoundary") != "hybrid":
        return None
    twin = model_service.find(_allowed_models(user, catalogue, kind="chat"), twin_id)
    if twin is None or "chat" not in (twin.get("kinds") or []) or not has_headroom(user, twin):
        return None
    return twin


def _twin_affordable(user: User, model: dict, catalogue: list[dict]) -> bool:
    """Whether a saturated call of this turn may go to a twin; for a writer without one only its
    helpers might, on whatever credits are left."""
    if model.get("openrouterTwin"):
        return _twin_writer(user, model, catalogue) is not None
    return user.credits_remaining > 0


def _safe_models(policy: Governance, catalogue: list[dict], allowed: set[str]) -> list[dict]:
    """Privacy-safe strict-local chat models in the admin's priority order (governance screen)."""
    by_id = {m.get("id"): m for m in model_service.strict_choices(catalogue)}
    return [
        by_id[model_id]
        for model_id in dict.fromkeys(policy.privacy_safe_model_ids or [])
        if model_id in by_id
        and "chat" in by_id[model_id].get("kinds", [])
        and (not allowed or model_id in allowed)
    ]


def _planned_web_search(history: list[Message]) -> bool | str:
    """Web-search setting of the latest question that recorded one; off if none."""
    for message in reversed(history):
        if message.role is not Role.user:
            continue
        options = (message.routing or {}).get("turnOptions") or {}
        if "webSearch" in options:
            value = options["webSearch"]
            return value if value in (True, "auto") else False
    return False


def _brings_material(content: str) -> bool:
    """Whether a request carries its pasted document, so the writer proceeds without asking."""
    from app.services.context import pasted_material

    return len(pasted_material(content or "")) >= 1500


async def _document_route(
    *,
    db: DbSession,
    user: User,
    session: ChatSession,
    policy,
    catalogue: list[dict],
    model: dict,
    blocks,
    attachments: list[str] | None,
    history: list[Message],
    request: str,
    personal_data: bool = False,
) -> tuple[dict, bool, dict[str, Any] | None] | JSONResponse:
    """Report/deck writer, strict-local flag, route note; internal → strict-local twin.
    `personal_data` under the guard: the writer's own strict view (never its OpenRouter twin),
    else the caller masks."""
    allowed = set(user.allowed_models or [])
    if personal_data and not _strict_model(model) and not _kept_inside(
            policy, session, blocks, attachments, history) and (
            view := _strict_twin(model, catalogue, allowed)):
        return view, True, _personal_strict_routing(model, view)
    if not _strict_model(model) and _kept_inside(policy, session, blocks, attachments, history):
        safe = _safe_models(policy, catalogue, allowed)
        twin = _strict_twin(model, catalogue, allowed) or (safe[0] if safe else None)
        if twin is None:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": "internal_data_requires_strict_local",
                    "action": "internal_data_requires_strict_local",
                    "requestedModels": [model.get("id")],
                    "safeModels": [],
                    "findings": [],
                    "policyVersion": governance.POLICY_VERSION,
                    "detectorVersion": governance.DETECTOR_VERSION,
                },
            )
        return twin, True, {
            "action": "internal_strict_local",
            "requestedModels": [model.get("id")],
            "routedModels": [twin.get("id")],
            "effectiveModels": [twin.get("id")],
            "dataBoundary": twin.get("dataBoundary") or "self_hosted",
        }
    return model, _strict_model(model), None


def _personal_strict_routing(requested: dict, view: dict) -> dict[str, Any]:
    """Route note of a document moved to its writer's strict view over personal data."""
    return {
        "action": "route_strict_local",
        "requestedModels": [requested.get("id")],
        "routedModels": [view.get("id")],
        "effectiveModels": [view.get("id")],
        "dataBoundary": view.get("dataBoundary") or "self_hosted",
    }


def _privacy_sources(
    content: str,
    history: list[Message],
    blocks: tuple[ContextBlock, ...] | list[ContextBlock] | None = None,
    summary: str | None = None,
    document: str = "",
) -> dict[str, str | list[str]]:
    sources: dict[str, str | list[str]] = {
        "current_input": content,
        # the cached summary goes out with the turn: scanned under today's policy
        "conversation_history": [message.content for message in history]
        + ([summary] if summary else []),
    }
    source_kinds = {
        "user.instructions": "user_instructions",
        "agent.instructions": "agent",
        "project.instructions": "project_instructions",
        "project.design": "project_design",
        "attachment": "attachments",
        "project.knowledge": "project_knowledge",
        "memory": "memory",
    }
    if document:
        sources["document"] = document
    for block in blocks or []:
        source = (
            "skills"
            if block.source.startswith("skill:")
            else source_kinds.get(block.source, block.source)
        )
        existing = sources.get(source)
        if existing is None:
            sources[source] = [block.text]
        elif isinstance(existing, list):
            existing.append(block.text)
    return sources


def _privacy_response(
    *,
    rows: list[governance.Finding],
    requested: list[dict],
    safe: list[dict],
    token: str,
    allow_raw: bool,
) -> JSONResponse:
    actions = ["mask_external"]
    if safe:
        actions.insert(0, "route_strict_local")
    if allow_raw:
        actions.append("send_raw_external")
    actions.append("edit")
    actions.append("cancel")
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": "privacy_decision_required",
            "findings": [row.wire() for row in rows],
            "requestedModels": [model["id"] for model in requested],
            "safeModels": [{"id": model["id"], "label": model["label"]} for model in safe],
            "allowedActions": actions,
            "decisionToken": token,
            "detectorVersion": governance.DETECTOR_VERSION,
            "policyVersion": governance.POLICY_VERSION,
        },
    )


async def _resolve_privacy(
    *,
    user: User,
    session: ChatSession,
    policy,
    catalogue: list[dict],
    requested: list[dict],
    sources: dict[str, str | list[str]],
    explicit_action: str | None,
    decision_token: str | None,
    internal_data: bool = False,
    force_strict_local: bool = False,
    chosen_model_id: str | None = None,
) -> _PrivacyResolution | JSONResponse:
    """One egress decision before persistence, billing or upstream; unknown = external.
    Personal data for an internal model stays on its strict view; for an outside one the person
    is asked."""
    rows = (
        governance.findings(sources, legacy=policy.pii_masking)
        if (policy.external_data_guard or policy.pii_masking)
        else []
    )
    requested_ids = [model["id"] for model in requested]
    digest = governance.envelope_digest(sources)

    allowed_models = set(user.allowed_models or [])
    # priority = the admin's order on the governance screen
    safe = _safe_models(policy, catalogue, allowed_models)
    if not safe and session.local_only:
        # the person keeps this conversation inside: any local chat model they may use
        safe = [m for m in model_service.strict_choices(catalogue)
                if "chat" in m.get("kinds", [])
                and (not allowed_models or m["id"] in allowed_models)]

    action = "none"
    effective = requested
    mask_outbound = False
    all_strict = all(_strict_model(model) for model in requested)
    allow_raw = policy.allow_user_raw_external and not policy.pii_masking

    if internal_data and (policy.internal_data_strict_local or force_strict_local) \
            and not all_strict:
        # internal material: strict-local twin, else first privacy-safe model, else refusal
        moved: list[dict] = []
        for model in requested:
            if _strict_model(model):
                moved.append(model)
                continue
            twin = _strict_twin(model, catalogue, allowed_models) or (safe[0] if safe else None)
            if twin is None:
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content={
                        "detail": "internal_data_requires_strict_local",
                        "action": "internal_data_requires_strict_local",
                        "requestedModels": requested_ids,
                        "safeModels": [],
                        "findings": [],
                        "policyVersion": governance.POLICY_VERSION,
                        "detectorVersion": governance.DETECTOR_VERSION,
                    },
                )
            if all(m.get("id") != twin.get("id") for m in moved):
                moved.append(twin)
        effective = moved
        all_strict = True
        action = "internal_strict_local"
    elif rows and all_strict:
        # nothing leaves the boundary: strict-local reads the person's words as given, under
        # org-wide masking too (an outside search query is vetted on its own, `search_consent`)
        action = "strict_local"
    elif rows and policy.pii_masking:
        # org-wide masking always wins outside the boundary
        action = "mask_external"
        mask_outbound = True
    elif rows and action == "internal_strict_local":
        pass
    elif rows and policy.external_data_guard and explicit_action is None and all(
            inside := [_strict_twin(model, catalogue, allowed_models) for model in requested]):
        # an internal model was picked: it answers without its outside twin, nothing to ask
        action, effective = "strict_local", [m for m in inside if m is not None]
    elif rows and policy.external_data_guard:
        preference = Preferences.of(user).privacy_default_action
        chosen = explicit_action or preference
        if chosen == "send_raw_external" and not allow_raw:
            chosen = "ask"
        if chosen == "route_strict_local" and not safe:
            chosen = "ask"

        # request-supplied choice = retry; must match user, session, models, envelope
        if explicit_action and not governance.verify_decision_token(
            decision_token,
            user_id=user.id,
            session_id=session.id,
            requested_models=requested_ids,
            digest=digest,
        ):
            chosen = "ask"

        if chosen == "route_strict_local":
            action = chosen
            # the model picked on the privacy card, else the first in priority order
            effective = [next((m for m in safe if m["id"] == chosen_model_id), safe[0])]
        elif chosen == "mask_external":
            action = chosen
            mask_outbound = True
        elif chosen == "send_raw_external" and allow_raw:
            action = chosen
        else:
            token = governance.issue_decision_token(
                user_id=user.id,
                session_id=session.id,
                requested_models=requested_ids,
                digest=digest,
            )
            return _privacy_response(
                rows=rows,
                requested=requested,
                safe=safe,
                token=token,
                allow_raw=allow_raw,
            )

    routing = {
        "requestedModels": requested_ids,
        "routedModels": [model["id"] for model in effective],
        "effectiveModels": [model["id"] for model in effective],
        "actualModels": [],
        "action": action,
        "dataBoundary": _combined_boundary(effective),
        "modelRoutes": [
            {
                "routedModel": model["id"],
                "actualModel": None,
                "dataBoundary": model.get("dataBoundary") or "unknown",
            }
            for model in effective
        ],
        "detectorVersion": governance.DETECTOR_VERSION,
        "policyVersion": governance.POLICY_VERSION,
        "findingCounts": [row.wire() for row in rows],
    }
    return _PrivacyResolution(effective, action, rows, routing, mask_outbound)


#: what an egress record keeps of each part sent out, and of the whole turn
_EGRESS_PART_CHARS = 20_000
_EGRESS_TOTAL_CHARS = 60_000
#: parts always shown when sent; the others only where the mask changed them
_EGRESS_ALWAYS = frozenset({"prompt", "attachments"})


def _egress_record(
    findings: list[governance.Finding], parts: list[tuple[str, list[str]]],
) -> dict[str, Any] | None:
    """Masked text an outside model was sent, for the answer's owner (`routing.egress`), or None.

    Per-category counts and each part cut to `_EGRESS_PART_CHARS` (`_EGRESS_TOTAL_CHARS` in
    all). `parts` must already be masked: the record never holds an original value."""
    counts: dict[str, int] = {}
    for row in findings:
        if row.source in ("tool_output", "assistant_output") or row.count <= 0:
            continue
        counts[row.category] = counts.get(row.category, 0) + row.count
    if not counts:
        return None
    sent: list[dict[str, Any]] = []
    budget = _EGRESS_TOTAL_CHARS
    for source, texts in parts:
        text = "\n\n".join(t for t in texts if isinstance(t, str) and t.strip())
        if not text or (source not in _EGRESS_ALWAYS
                        and not any(mark in text for mark in governance.PLACEHOLDERS)):
            continue
        cut = text[: min(_EGRESS_PART_CHARS, budget)]
        if not cut:
            break
        sent.append({"source": source, "text": cut,
                     **({"truncated": True} if len(cut) < len(text) else {})})
        budget -= len(cut)
    return {
        "masked": [
            {"category": category, "label": governance.placeholder(category), "count": count}
            for category, count in sorted(counts.items())
        ],
        "parts": sent,
    }


def _without_egress(routing: dict[str, Any] | None) -> dict[str, Any] | None:
    """`routing` without its egress record (`_egress_record`)."""
    if not routing or "egress" not in routing:
        return routing
    return {key: value for key, value in routing.items() if key != "egress"}


def _decision_audit_metadata(response: JSONResponse, session_id: str) -> dict[str, Any]:
    """Value-free fields from a privacy 409 contract."""
    contract = json.loads(response.body)
    return {
        "sessionId": session_id,
        "policyVersion": contract["policyVersion"],
        "detectorVersion": contract["detectorVersion"],
        "findings": contract["findings"],
        "requestedModels": contract["requestedModels"],
        "action": "decision_required",
    }


def _protected_values(
    sources: dict[str, str | list[str]], *, legacy: bool = False
) -> frozenset[str]:
    """Raw values egress masking removes from the user's side of the envelope."""
    return frozenset(
        value
        for raw in sources.values()
        for text in (raw if isinstance(raw, list) else [raw])
        for value in governance.protected_values(text or "", legacy=legacy)
    )


def _mask_list(values: list[str], *, legacy: bool = False) -> list[str]:
    masker = governance.mask_legacy if legacy else governance.mask
    return [masker(value)[0] for value in values]


def _mask_text_tree(value: Any, masker) -> Any:
    """Detached tree with every persisted string sanitized."""
    if isinstance(value, str):
        return masker(value)[0]
    if isinstance(value, dict):
        return {key: _mask_text_tree(item, masker) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_text_tree(item, masker) for item in value]
    if isinstance(value, tuple):
        return tuple(_mask_text_tree(item, masker) for item in value)
    return value


async def _require_egress_policy():
    """Loads the authoritative policy or refuses before any other egress work."""
    try:
        return await governance.current_for_egress()
    except governance.GovernanceUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="governance_unavailable",
        ) from None


async def _audit_policy(
    user: User,
    request: Request,
    action: str,
    detail: str,
    *,
    metadata: dict | None = None,
) -> None:
    """Writes a policy event on its own connection so a refusal's record survives the request."""
    audit_target = (
        str(metadata["sessionId"]) if metadata and metadata.get("sessionId") else user.email
    )
    async with SessionLocal() as db:
        db.add(
            AuditEvent(
                actor_id=user.id,
                action=action,
                target=audit_target,
                detail=detail,
                event_metadata=metadata,
                ip=client_ip(request),
                severity="warn",
            )
        )
        await db.commit()
