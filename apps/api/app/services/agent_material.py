"""Whose files an agent answers from.

An agent's files stay its owner's: another person never lists or downloads them. An owner who
turns on `Agent.share_knowledge` lets people the agent is shared with be answered from them, on
the shared agent itself and on copies of it, for as long as it stays shared.
"""

from __future__ import annotations

from sqlalchemy import and_, false, or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.workspace import Agent, StoredFile, Visibility


def lends(agent: Agent | None) -> bool:
    """Whether others are answered from this agent's files now."""
    return bool(agent is not None and agent.share_knowledge
                and agent.visibility is Visibility.org)


async def sources(db: AsyncSession, user_id: str, agent: Agent | None) -> list[Agent]:
    """The agents whose files a turn of `user_id` on `agent` may search: their own, and one
    lent to them."""
    if agent is None:
        return []
    found = [agent] if agent.owner_id == user_id or lends(agent) else []
    if agent.origin_id and agent.owner_id == user_id:
        origin = await db.get(Agent, agent.origin_id)
        if lends(origin):
            found.append(origin)
    return found


def files_of(agents: list[Agent]):
    """SQL condition: the material files of these agents, each its owner's."""
    if not agents:
        return false()
    return and_(col(StoredFile.role).is_(None), or_(*(
        and_(StoredFile.agent_id == a.id, StoredFile.user_id == a.owner_id) for a in agents)))


async def present(db: AsyncSession, agents: list[Agent]) -> bool:
    """Whether any of them has readable material."""
    if not agents:
        return False
    return (await db.exec(select(StoredFile.id).where(
        files_of(agents), col(StoredFile.text) != "").limit(1))).first() is not None
