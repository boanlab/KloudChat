"""The last pass over a finished report."""

from __future__ import annotations

import json
import re

from app.core import logs
from app.services import (
    block_fences,
    doc_formats,
    hangul,
    internal_words,
    key_figures,
    placeholders,
    richtext,
    units,
    weekdays,
)
from app.services.report.captions import caption_figures_and_tables
from app.services.report.common import log
from app.services.report.echo import enforce_sentence_counts, trim_leading_conclusion
from app.services.report.gaps import fill_undecided_cells
from app.services.report.genres import _REFERENCE_HEADING
from app.services.report.markup import (
    _JSON_PROSE_FENCE,
    _LONE_LANGUAGE,
    drop_cut_rows,
    drop_empty_columns,
    drop_prompt_talk,
    drop_repeated_tables,
    drop_writer_notes,
    mend_kpi_fences,
    unfence_pictures,
)
from app.services.report.numbers import (
    fix_pnl_tables,
    fix_table_formulas,
    fix_table_magnitudes,
    relabel_unit_columns,
)
from app.services.report.references import (
    collapse_repeated_citations,
    drop_unbacked_citations,
    fill_reference_list,
    reference_list_only,
    tidy_references,
)
from app.services.report.review import restore_choices


def normalize_document(
    sections: list[dict], *, settled: list | None = None, sources: list[dict] | None = None,
    request: str = "", context: str = "",
) -> list[dict]:
    """Deterministic report mends in fixed order; idempotent."""
    out = []
    for sec in sections:
        mended, slips = hangul.repair_mixed_script(str(sec.get("content") or ""), context[:20000])
        # tables as list items restored before caption numbering
        mended = doc_formats.tables_out_of_items(mended)
        if slips:
            log.info("mended mixed-script words in %r: %s", logs.safe(sec.get("heading")), logs.safe(slips[:5]))
        out.append({**sec, "content": mended})
    out = relabel_unit_columns(out)
    try:
        out = restore_choices(out, context)
    except Exception:  # noqa: BLE001 — the questions stay as written
        log.exception("restoring choices failed")
    try:
        out = fix_pnl_tables(drop_repeated_tables(fill_undecided_cells(
            fix_table_magnitudes(final_tidy(out, settled)))))
    except Exception:  # noqa: BLE001 — a mend that fails leaves the text as it was
        log.exception("final tidy failed; the sections are kept as written")
    out = caption_figures_and_tables(out)
    # calendar weekdays override the writer's
    out = [{**sec, "content": weekdays.fix_weekdays(
        str(sec.get("content") or ""), context=f"{request}\n{context}")[0]} for sec in out]
    # a date's flag on the person's weekday said once over the document
    out = weekdays.flag_once(out)[0]
    out = [
        sec if _REFERENCE_HEADING.search(str(sec.get("heading") or ""))
        else {**sec, "content": collapse_repeated_citations(str(sec.get("content") or ""))}
        for sec in out
    ]
    return fill_reference_list(
        drop_unbacked_citations(
            reference_list_only(
                tidy_references(enforce_sentence_counts(trim_leading_conclusion(out), request))
            ),
            sources,
        ),
        context,
    )


def final_tidy(sections: list[dict], settled: list | None = None) -> list[dict]:
    """Deterministic mends rerun after rewriting passes."""
    tidied = []
    for sec in sections:
        body = internal_words.strip_tool_calls(str(sec.get("content") or ""))
        body = _JSON_PROSE_FENCE.sub(
            lambda m: unwrap_json_prose(m.group(1)) if unwrap_json_prose(m.group(1)) != m.group(1)
            else m.group(0), body)
        if body.lstrip().startswith("{"):
            # body wrapped as JSON, closed or truncated
            body = re.sub(r'\n?\s{0,200}"\s{0,200}\}\s{0,200}\}?\s{0,200}$', "", unwrap_json_prose(body).replace(
                '\\n', "\n"))
        if not _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            body = unfence_pictures(_LONE_LANGUAGE.sub(r"```\1", mend_kpi_fences(body)))
            body = placeholders.drop_beside_values(
                richtext.unquote_tables(drop_empty_columns(body)))
            # 「<br>」 as 「 · 」
            body = "\n".join(
                re.sub(r"\s{0,32}<\s{0,8}br\s{0,8}/?\s{0,8}>\s{0,32}", " · " if line.lstrip().startswith("|") else " ",
                       line, flags=re.I)
                for line in body.split("\n")
            )
            # 「[[5]]」/「[]」 from a citation pass
            body = re.sub(r"\[\[(\d{1,3})\]\](?!\()", r"[\1]", body)
            body = re.sub(r"\s?\[\](?!\()", "", body)
            body = internal_words.scrub(drop_prompt_talk(drop_cut_rows(drop_writer_notes(body))))
            # work notes a rewrite brought back; a section never emptied here
            noted = internal_words.strip_work_notes(body, document=True)
            body = noted if noted.strip() else body
            # settled figures restored in formulas before recomputing
            body = key_figures.mend_operands(body, settled or [])
            body = units.settle_corrections(
                fix_table_formulas(units.fix_written_sums(units.fix_written_arithmetic(body))))
        tidied.append({**sec, "content": body})
    return tidied


_PROSE_KEYS = ("content", "body", "text", "본문", "내용")


