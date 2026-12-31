"""Writing one section again."""

from __future__ import annotations

import re
from typing import Any

from app.models.chat import SessionKind
from app.services import captions, doc_formats, hangul, internal_words, revised_tables
from app.services.context import build_document_messages
from app.services.report.calls import _complete
from app.services.report.facts import _facts_line, _others_line
from app.services.report.genres import _NO_REFS, _genre_rule, _shaped
from app.services.report.markup import _without_own_heading
from app.services.report.prompts import _BLOCK_SYNTAX, _SECTION_PROMPT

_SUMMARY_WORDS = ("요약", "개요", "핵심", "결론", "제언", "executive", "summary")
_COMPARE_WORDS = ("비교", "분석", "비용", "대안", "옵션", "검토", "평가", "현황", "결과", "이력")
_PLAN_WORDS = ("일정", "계획", "추진", "실행", "절차", "단계", "로드맵", "방법")
_PEOPLE_WORDS = ("이해관계자", "역할", "산출물", "목표", "담당", "체계", "조직")
_TREND_WORDS = ("추이", "추세", "변화", "월별", "연도별", "분기별", "시계열")


def _section_role(heading: str, index: int, total: int, written: str) -> tuple[str, str]:
    """`(role, block_rules)` for a section; callout and kpi are offered once per document."""
    name = heading.lower()
    has = lambda words: any(w in name for w in words)  # noqa: E731
    allowed: list[str] = []
    if has(_SUMMARY_WORDS) and index == 0:
        role = (
            "A summary for someone who will not read the report: what must be decided, what is "
            "recommended, and two reasons, in one or two paragraphs. Prose only — no tables, "
            "blocks or lists. About 200 characters."
        )
        return role, ""
    if has(_SUMMARY_WORDS) and index == total - 1:
        role = (
            "Conclusion: the one thing that remains from what came before, and what to do next, "
            "in one paragraph. No tables or blocks."
        )
        return role, ""
    if has(_TREND_WORDS):
        allowed.append("chart")
    if has(_COMPARE_WORDS):
        allowed.append("table")
    if has(_PLAN_WORDS):
        allowed.append("steps")
        allowed.append("table")
    if has(_PEOPLE_WORDS):
        allowed.append("cards")
    if not allowed:
        allowed.append("table")
    if "```callout" not in written and index >= total - 2:
        allowed.append("callout")
    seen: list[str] = []
    for one in allowed:
        if one not in seen:
            seen.append(one)
    role = ("Body section: write what this section's heading promises. Blocks only of the "
            "kinds allowed below, at most one per section.")
    rules = "\n".join(_BLOCK_SYNTAX[one] for one in seen)
    return role, "- Blocks this section may use:\n" + rules


