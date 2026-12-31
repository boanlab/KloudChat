"""Running summary of a long conversation."""

from __future__ import annotations

from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.chat import ChatSession, Message
from app.routers.sessions.model_choice import _enrichment_model
from app.services import conversation_summary
from app.services.credits import charge_for_tokens

#: share of the history budget the excerpts of cut pastes may take (`carried_pastes`)
_CARRIED_SHARE = 0.25


def _memory_text(summary: dict | None) -> str | None:
    """The cached running memory as one text — pinned items and summary — for the privacy
    scan; None when there is none."""
    cached = summary or {}
    parts = [*conversation_summary.pinned_lines(cached.get("pinned")),
             str(cached.get("text") or "")]
    text = "\n".join(part for part in parts if part.strip())
    return text or None


def _summary_anchor(summary: dict | None, history: list[Message]) -> int | None:
    """Where the kept part of the conversation started on the last cut: just after the last
    message the cached summary covers; None when there is no usable cache."""
    cached = summary or {}
    through = str(cached.get("through") or "")
    if not through or not str(cached.get("text") or "").strip():
        return None
    return next((i + 1 for i, row in enumerate(history) if row.id == through), None)


async def _conversation_summary(
    db: AsyncSession,
    session: ChatSession,
    *,
    rows: list[Message],
    turns: list[dict],
    writer: dict,
    api_key: str,
    strict_local: bool,
    disable_fallbacks: bool,
    masker,
    mask_at_rest: bool,
    redact_logging: bool,
    language: str = "ko",
) -> tuple[str | None, list[str], int]:
    """`(summary, pinned lines, credits)` for rows past the window, cached on the session;
    summary `None` on failure. Whatever comes from the cache passes today's `masker`."""
    if not rows or len(rows) != len(turns):
        return None, [], 0
    cached = dict(session.summary or {})
    through = str(cached.get("through") or "")
    previous = str(cached.get("text") or "") or None
    pinned = [item for item in cached.get("pinned") or [] if isinstance(item, dict)]

    def masked(lines: list[str]) -> list[str]:
        # cache may predate policy; apply current masking
        return [masker(line)[0] for line in lines] if masker else lines

    if previous and through == rows[-1].id:
        return (
            masker(previous)[0] if masker else previous,
            masked(conversation_summary.pinned_lines(pinned)),
            0,
        )
    covered = next((i for i, row in enumerate(rows) if row.id == through), None)
    if previous is None or covered is None:
        # nothing usable, or its anchor was edited away: restart the memory
        previous, fresh, pinned = None, turns, []
    else:
        fresh = turns[covered + 1 :]
    enrichment = await _enrichment_model(
        writer, strict_local=strict_local, disable_fallbacks=disable_fallbacks
    )
    memory, usage = await conversation_summary.summarize(
        enrichment["id"],
        previous,
        fresh,
        api_key,
        pinned=pinned,
        language=language,
        masker=masker,
        strict_local=strict_local,
        disable_fallbacks=disable_fallbacks,
        redact_logging=redact_logging,
    )
    credits = charge_for_tokens(enrichment, usage["inputTokens"], usage["outputTokens"])
    if memory is None:
        # the pinned items still hold for the turns they came from
        return None, masked(conversation_summary.pinned_lines(pinned)), credits
    at_rest = mask_at_rest and masker is not None
    session.summary = {
        "through": rows[-1].id,
        "text": masker(memory.summary)[0] if at_rest else memory.summary,
        "turns": len(rows),
        "pinned": [
            {"label": masker(item["label"])[0], "value": masker(item["value"])[0]}
            if at_rest else item
            for item in memory.pinned
        ],
    }
    db.add(session)
    await db.commit()
    # kept items written under an earlier policy reach the prompt under today's masker
    return memory.summary, masked(conversation_summary.pinned_lines(memory.pinned)), credits