def _prose_in(data, depth: int = 0) -> list[str]:
    """Prose fields of a nested JSON answer."""
    if depth > 3:
        return []
    if isinstance(data, dict):
        for key in _PROSE_KEYS:
            if isinstance(data.get(key), str) and data[key].strip():
                return [data[key]]
        return [p for v in data.values() for p in _prose_in(v, depth + 1)]
    if isinstance(data, list):
        return [p for v in data for p in _prose_in(v, depth + 1)]
    return []


#: a key left with no value (「"figures":」 before 「}」) and a comma before a close
_DANGLING_KEY = re.compile(r',?[ \t\n]{0,200}"[^"\n]{1,40}"[ \t]{0,8}:[ \t\n]{0,200}(?=[}\]])')
_TRAILING_COMMA = re.compile(r",[ \t\n]{0,200}(?=[}\]])")


def _json_table(table: dict) -> str:
    """A written-out table (「headers」 and 「rows」) as a Markdown table under its caption."""
    headers = [str(h).replace("|", "/") for h in table.get("headers") or []]
    rows = [r for r in table.get("rows") or [] if isinstance(r, list)]
    if not headers or not rows:
        return ""
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in r) + " |"
              for r in rows]
    caption = str(table.get("caption") or "").strip()
    return "\n".join([caption, "", *lines] if caption else lines)


def _sections_answer(text: str) -> str | None:
    """A section written as a JSON list or object (「[{"section": …, "body": …, "tables": …}]」)
    as Markdown: bodies, then tables; a key left without a value or a trailing comma mended
    first. None when it is no such answer."""
    if (text[:1], text[-1:]) not in (("[", "]"), ("{", "}")):
        return None
    data = None
    for attempt in (text, _TRAILING_COMMA.sub("", _DANGLING_KEY.sub("", text))):
        try:
            data = json.loads(attempt, strict=False)
            break
        except (json.JSONDecodeError, ValueError):
            continue
    # an object only when it carries tables; other objects are unwrapped below
    items = data if isinstance(data, list) else [data] if (
        isinstance(data, dict) and isinstance(data.get("tables"), list)) else None
    if not items or not all(isinstance(item, dict) for item in items):
        return None
    parts: list[str] = []
    for item in items:
        parts += _prose_in({k: v for k, v in item.items() if k != "tables"})[:1]
        for table in item.get("tables") or []:
            if isinstance(table, dict) and (drawn := _json_table(table)):
                parts.append(drawn)
    return "\n\n".join(parts) if parts else None


def unwrap_json_prose(text: str) -> str:
    """Body wrapped as one-key JSON unwrapped, or a JSON list of sections as Markdown; else
    unchanged."""
    stripped = (text or "").strip()
    listed = re.fullmatch(r"```(?:json)?[ \t]{0,8}\n?(.{0,200000}?)\n?[ \t]{0,8}```", stripped, re.S)
    if (answer := _sections_answer((listed.group(1) if listed else stripped).strip())) \
            is not None:
        return answer
    fence = re.fullmatch(r"```(?:json)?\s{0,64}(\{.{0,200000}\})\s{0,64}```", stripped, re.S)
    if fence:
        stripped = fence.group(1)
    if stripped.startswith("{") and not stripped.endswith("}"):
        # truncated: the one opened string is the body
        opened = re.match(
            r'\{\s*(?:"[^"\n]{1,40}"\s*:\s*\{\s*)?'
            r'(?:"[^"\n]{1,40}"\s*:\s*(?:-?\d{1,6}|"[^"\n]{0,120}")\s*,\s*){0,4}'
            r'"[^"\n]{1,40}"\s*:\s*"', stripped)
        if not opened:
            return text
        body = stripped[opened.end():]
        try:
            return json.loads(f'"{body}"', strict=False)
        except json.JSONDecodeError:
            end = body.rfind('"')
            cut = body[:end] if end > 0 and re.fullmatch(r'"\s*,?\s*', body[end:]) else body
            return cut.replace('\\n', "\n").replace('\\"', '"').replace("\\t", " ")
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return text
    try:
        # strict=False: raw newlines in strings
        data = json.loads(stripped, strict=False)
    except (json.JSONDecodeError, ValueError):
        return text
    if isinstance(data, dict):
        # content/body fields at any depth, sections in order
        prose = _prose_in(data)
        if prose:
            return "\n\n".join(prose)
        values = [v for v in data.values() if isinstance(v, str) and v.strip()]
        if len(values) == 1 and len(data) <= 2:
            return values[0]
        if values and all(isinstance(v, str) for v in data.values()):
            return "\n\n".join(values)
    return text


def word_count(sections: list[dict]) -> int:
    return sum(len((s.get("content") or "").split()) for s in sections)


def to_markdown(title: str, sections: list[dict]) -> str:
    """The document as a Markdown file; the app's block fences (callout, kpi, chart …), which a
    Markdown viewer shows as they stand, written as plain Markdown."""
    parts = [f"# {title}"]
    for section in sections:
        # untitled lone 「본문」 (공문·안내문): no empty 「## 」
        head = f"## {section['heading']}\n\n" if str(section.get("heading") or "").strip() else ""
        parts.append(f"\n{head}{block_fences.plain(section.get('content') or '')}")
    return "\n".join(parts).strip() + "\n"