def _refs_block(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return _NO_REFS
    # hand-typed sources: title and url only
    return "\n".join(
        f"[{s.get('ordinal', i + 1)}] {s.get('title') or s.get('url') or ''}"
        f" ({s.get('publisher') or ''})\n{s.get('quote') or ''}"
        for i, s in enumerate(sources)
    )


#: a picture inlined as data: its bytes are not words to revise
_INLINE_PICTURE = re.compile(r"!\[[^\]]{0,200}\]\(data:[^)]*\)")


async def rewrite_section(
    *,
    request: str,
    heading: str,
    sections: list[dict],
    target_id: str,
    model: str,
    api_key: str,
    note: str = "",
    sources: list[dict] | None = None,
    material: list[str] | None = None,
    #: genre rules also apply to the rewrite
    doc_format: str = "",
) -> tuple[str, dict]:
    """Rewrites one section in document context; `material` is the request's own data."""
    outline = "\n".join(f"{i + 1}. {s.get('heading') or ''}" for i, s in enumerate(sections))
    written = "\n\n".join(
        # a picture's bytes are no words of the section
        f"## {s.get('heading')}\n{_INLINE_PICTURE.sub('', s.get('content') or '')}"
        for s in sections
        if s.get("id") != target_id and (s.get("content") or "").strip()
    )
    position = next((i for i, s in enumerate(sections) if s.get("id") == target_id), 0)
    role, blocks = _section_role(heading, position, len(sections), written)
    fmt = doc_formats.BY_ID.get(doc_format)
    genre = _genre_rule(request, fmt)
    prompt = _SECTION_PROMPT.format(
        heading=heading,
        outline=outline,
        written=written[-4000:] or "(nothing yet)",
        # keeps citation numbers valid
        refs=_refs_block(sources or []),
        request=request[:1500],
        role=role,
        blocks=blocks,
        others=_others_line([str(x.get("heading") or "") for x in sections], position),
        # existing document and material numbers allowed
        facts=_facts_line(
            "\n".join(
                [request, *(material or []), *[str(s.get("content") or "") for s in sections]]
            ),
            sources or [],
        ),
        genre=genre,
    )
    prompt = _shaped(prompt, genre)
    current = str(next((s.get("content") for s in sections if s.get("id") == target_id), "")
                  or "").strip()
    if current:
        # the section's own text: what is revised, so it stays this section (not a neighbour)
        prompt += ("\n\nThis section as it stands now (revise this text; it stays about the same "
                   "subject, and other sections keep theirs):\n" + _INLINE_PICTURE.sub(
                       "", current)[:4000])
    if note.strip():
        # last and labelled, else read as the original request
        prompt += (
            f"\n\nWhy this section is being rewritten (must be applied):\n{note.strip()[:600]}\n"
            "If the reason names a form (three numbered items, one table, three sentences), write "
            "exactly that form. Add no tables or blocks the reason does not ask for, and do not "
            "redraw a table another section already has."
        )
    body, spent = await _complete(
        model,
        build_document_messages(
            SessionKind.report, prompt, request=request, untrusted_context=material,
            model=model,
        ),
        api_key,
        1200,
    )
    # same normalisation as `write`
    body = hangul.tidy_spacing(hangul.read_back(_without_own_heading(
        internal_words.strip_tool_calls(body), heading))[0])
    # a script neither Korean nor the material's (「결정이 نشده 미결된」): the run goes
    body = hangul.drop_foreign_runs(body, "\n".join([request, *(material or [])]))[0]
    target = next((s for s in sections if s.get("id") == target_id), {})
    others = [str(s.get("content") or "") for s in sections if s.get("id") != target_id]
    body = _without_borrowed_tables(body, target.get("content") or "", others, note)
    body = _keeps_its_tables(body, target.get("content") or "", note)
    if fmt is not None and fmt.lists == "gaejo":
        body = doc_formats.gaejo_markdown(doc_formats.official_notation(body))
    return body, spent


def _without_borrowed_tables(body: str, before: str, others: list[str], note: str) -> str:
    """Rewrite tables minus ones drawn elsewhere or never asked for; a dropped table's caption
    goes with it."""
    rx = revised_tables.TABLE
    if not rx.search(body):
        return body
    elsewhere = [m.group(0) for text in others for m in rx.finditer(text)]
    own = [m.group(0) for m in rx.finditer(before)]
    had_table = bool(own) or bool(re.search(r"표", note))

    def borrowed(table: str) -> bool:
        if _table_key(table) in {_table_key(t) for t in elsewhere}:
            return True
        # another part's table redrawn here, not this part's own one
        return (any(revised_tables.same_table(table, t) for t in elsewhere)
                and not any(revised_tables.same_table(table, t) for t in own))

    def keep_or_drop(m: re.Match[str]) -> str:
        if borrowed(m.group(0)) or not had_table:
            return ""
        return m.group(0)

    out = rx.sub(keep_or_drop, body)
    return re.sub(r"\n{3,}", "\n\n", revised_tables.drop_orphan_captions(out)).strip()


_DROPS_TABLE = re.compile(r"표[^.\n]{0,12}(?:빼|없애|삭제|지워|제외|말고|대신|합쳐|합치|통합|병합)")
_CAPTION = re.compile(r"^\s{0,3}\**\s{0,2}<?" + captions.TABLE + r"\s{0,2}(\d{1,3})\b[^\n]{0,120}$")


def _keeps_its_tables(body: str, before: str, note: str) -> str:
    """Tables lost in a rewrite restored after the paragraph naming them, else at the end; a
    table the rewrite redrew (indented under an item, a column added) is not lost."""
    rx = revised_tables.TABLE
    if not rx.search(before) or _DROPS_TABLE.search(note or ""):
        return body
    kept = [m.group(0) for m in rx.finditer(body)]
    blocks: list[tuple[str, str]] = []
    for m in rx.finditer(before):
        if any(_table_key(m.group(0)) == _table_key(t) or revised_tables.same_table(m.group(0), t)
               for t in kept):
            continue
        if kept and not re.search(r"표", note or ""):
            # the rewrite redrew its tables; an unlike old one was replaced, not lost
            continue
        head = before[:m.start()].rstrip("\n").split("\n")[-1] if m.start() else ""
        caption = head if _CAPTION.match(head) else ""
        blocks.append((caption.strip(), m.group(0).strip()))
    out = body.rstrip()
    for caption, table in blocks:
        number = _CAPTION.match(caption).group(1) if caption else ""
        paragraphs = out.split("\n\n")
        if caption and caption in (p.strip() for p in paragraphs):
            # caption kept, table lost
            at = [p.strip() for p in paragraphs].index(caption)
            paragraphs.insert(at + 1, table)
            out = "\n\n".join(paragraphs)
            continue
        block = f"{caption}\n\n{table}" if caption else table
        at = next((i for i, p in enumerate(paragraphs)
                   if number and re.search(rf"{captions.TABLE}\s{{0,2}}{number}(?!\d)", p)), None)
        if at is None:
            paragraphs.append(block)
        else:
            paragraphs.insert(at + 1, block)
        out = "\n\n".join(paragraphs)
    return out


def _table_key(table: str) -> str:
    """Table header row, whitespace and alignment stripped."""
    head = table.strip().split("\n", 1)[0]
    return re.sub(r"[\s:|-]+", "", head)
