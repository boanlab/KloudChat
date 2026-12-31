"""The writer: plan, then sections."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from app.services import grounding, imagegen, pictures, report_checks, settings_store
from app.services.context import instruction_part, pasted_material
from app.services.report.common import log
from app.services.report.echo import _KPI_FENCE

_TABLE = re.compile(r"(?m)^\|.+\|\s*\n\|[\s:|-]+\|\s*\n(?:^\|.+\|\s*\n?)+")
_RESULTS_HEADING = re.compile(r"결과|측정|데이터|분석")


def _carry_table(request: str, headings: list[str], drafted: dict[str, str]) -> dict[str, str]:
    """Request's data table added to the results section if the draft dropped it."""
    found = _TABLE.search(request)
    if not found or not drafted:
        return drafted
    if any(_TABLE.search(text) for text in drafted.values()):
        return drafted
    target = next((h for h in headings if _RESULTS_HEADING.search(h) and h in drafted), None)
    if target is None:
        return drafted
    table = found.group(0).strip()
    drafted[target] = f"측정 데이터는 다음과 같습니다.\n\n{table}\n\n{drafted[target]}"
    return drafted


def _split_draft(draft: str, headings: list[str]) -> dict[str, str]:
    """Draft split into sections on loose `## ` matches."""

    def key(text: str) -> str:
        text = re.sub(r"^[\d.\s]+", "", text.strip())
        return re.sub(r"[\s:：.]+", "", text).lower()

    wanted = {key(h): h for h in headings}
    found: dict[str, list[str]] = {}
    current: str | None = None
    for line in draft.splitlines():
        m = re.match(r"^\s*#{1,3}\s+(.+?)\s*$", line)
        if m:
            k = key(m.group(1))
            if k in wanted:
                current = wanted[k]
                found[current] = []
                continue
            # stray sub-heading kept as bold text
            if current is not None:
                found[current].append(f"**{m.group(1).strip()}**")
                continue
        if current is not None:
            found[current].append(line)
    return {h: "\n".join(lines).strip() for h, lines in found.items() if "\n".join(lines).strip()}


_subject_missing = grounding.subject_missing


async def _draw(figure: dict, image_model: dict | None, api_key: str) -> dict | None:
    """Stored figure as a `data:` URI, or `None`; never raises."""
    if not image_model:
        return None
    base, _ = await settings_store.litellm_config()
    try:
        made = await imagegen.generate(
            base_url=base,
            api_key=api_key,
            model=str(image_model.get("id") or ""),
            prompt=imagegen.compose_prompt(str(figure.get("prompt") or ""), aspect="4:3", style=""),
            aspect="4:3",
        )
    except Exception as exc:  # noqa: BLE001 — a missing figure is not a failed report
        log.warning("figure could not be drawn: %s", exc)
        return None
    return {
        "src": pictures.encode(made.mime, made.data),
        "caption": str(figure.get("caption") or ""),
        "width": made.width,
        "height": made.height,
        # popped into the turn's usage
        "_in": made.input_tokens,
        "_out": made.output_tokens,
    }


_FIGURE_FENCE = re.compile(r"^```(?:kpi|chart)\b.*?^```\s*$", re.S | re.M)


def _grounded_figures(text: str, grounded: bool) -> str:
    """Figure blocks dropped when there is no material; prose kept."""
    if not grounded:
        return _FIGURE_FENCE.sub("", text).strip()
    return re.sub(r"\n{3,}", "\n\n", _KPI_FENCE.sub(_kpi_or_nothing, text)).strip()
_UNDETERMINED = re.compile(r"미정|확인 필요|해당 없음|N/A|TBD|\?|\[[가-힣]", re.I)


def _kpi_or_nothing(match: re.Match[str]) -> str:
    """kpi block dropped if any value is a placeholder."""
    body = match.group(0).strip("`").split("\n", 1)[1] if "\n" in match.group(0) else ""
    lines = [
        line for line in body.split("\n") if line.strip() and not line.strip().startswith("```")
    ]
    if any(
        _UNDETERMINED.search(line.split("|")[0]) or not re.search(r"\d", line.split("|")[0])
        for line in lines
    ):
        return ""
    # thousands separators for tiles
    return re.sub(r"(?m)^([^|\n]{0,80}?)(?<![\d.,])(\d{5,15})(?![\d.,])",
                  lambda m: f"{m.group(1)}{int(m.group(2)):,}", match.group(0))


def _pasted_without_marker(request: str) -> str:
    """Unmarked pasted material (120+ chars) after the first paragraph, with the 「덧붙인
    조건」 block that follows it, or `""`; that block alone (card answers, the server's rules) is
    none."""
    asked, marker, conditions = (request or "").partition("\n\n덧붙인 조건:")
    head, _, rest = asked.strip().partition("\n\n")
    rest = rest.strip()
    return rest + (marker + conditions).rstrip() if head and len(rest) >= 120 else ""


