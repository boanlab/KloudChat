"""Saved model choices the catalogue no longer serves, and their reset to the admin's defaults.

An empty choice follows the default in force, so a reset clears instead of writing a model id.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func
from sqlmodel import col, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.chat import ChatSession
from app.models.user import User
from app.models.workspace import Agent

#: stored spellings of `Preferences.model_by_kind` and `strict_image_model`
_BY_KIND = ("model_by_kind", "modelByKind")
_STRICT_IMAGE = ("strict_image_model", "strictImageModel")


class Served:
    """What the catalogue offers, per surface."""

    def __init__(self, models: Iterable[dict[str, Any]]) -> None:
        models = list(models)
        self.ids = {m["id"] for m in models}
        self.pairs = {(kind, m["id"]) for m in models for kind in m.get("kinds") or []}
        self.strict_images = {m["id"] for m in models
                              if m.get("strictLocal") and "image" in (m.get("kinds") or [])}


@dataclass
class Row:
    users: int = 0
    conversations: int = 0
    agents: int = 0


@dataclass
class Report:
    #: per unserved model id
    models: dict[str, Row] = field(default_factory=lambda: defaultdict(Row))
    #: accounts with an unserved choice
    users: int = 0
    #: accounts with any choice of their own
    choosing: int = 0
    #: accounts whose whole allowlist is gone: they can use no model
    locked_out: int = 0

    def total(self, name: str) -> int:
        return sum(getattr(row, name) for row in self.models.values())

    def wire(self) -> dict[str, Any]:
        return {
            "models": [{"id": model_id, "users": row.users, "conversations": row.conversations,
                        "agents": row.agents}
                       for model_id, row in sorted(self.models.items())],
            "users": self.users,
            "conversations": self.total("conversations"),
            "agents": self.total("agents"),
            "choosing": self.choosing,
            "lockedOut": self.locked_out,
        }


def _picks(prefs: dict[str, Any]) -> dict[str, str]:
    for key in _BY_KIND:
        if isinstance(prefs.get(key), dict):
            return {k: v for k, v in prefs[key].items() if isinstance(v, str) and v}
    return {}


def _strict_image(prefs: dict[str, Any]) -> str:
    return next((prefs[k] for k in _STRICT_IMAGE if isinstance(prefs.get(k), str) and prefs[k]), "")


def gone(prefs: dict[str, Any], served: Served) -> set[str]:
    """Unserved model ids among one account's choices."""
    out = {model for kind, model in _picks(prefs).items() if (kind, model) not in served.pairs}
    strict = _strict_image(prefs)
    if strict and strict not in served.strict_images:
        out.add(strict)
    return out


def cleared(prefs: dict[str, Any], served: Served, *, everything: bool) -> dict[str, Any]:
    """`prefs` without the unserved choices, or without any (`everything`)."""
    keep = {} if everything else {
        kind: model for kind, model in _picks(prefs).items() if (kind, model) in served.pairs}
    strict = _strict_image(prefs)
    out = {k: v for k, v in prefs.items() if k not in (*_BY_KIND, *_STRICT_IMAGE)}
    if keep:
        out["model_by_kind"] = keep
    if strict and not everything and strict in served.strict_images:
        out["strict_image_model"] = strict
    return out


async def _unserved_conversations(db: AsyncSession, served: Served) -> list[tuple[Any, str, int]]:
    """(kind, model, count) of conversations."""
    rows = (await db.exec(
        select(ChatSession.kind, ChatSession.model, func.count())
        .where(ChatSession.model != "")
        .group_by(ChatSession.kind, ChatSession.model)
    )).all()
    return [(kind, model, n) for kind, model, n in rows
            if (getattr(kind, "value", kind), model) not in served.pairs]


async def _unserved_agents(db: AsyncSession, served: Served) -> list[tuple[str, int]]:
    """(model, count) of agents."""
    rows = (await db.exec(
        select(Agent.model, func.count())
        .where(Agent.model != "")
        .group_by(Agent.model)
    )).all()
    return [(model, n) for model, n in rows if model not in served.ids]


async def report(db: AsyncSession, models: Iterable[dict[str, Any]]) -> Report:
    served = Served(models)
    out = Report()
    for prefs, allowed in (await db.exec(select(User.preferences, User.allowed_models))).all():
        prefs = prefs or {}
        out.choosing += bool(_picks(prefs) or _strict_image(prefs))
        missing = gone(prefs, served)
        out.users += bool(missing)
        for model in missing:
            out.models[model].users += 1
        out.locked_out += bool(allowed) and not served.ids.intersection(allowed)
    for _kind, model, n in await _unserved_conversations(db, served):
        out.models[model].conversations += n
    for model, n in await _unserved_agents(db, served):
        out.models[model].agents += n
    return out


async def reset(
    db: AsyncSession, models: Iterable[dict[str, Any]], *, everything: bool
) -> dict[str, int]:
    """Clears unserved choices of accounts, conversations and agents; `everything` also clears
    accounts' served choices. The caller commits."""
    served = Served(models)
    ids = [
        user_id for user_id, prefs in (await db.exec(select(User.id, User.preferences))).all()
        if gone(prefs or {}, served)
        or (everything and (_picks(prefs or {}) or _strict_image(prefs or {})))
    ]
    # locked and re-read: a choice saved meanwhile is judged as it now stands
    for start in range(0, len(ids), 500):
        users = (await db.exec(
            select(User).where(col(User.id).in_(ids[start:start + 500]))
            .order_by(User.id).with_for_update().execution_options(populate_existing=True)
        )).all()
        for user in users:
            user.preferences = cleared(user.preferences or {}, served, everything=everything)
            db.add(user)
        await db.flush()

    conversations = 0
    for kind, model, _n in await _unserved_conversations(db, served):
        done = await db.exec(
            update(ChatSession)
            .where(ChatSession.kind == kind, ChatSession.model == model)
            .values(model="")
            .execution_options(synchronize_session=False)
        )
        conversations += done.rowcount
    agents = 0
    for model, _n in await _unserved_agents(db, served):
        done = await db.exec(
            update(Agent).where(Agent.model == model)
            .values(model="").execution_options(synchronize_session=False)
        )
        agents += done.rowcount
    return {"users": len(ids), "conversations": conversations, "agents": agents}
