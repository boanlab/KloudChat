"""Audit action codes and value diffs; secrets masked, long values clipped."""

from __future__ import annotations

import re
from typing import Any

from fastapi import Request

from app.core.deps import client_ip
from app.models.user import AuditEvent, User

#: all action codes in `audit_events`; admin labels checked by `tests/test_audit_log.py`
ACTIONS: frozenset[str] = frozenset(
    {
        # auth
        "signup",
        "signup.verified",
        "terms.agree",
        "google.link",
        "signup.verification_resent",
        "login",
        "logout",
        "password.change",
        "password.reset_requested",
        "password.reset",
        "session.revoke",
        # admin: accounts
        "user.create",
        "user.approve",
        "user.reject",
        "user.suspend",
        "user.reinstate",
        "user.role",
        "user.update",
        "user.password_reset",
        "user.google_unlink",
        "user.litellm_key",
        "user.delete",
        "user.models",
        "user.model_picks_reset",
        "credits.set",
        "user.export",
        "audit.export",
        "alert.acknowledge",
        # admin: keys, settings, policy, branding
        "key.create",
        "key.revoke",
        "settings.update",
        "governance.update",
        "branding.logo",
        "branding.logo.clear",
        "legal.publish",
        "legal.withdraw",
        "announcement.create",
        "announcement.update",
        "announcement.delete",
        "pipeline.approve",
        "connector.catalog.save",
        "connector.catalog.delete",
        "pipeline.reject",
        "issue.update",
        "issue.snapshot_view",
        # skills
        "skill.import",
        "skill.approve",
        "skill.reject",
        # storage
        "storage.reclaim",
        "storage.reclaim.manual",
        # chat policy
        "filter.blocked",
        "pii.masked",
        "privacy.none",
        "privacy.decision_required",
        "privacy.internal_strict_local",
        "privacy.internal_data_requires_strict_local",
        "privacy.strict_local",
        "privacy.route_strict_local",
        "privacy.mask_external",
        "privacy.send_raw_external",
        "privacy.mask_tool_output",
        "privacy.strict_tool_output",
        # a model call LiteLLM's fallback answered (`services/fallback_watch`)
        "model.fallback",
        # a person deleting their own content (`deletion`)
        "conversation.delete",
        "conversation.bulk_delete",
        "project.delete",
        "project.bulk_delete",
        "file.delete",
        "knowledge.delete",
        "artifact.delete",
        "artifact.bulk_delete",
        "memory.delete",
        "agent.delete",
        "agent.bulk_delete",
        "skill.delete",
        "skill.bulk_delete",
        "design.delete",
        "design.bulk_delete",
        "template.delete",
        "pipeline.delete",
    }
)

#: Admin and system records: account administration, settings and policy, reviews, storage, and
#: security events. Every other code is a person's own activity (`category_of`).
SYSTEM_PREFIXES: tuple[str, ...] = (
    "user.",
    "credits.",
    "settings.",
    "governance.",
    "branding.",
    "legal.",
    "announcement.",
    "pipeline.approve",
    "pipeline.reject",
    "connector.",
    "issue.",
    "skill.approve",
    "skill.reject",
    "storage.",
    "audit.",
    "alert.",
    "token.",
    "model.fallback",
)
#: `login` rows whose detail marks a refused or suspicious sign-in
SYSTEM_LOGIN_DETAILS: tuple[str, ...] = ("failed", "locked", "suspended", "refresh_reuse")
#: automatic per-turn records; real, but not what an administrator reads the trail for
ROUTINE_PREFIXES: tuple[str, ...] = (
    "routing.",
    "privacy.none",
    "privacy.strict_local",
    "privacy.route_strict_local",
    "privacy.internal_strict_local",
    "privacy.mask_tool_output",
    "privacy.strict_tool_output",
    "pii.masked",
    "model.fallback",
)


def category_of(action: str, detail: str = "") -> str:
    """`system` for admin and security records, else `user`; one definition for list and filter."""
    if action == "login" and detail in SYSTEM_LOGIN_DETAILS:
        return "system"
    return "system" if action.startswith(SYSTEM_PREFIXES) else "user"


def is_routine(action: str) -> bool:
    return action.startswith(ROUTINE_PREFIXES)


#: a bulk delete this large (or of everything) is flagged `warn`
BULK_WARN = 50
#: ids kept per deletion event; the counts carry the rest
_MAX_IDS = 50

#: count key → Korean noun for the detail line, in display order
_COUNT_WORDS = (
    ("sessions", "대화"),
    ("messages", "메시지"),
    ("artifacts", "아티팩트"),
    ("projects", "프로젝트"),
    ("files", "파일"),
    ("memories", "메모리"),
    ("agents", "에이전트"),
    ("skills", "스킬"),
    ("designs", "테마"),
    ("templates", "템플릿"),
    ("pipelines", "진행 과정"),
)

#: secret placeholder, set or not
MASK = "••••"
_SECRET = re.compile(r"(key|password|secret|token)", re.IGNORECASE)
_MAX_TEXT = 160
_MAX_ITEMS = 20


def is_secret(field: str) -> bool:
    return bool(_SECRET.search(field))


def clip(value: Any) -> Any:
    """`value` made small and JSON-safe."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [clip(v) for v in items[:_MAX_ITEMS]]
        if len(items) > _MAX_ITEMS:
            out.append(f"…(+{len(items) - _MAX_ITEMS})")
        return out
    if hasattr(value, "value") and not isinstance(value, dict):
        value = value.value
    text = str(value)
    return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "…"


def masked(value: Any) -> str:
    return MASK if value not in (None, "", [], False) else ""


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    """`{field: [old, new]}` for changed fields; secrets masked, resubmitted ones count."""
    out: dict[str, list[Any]] = {}
    for field, new in after.items():
        old = before.get(field)
        if is_secret(field):
            if new is None:
                continue
            out[field] = [masked(old), masked(new)]
            continue
        if _same(old, new):
            continue
        out[field] = [clip(old), clip(new)]
    return out


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return list(a) == list(b)
    # cleared and unset look the same
    if a in (None, "") and b in (None, ""):
        return True
    return a == b


def deletion(
    user: User,
    request: Request | None,
    *,
    action: str,
    ids: list[str],
    counts: dict[str, int],
    everything: bool = False,
    note: str = "",
    extra: dict[str, Any] | None = None,
) -> AuditEvent:
    """One event for one delete request by its owner: counts and ids, never content."""
    words = [f"{noun} {counts[key]:,}개" for key, noun in _COUNT_WORDS if key in counts]
    detail = " · ".join((["전체 삭제"] if everything else []) + words + ([note] if note else []))
    meta: dict[str, Any] = {**counts, **(extra or {})}
    if everything:
        meta["all"] = True
    meta["ids"] = ids[:_MAX_IDS]
    if len(ids) > _MAX_IDS:
        meta["idsOmitted"] = len(ids) - _MAX_IDS
    bulk = action.endswith(".bulk_delete")
    return AuditEvent(
        actor_id=user.id,
        action=action,
        target=user.email,
        detail=detail,
        event_metadata=meta,
        ip=client_ip(request) if request is not None else "",
        user_agent=request.headers.get("User-Agent", "")[:400] if request is not None else "",
        severity="warn" if bulk and (everything or len(ids) >= BULK_WARN) else "info",
    )