def _request_material(request: str) -> str:
    """Request's own material: pasted block, memo, or price lines."""
    if pasted := pasted_material(request):
        return pasted
    if memo := _pasted_without_marker(request):
        return f"# 요청에 붙여 넣은 자료\n{memo}"
    lines = [line.strip() for line in (request or "").splitlines()
             if report_checks.common.price_line(line)]
    if not lines:
        # inline amount sentences as material, else nothing to read
        sentences = re.split(r"(?<=[.!?。])\s+|\n+", instruction_part(request or ""))
        lines = [t.strip() for t in sentences if _WON.search(t)]
        if sum(len(_WON.findall(t)) for t in lines) < 2:
            lines = []
    return "# 요청에 적은 자료\n" + "\n".join(lines) if lines else ""


_WON = re.compile(r"\d[\d,]{0,15}(?:\.\d{1,4})?\s{0,2}(?:[조억천만]\s{0,2}){0,4}"
                  r"(?:\d[\d,]{0,15}\s{0,2}(?:[천만]\s{0,2}){1,2})?원")


def _source_text(row: dict[str, Any]) -> str:
    """Search source words, for value tracing."""
    return " ".join(str(row.get(k) or "") for k in ("title", "snippet", "quote", "content", "text", "excerpt"))


async def write(
    *,
    request: str,
    model: str,
    api_key: str,
    trusted_context: list[str] | None = None,
    untrusted_context: list[str] | None = None,
    #: admin-named planner; empty uses `model`
    outline_model: str = "",
    #: approved 목차: absent plans and stops, present writes exactly it
    approved_plan: dict[str, Any] | None = None,
    #: False after 있는 자료로 진행, to avoid ask loops
    may_ask: bool = True,
    #: `None` on planning; `[]` means 그림 없이
    figures_plan: list[dict] | None = None,
    #: empty disables figure proposal
    image_model: dict | None = None,
    #: self-hosted image model: the report draws its own pictures (`illustrations`), no card
    auto_image_model: dict | None = None,
    web_search: bool = True,
    project_sources: list[dict[str, Any]] | None = None,
    #: session 서식; may fix format and genre
    template_id: str | None = None,
    #: agent's `doc_formats` id when the 서식 fixes none
    format_id: str | None = None,
    #: the Word form's chapters (`form_files.outline`): the fixed 목차
    form_outline: list[str] | None = None,
    design_tokens: dict[str, str] | None = None,
    #: agent's 진행 과정 설정, over its 서식's
    process: dict[str, Any] | None = None,
    #: attached check skills; None reads the 서식's own
    check_keys: tuple[str, ...] | None = None,
    check_options: dict[str, Any] | None = None,
    #: server runs for a person's check skills (`skill_specs`)
    skill_specs: dict[str, Any] | None = None,
    #: one record per stage, run or not
    trace: list[dict[str, Any]] | None = None,
    #: router settlement: given, `report-save` stores the document
    turn: dict[str, Any] | None = None,
    session_id: str = "",
    #: keeps the bundle per stage for reruns
    recorder: Any = None,
    #: receives the built work bundle
    bundle_out: list | None = None,
    #: composed run: earlier text (never a figure source), code output (a source)
    derived_context: list[str] | None = None,
    tool_outputs: list[str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Streams `step`, `section` and a final `usage` event; caller owns persistence."""
    from app.pipeline import registry, report_stages
    from app.pipeline.runner import Runner
    from app.pipeline.stage import Context

    bundle = report_stages.bundle_for(
        request=request, model=model, api_key=api_key, trusted_context=trusted_context,
        untrusted_context=untrusted_context, outline_model=outline_model,
        approved_plan=approved_plan, may_ask=may_ask, figures_plan=figures_plan,
        image_model=image_model, auto_image_model=auto_image_model, web_search=web_search,
        project_sources=project_sources, template_id=template_id, format_id=format_id,
        form_outline=list(form_outline or []), design_tokens=design_tokens,
        check_keys=check_keys, turn=dict(turn or {}), session_id=session_id,
        derived=list(derived_context or []), tool_outputs=list(tool_outputs or []),
        check_options=dict(check_options or {}), skill_specs=dict(skill_specs or {}),
        process=dict(process) if process else None,
    )
    pipe = registry.for_report(bundle.spec.format_id)
    flow = "plan" if approved_plan is None else "write"
    if bundle_out is not None:
        bundle_out.append((bundle, pipe.name, flow))
    runner = Runner(pipe.stages(flow), name=f"{pipe.name}.{flow}", recorder=recorder)
    if recorder is not None:
        recorder.pipeline, recorder.flow = pipe.name, flow
        recorder.begin(bundle)
    try:
        async for event in runner.run(bundle, Context(options=dict(pipe.options))):
            yield event
    finally:
        if trace is not None:
            trace.extend(bundle.records)
