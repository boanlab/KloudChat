"""Report writer stages; `app.services.report` helpers resolved at call time (test patches)."""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.core import logs
from app.core.config import settings
from app.models.chat import SessionKind
from app.pipeline import registry, runs
from app.pipeline.bundle import Bundle, Part
from app.pipeline.stage import Base, Context, Stop
from app.services import (
    action_rows,
    calc,
    chart_code,
    check_skills,
    checks,
    citations,
    coverage,
    date_rules,
    design,
    design_templates,
    diagram_render,
    diagrams,
    doc_formats,
    doc_stages,
    doc_title,
    fact_check,
    figures,
    grounding,
    hangul,
    illustrations,
    internal_words,
    item_claims,
    key_figures,
    lint,
    meeting_memo,
    meeting_tense,
    model_retry,
    output_language,
    paper_cites,
    pictures,
    placeholders,
    process_settings,
    quality_gate,
    report_checks,
    research,
    richtext,
    settings_store,
    source_conflicts,
    source_focus,
    stated_days,
    stated_meeting,
    stated_policy,
    table_charts,
    table_integrity,
    table_mend,
    units,
    usage_fields,
    value_guard,
    verify,
    weekdays,
    word_fix,
    workspace_context,
)
from app.services import deck as deck_rules
from app.services import outline as plan_rules
from app.services.context import (
    build_document_messages,
    instruction_part,
    lead_instruction,
    pasted_material,
    prompt_request,
)

log = logging.getLogger("app.services.report")

#: Beside an earlier step's product in a composed run.
DERIVED_NOTE = (
    "# 작성 메모(내부)\nThe 「앞 단계 결과」 blocks were written by an earlier step from the same "
    "files. Use them for what to cover and how to word it, but take every figure from the "
    "attached files or the 「코드 실행 결과」 blocks; a figure only an earlier step wrote is not "
    "a source — leave it out."
)

_CAUGHT = (httpx.HTTPError, KeyError, IndexError, ValueError)

#: Proposal key holding the outline pass's web findings; stored with the plan, never sent.
PLAN_RESEARCH = "research"


def section_gate() -> asyncio.Semaphore:
    """How many sections of a long report are written at once (`DOCUMENT_SECTION_CONCURRENCY`)."""
    return asyncio.Semaphore(max(1, settings.document_section_concurrency))


def public_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """The proposal as the browser sees it: without the carried findings."""
    return {k: v for k, v in plan.items() if k != PLAN_RESEARCH}


def _report():
    # late import: `report` imports this module's runner
    from app.services import report

    return report


async def _written(*args, **kwargs) -> tuple[str, dict]:
    """`report._complete` for the draft and a section, asked once more when the connection
    dropped (a section otherwise ends 「이 섹션을 쓰지 못했습니다」)."""
    return await model_retry.once_more(lambda: _report()._complete(*args, **kwargs),
                                       "report call")


async def _staged(bundle: Bundle, stage: str | None, build, max_tokens: int,
                  *, writer: str | None = None) -> tuple[str, dict]:
    """`_written` for a stage of a staged document (`doc_stages`): on the stage's upper model
    when the turn has one (its tokens kept per stage, the returned `spent` empty), else on
    `writer` (the writer unless told). `build(model)` makes the messages for the model asked."""
    req = bundle.request
    return await doc_stages.staged(
        lambda model, messages, key, tokens: _written(model, messages, key, tokens), stage,
        writer or req.model, build, req.api_key, max_tokens, bundle.usage)


def _repair_complete(bundle: Bundle):
    """`report._complete` for the repair stage's calls made with ready messages (the check
    stages' repairs): the upper model first, the caller's model when that fails."""
    async def complete(model: str, messages: list[dict], api_key: str,
                       max_tokens: int) -> tuple[str, dict]:
        return await doc_stages.staged(
            _report()._complete, "repair", model, lambda _model: messages, api_key, max_tokens,
            bundle.usage)

    return complete


def _searched(mat) -> bool:
    """Whether this turn's web search ran (its material is the search's, not an upload)."""
    return bool(mat.web_search and mat.research is not None and mat.research.searched)


def _messages(bundle: Bundle, prompt: str, model: str | None = None) -> list[dict[str, str]]:
    """Writer messages: prompt under the material; `model` = the writer, whose tier sets the
    setup (`prompt_tier`), repair calls to the writer included; none keeps the full one."""
    return build_document_messages(
        SessionKind.report,
        prompt,
        request=bundle.request.text,
        trusted_context=bundle.material.trusted_texts,
        untrusted_context=bundle.material.document,
        research_rule=bundle.material.research_rule,
        model=model,
    )


def _count(bundle: Bundle, spent: dict, *, planner: bool = False) -> None:
    if planner:
        plan_rules.count(bundle.usage, spent, planned_apart=bool(bundle.request.outline_model))
        return
    bundle.usage["inputTokens"] += spent.get("inputTokens", 0)
    bundle.usage["outputTokens"] += spent.get("outputTokens", 0)
    usage_fields.add_cached(bundle.usage, spent)


def _usage(bundle: Bundle) -> dict[str, Any]:
    return {"type": "usage", **bundle.usage}


#: one-pass report from the person's own material: one call, no hard sections, no unasked
#: assumption section, no lengthening. Self-hosted default; `1` forces it for all, `0` disables.
ONE_PASS_ENV = "REPORT_ONE_PASS"
_UNASKED_FRAME = (
    "\n- Use only the sections the request names or the document type needs. Do not add a "
    "「핵심 가정」, 「비용 계산의 전제」, 「산정 전제」, 「보고 목적과 범위」 or similar framing section "
    "unless the request asks for one: inputs and their basis go where they are used.")


def one_pass(bundle: Bundle) -> bool:
    """Whether this report is written in one pass (`ONE_PASS_ENV`): only from the person's own
    material, no web page among its sources, and by default only for a self-hosted writer."""
    import os

    from app.services import model_tier

    setting = os.environ.get(ONE_PASS_ENV)
    if setting == "0":
        return False
    if setting != "1" and bundle.request.group != model_tier.SELF_HOSTED:
        return False
    return not any(str(s.get("origin") or "") == "web" for s in bundle.material.sources or [])


def _material_text(bundle: Bundle) -> str:
    # derived material is no check source
    return "\n".join([bundle.request.text, *bundle.material.grounds])


# ── before the outline ───────────────────────────────────────────────────


class Research(Base):
    """Search before planning; asks when a web-needing document found nothing."""

    name = "research"
    kind = "io"
    reads = ("request", "spec.format_id")
    writes = ("material.research", "material.web_search", "material.web_selected")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        findings = research.Findings()
        web_search = req.web_search
        # no search: own-material docs, 경력기술서, work docs with material, unless the ask
        # names outside facts (「시장 규모(공개 자료 기준)」)
        if web_search and not report.asks_public_sources(req.text) and (
                report._own_material(req.text) or not bundle.spec.settings.search
                or report.material_complete(req.text, bundle.spec.format_id,
                                            has_files=bool(req.untrusted))):
            web_search = False
        if web_search and req.project_sources and report.uses_project_material(req.text):
            # 「프로젝트 논문 중 해당되는 것들을 인용」: the project's files are the sources
            web_search = False
        # approved outline: carry over its research pages; search again only the headings they miss
        kept = (research.from_carried(req.approved_plan.get(PLAN_RESEARCH))
                if req.approved_plan is not None and (
                    web_search or not report.uses_project_material(req.text)) else None)
        if kept is not None:
            web_search = True
            findings = kept
            headings = [h for h in map(report._heading_of,
                                       req.approved_plan.get("sections") or []) if h]
            gaps = research.uncovered(headings, kept.context)
            if gaps and await research.available():
                yield {"type": "step", "id": "sources", "label": "자료를 더 찾는 중",
                       "status": "running"}
                more = await research.run(
                    "자료를 더 찾을 부분: " + ", ".join(gaps) + "\n\n원래 요청:\n" + req.text,
                    model=req.outline_model or req.model, api_key=req.api_key,
                    scholarly=report.scholarly_document(req.text))
                findings = research.merge(
                    kept, more, most=max(3, research.MAX_SOURCES - len(kept.sources)))
                apart = bool(req.outline_model)
                bundle.usage["outlineInputTokens" if apart else "inputTokens"] += more.usage[
                    "inputTokens"]
                bundle.usage["outlineOutputTokens" if apart else "outputTokens"] += more.usage[
                    "outputTokens"]
            yield {
                "type": "step",
                "id": "sources",
                "label": f"자료 {len(findings.sources)}건",
                "status": "done",
                "detail": findings.detail,
            }
        elif web_search and await research.available():
            yield {"type": "step", "id": "sources", "label": "자료 찾는 중", "status": "running"}
            planner = req.outline_model or req.model
            findings = await research.run(req.text, model=planner, api_key=req.api_key,
                                          scholarly=report.scholarly_document(req.text),
                                          deep=bundle.spec.settings.deep_search)
            # product comparison: each product's own pages too
            findings = await research.deepen_for_products(
                req.text, findings, model=planner, api_key=req.api_key)
            apart = bool(req.outline_model)
            bundle.usage["outlineInputTokens" if apart else "inputTokens"] += findings.usage[
                "inputTokens"]
            bundle.usage["outlineOutputTokens" if apart else "outputTokens"] += findings.usage[
                "outputTokens"]
            yield {
                "type": "step",
                "id": "sources",
                "label": f"자료 {len(findings.sources)}건" if findings.sources else "참고할 자료 없음",
                "status": "done",
                "detail": findings.detail,
            }
        # copy: keep caller's list unmodified
        findings.sources = list(findings.sources)
        bundle.material.research = findings
        bundle.material.web_search = web_search
        bundle.material.web_selected = len(findings.sources)
        if (
            req.may_ask
            and req.approved_plan is None
            and web_search
            and findings.searched
            and bundle.material.web_selected == 0
            and report._from_the_web(req.text)
            and not report._carries_material(req.text)
            and not any(block.strip() for block in req.untrusted)
        ):
            # trend/literature with no results: ask instead of writing
            yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
            yield {
                "type": "needs",
                "questions": [
                    grounding.Question(
                        id="sources",
                        question=(
                            "웹 검색에서 참고할 만한 자료를 찾지 못했습니다. 참고할 자료를 "
                            "첨부하거나 잠시 뒤 다시 시도하세요. 「있는 자료로 진행」을 "
                            "선택하면 모델이 아는 내용으로 작성하고, 확인이 필요한 항목을 "
                            "표시합니다."
                        ),
                        options=[],
                    ).wire()
                ],
            }
            yield _usage(bundle)
            raise Stop("needs: no sources")


class Assemble(Base):
    """Writer material (attachments, pasted, project citations, research pages) with origins."""

    name = "material"
    reads = ("request", "material.research", "material.web_search", "material.web_selected")
    writes = ("material.parts", "material.trusted", "material.sources",
              "material.research_rule", "material.grounded")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        req, mat = bundle.request, bundle.material
        findings = mat.research
        project_selected = 0
        project_excluded = 0
        project_reference_lines: list[str] = []
        # a file seen only in the 「자료 목록」 is a source when the request asks about each one
        each = coverage.asks_each(req.text)
        # so is every one when the request cites the project's papers: a long project hands the
        # writer most papers as list lines only, and a paper with no number cannot be cited
        each = each or paper_cites.asks_project_papers(req.text)
        for item in req.project_sources or []:
            attached = bool(item.get("attached"))
            if item.get("state") not in ("included", "truncated"):
                project_excluded += not attached
                continue
            if item.get("listed") and not each:
                continue
            ordinal = len(findings.sources) + 1
            name = str(item.get("name") or "프로젝트 자료")[:200]
            # a paper as the work it is (its first page's title, authors, year, arXiv link),
            # never its file name; the file name stays for the writer's list below
            paper = dict(item.get("paper") or {})
            title = str(paper.get("title") or name)[:200]
            url = str(item.get("sourceUrl") or "")
            findings.sources.append(
                {
                    "id": str(item.get("id") or f"project-{ordinal}"),
                    "ordinal": ordinal,
                    "title": title,
                    **({"fileName": name} if title != name else {}),
                    **{k: str(paper[k]) for k in ("author", "year") if paper.get(k)},
                    "publisher": str(paper.get("publisher") or "") or (
                        research._publisher(url) if url else (
                            "첨부 파일" if attached else "프로젝트 파일")),
                    "url": url or str(paper.get("url") or ""),
                    "origin": "web" if url else "file",
                    **({"attached": True} if attached else {}),
                    "originLabel": "첨부 파일" if attached else (
                        "프로젝트 웹 자료" if url else "프로젝트 파일"),
                    "quote": (
                        " · ".join(str(v) for v in (item.get("locations") or []))
                        or (
                            "전체 내용 전달됨"
                            if item.get("state") == "included"
                            else "일부 내용만 전달됨"
                        )
                    ),
                }
            )
            project_reference_lines.append(
                f"- [{ordinal}] {title}" + (f" ({name})" if title != name else ""))
            project_selected += not attached
        # an attached list of numbered works (abstracts, a bibliography): a source per work,
        # cited by its own number
        split = citations.split_numbered_works(findings.sources, list(req.untrusted))
        if split is not findings.sources:
            project_ids = {str(item.get("id") or "") for item in req.project_sources or []}
            findings.sources[:] = split
            project_reference_lines = [
                f"- [{s['ordinal']}] {s['title']}"
                + (f" ({s['fileName']})" if s.get("fileName") and s["fileName"] != s["title"] else "")
                for s in split if s.get("attached")
                or str(s.get("id") or "").split("#")[0] in project_ids
                or str(s.get("id") or "").startswith("project-")]
        mat.sources = findings.sources

        # research log for the report artifact
        yield {
            "type": "research",
            "research": {
                "enabled": mat.web_search,
                "searched": findings.searched,
                "queries": findings.queries,
                "selected": len(findings.sources),
                "excluded": findings.dropped,
                "webSelected": mat.web_selected,
                "projectSelected": project_selected,
                "projectExcluded": project_excluded,
            },
        }
        # disclaimer only for could-not-run / found-nothing
        if mat.web_search and not findings.searched:
            mat.research_rule = research.UNRESEARCHED_RULE
        elif mat.web_search and mat.web_selected == 0:
            mat.research_rule = research.EMPTY_RULE
        mat.parts = [Part(text, "attachment") for text in req.untrusted]
        # pasted material read whole as a reference block
        if pasted := pasted_material(req.text):
            mat.parts.append(Part(pasted, "pasted"))
        # composed run: earlier code output is a source; earlier writing for shape only
        mat.parts += [Part(f"# 코드 실행 결과(앞 단계)\n{text}", "computed", "tool")
                      for text in req.tool_outputs if text.strip()]
        if derived := [text for text in req.derived if text.strip()]:
            mat.parts += [Part(text, "derived") for text in derived]
            mat.parts.append(Part(DERIVED_NOTE, "note"))
        mat.trusted = [Part(text, "trusted") for text in req.trusted]
        if project_reference_lines:
            mat.trusted.append(Part(
                "# 첨부·프로젝트 자료 인용 번호\n"
                "End each sentence that uses a fact from an attached file or the project "
                "material with that file's exact number below in brackets, like 「[1]」 — "
                "never the file name or an arXiv id in brackets, and never a web result's "
                "number. Do not make up numbers that are not on the list.\n"
                + "\n".join(project_reference_lines),
                "project"))
        mat.grounded = deck_rules.has_numbers(req.text, mat.document)
        if block := research.context_block(findings):
            mat.parts.append(Part(block, "research"))


# ── the planning pass ────────────────────────────────────────────────────


class Outline(Base):
    """Plans the 목차, or asks first; offers the plan and stops."""

    name = "outline"
    kind = "model"
    reads = ("request", "spec", "material")
    writes = ("plan.title", "plan.headings", "plan.frame", "plan.unverified", "plan.proposal")

    def skip(self, bundle: Bundle) -> str:
        return "an approved outline was given" if bundle.request.approved_plan is not None else ""

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, mat = _report(), bundle.request, bundle.material
        request, usage = req.text, bundle.usage
        untrusted = list(req.untrusted)
        yield {"type": "step", "id": "outline", "label": "개요 작성 중", "status": "running"}
        wanted = report.requested_sections(request)
        # an each-item request (「20개 전체를 주차별로」) plans for every project file: room for
        # one section each past the usual ceiling, and a 목차 that reaches them all
        each = (coverage_items(req, mat.sources)
                if not wanted and coverage.asks_each(request) else [])
        each = each if len(each) >= 2 else []
        most = report.most_sections(len(each))
        each_rule = report.each_item_rule(len(each), most) if each else ""
        # 「프로젝트 논문 중 해당되는 것들을 인용」: each relevant paper gets its own place
        if paper_cites.asks_project_papers(request):
            each_rule += paper_cites.rule(paper_cites.papers_of(req.project_sources, mat.sources))

        async def ask(nudge: str = "") -> tuple[str, dict[str, int]]:
            # the outline is the plan stage: the upper model when the turn has one
            prompt = report._OUTLINE_PROMPT.format(
                ask_rule=grounding.ASK_RULE if req.may_ask else grounding.PROCEED_RULE,
                lo=wanted or report._MIN_SECTIONS,
                hi=wanted or most,
                genre=bundle.spec.genre,
                request=prompt_request(request, 2000),
            ) + each_rule + (_UNASKED_FRAME if one_pass(bundle) else "") + nudge
            return await doc_stages.staged(
                report._complete, "plan", req.outline_model or req.model,
                lambda model: _messages(bundle, prompt, model), req.api_key,
                report.outline_tokens(most), bundle.usage)

        try:
            text, spent = await ask()
        except _CAUGHT as exc:
            log.warning("report outline failed: %s", exc)
            yield {"type": "step", "id": "outline", "label": "개요 작성 중", "status": "error"}
            yield {"type": "error", "message": "보고서 개요를 만들지 못했습니다. "
                                              "잠시 뒤 다시 시도하세요."}
            yield _usage(bundle)
            raise Stop("outline failed") from None

        _count(bundle, spent, planner=True)
        # question instead of 목차 — see `grounding.ASK_RULE`
        if req.may_ask and (asked := grounding.parse_needs(text, req.text)):
            yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
            yield {"type": "needs", "questions": [q.wire() for q in asked]}
            yield _usage(bundle)
            raise Stop("needs: the planner asked")
        if req.may_ask and report._results_without_data(request, untrusted, web=_searched(mat)):
            yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
            yield {
                "type": "needs",
                "questions": [
                    grounding.Question(
                        id="data",
                        question=(
                            "어떤 연구입니까? 제안 방법의 이름과 핵심 아이디어를 입력하고, "
                            "수식과 결과가 있으면 함께 입력하세요. 없으면 「있는 자료로 "
                            "진행」을 선택하세요. 채울 내용은 [제안 방법]처럼 빈칸으로 "
                            "남깁니다."
                            if re.search(r"논문", request)
                            else "참고할 자료(녹취, 표, 측정값, 파일)를 첨부하거나 입력하세요. "
                            "없으면 「있는 자료로 진행」을 선택하세요. 채울 내용은 "
                            "[측정값]처럼 빈칸으로 남깁니다."
                        ),
                        options=[],
                    ).wire()
                ],
            }
            yield _usage(bundle)
            raise Stop("needs: results without data")
        if req.may_ask and report._subject_missing(text, request, "\n".join(untrusted)):
            yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
            yield {
                "type": "needs",
                "questions": [
                    grounding.Question(
                        id="subject",
                        question="무엇에 대한 문서입니까? 결정할 사안이나 주제를 입력하세요.",
                        options=[],
                    ).wire()
                ],
            }
            yield _usage(bundle)
            raise Stop("needs: no subject")
        # carried on the plan for the separate writing request — see `_FRAME_RULE`
        frame = not req.may_ask and (
            report._results_without_data(request, untrusted, web=_searched(mat))
            or grounding.subject_missing(text, request, "\n".join(untrusted))
        )
        findings = mat.research
        # from memory: document opens by saying so
        unverified = (
            not req.may_ask
            and mat.web_search
            and findings.searched
            and mat.web_selected == 0
            and report._from_the_web(request)
        )
        title, headings = report._parse_outline(text, most)
        # pasted outline: person's sections; then the order the agent's 지시 gives; 개조식
        # keeps its fixed shape
        instructed = report.instructed_sections(
            "\n".join(workspace_context.standing_of(req.trusted)))
        # a Word form's chapters, then a pasted outline, then the agent's order
        fixed = list(req.form_outline) or report.given_outline(request) or (
            (instructed or list(bundle.spec.settings.outline)) if not wanted else []
        )
        if fixed:
            headings = fixed
        # 1-2 section fixed outline (서식 「본문」) is the person's shape
        least = 1 if (wanted or fixed) else report._MIN_SECTIONS
        headings = [
            report.without_instruction_aside(h, request)
            for h in report.with_listed_sections(headings, request)
        ]
        if bundle.spec.format_id == "press" and not fixed:
            # 제목·부제 are the title block; 리드 opens the 본문 section
            headings = report.press_headings(headings)
        if wanted and len(headings) != wanted:
            try:
                retry_text, retry_spent = await ask(
                    f"\n\nThe previous 목차 had {len(headings)} sections. The requested 목차 has "
                    f"exactly {wanted} sections. Rebuild it to that number without dropping any "
                    "requested item."
                )
            except _CAUGHT as exc:
                log.warning("report outline size retry failed: %s", exc)
            else:
                _count(bundle, retry_spent, planner=True)
                retry_title, retry_headings = report._parse_outline(retry_text, most)
                if len(retry_headings) == wanted:
                    title, headings = retry_title or title, retry_headings
            if len(headings) != wanted:
                yield {"type": "step", "id": "outline", "label": "개요 작성 중", "status": "error"}
                yield {
                    "type": "error",
                    "message": f"절 {wanted}개로 구성된 목차를 만들지 못했습니다. "
                               "잠시 뒤 다시 시도하세요.",
                }
                yield _usage(bundle)
                raise Stop("outline: wrong size")
        if not fixed and not report.outline_is_json(text):
            # model wrote prose about the outline: one more JSON ask; prose list is the fallback
            log.info("report outline came as prose, asking for the JSON: %r", text[:300])
            try:
                json_text, json_spent = await ask(
                    "\n\nThe previous answer was not JSON. Answer with one JSON object in the "
                    "format above only, with no explanation."
                )
            except _CAUGHT as exc:
                log.warning("report outline JSON retry failed: %s", exc)
            else:
                _count(bundle, json_spent, planner=True)
                if report.outline_is_json(json_text):
                    json_title, json_headings = report._parse_outline(json_text, most)
                    json_headings = [
                        report.without_instruction_aside(h, request)
                        for h in report.with_listed_sections(json_headings, request)
                    ]
                    if len(json_headings) >= least:
                        title, headings, text = json_title or title, json_headings, json_text
        if len(headings) < least:
            # one retry: truncated/odd-shaped outlines usually fine second time
            log.warning("report outline too short (%d), asking again: %r", len(headings),
                        text[:1500])
            try:
                again_text, again_spent = await ask(
                    "\n\nThe previous answer could not be read as a 목차. Answer again with one "
                    "JSON object in the format above only, with short section headings only."
                )
            except _CAUGHT as exc:
                log.warning("report outline retry failed: %s", exc)
            else:
                _count(bundle, again_spent, planner=True)
                again_title, again_headings = report._parse_outline(again_text, most)
                again_headings = [
                    report.without_instruction_aside(h, request)
                    for h in report.with_listed_sections(fixed or again_headings, request)
                ]
                if len(again_headings) > len(headings):
                    title, headings, text = again_title or title, again_headings, again_text
        if each and not fixed and len(headings) >= least:
            # checked by code, not trusted to the rule: files no heading reaches are named
            # back to the planner once; the 목차 that reaches more of them is kept
            left = coverage.outline_gaps(each, headings)
            if left:
                log.info("report outline reached %d of %d files; asking again",
                         len(each) - len(left), len(each))
                try:
                    more_text, more_spent = await ask(
                        "\n\nThe previous 목차 left out these files: "
                        + ", ".join(f"{item.shown} {item.title}".strip() for item in left[:30])
                        + f". Rebuild it so every one of the {len(each)} files is reached, in at "
                        f"most {most} sections, without dropping the ones already there."
                    )
                except _CAUGHT as exc:
                    log.warning("report outline coverage retry failed: %s", exc)
                else:
                    _count(bundle, more_spent, planner=True)
                    more_title, more_headings = report._parse_outline(more_text, most)
                    more_headings = [
                        report.without_instruction_aside(h, request)
                        for h in report.with_listed_sections(more_headings, request)
                    ]
                    if (len(more_headings) >= least
                            and len(coverage.outline_gaps(each, more_headings)) < len(left)):
                        title, headings, text = more_title or title, more_headings, more_text
        if len(headings) < least:
            log.warning("report outline too short (%d): %r", len(headings), text[:1500])
            yield {"type": "step", "id": "outline", "label": "개요 작성 중", "status": "error"}
            yield {
                "type": "error",
                "message": "보고서 개요를 만들지 못했습니다. 요청을 더 구체적으로 입력하세요.",
            }
            yield _usage(bundle)
            raise Stop("outline too short")

        if doc_title.echoes_request(title, request):
            # the request sentence (or nothing) is no cover title: named once more, then by code
            title = await _named_title(bundle, title)
        yield {
            "type": "step",
            "id": "outline",
            "label": f"개요 {len(headings)}개 절",
            "status": "done",
            "detail": " · ".join(headings),
        }
        bundle.plan.title, bundle.plan.headings = title, headings
        bundle.plan.frame, bundle.plan.unverified = bool(frame), bool(unverified)
        # planning stops: caller stores, shows, re-calls with approval; figures on a separate card
        plan: dict[str, Any] = {
            "title": title[:200],
            "sections": headings,
            # request style wins; outline's choice is the default
            "visualStyle": (
                design.visual_style_for(request)
                if design.visual_style_for(request) != "editorial"
                else (report._outline_style(text) or "editorial")
            ),
        }
        if frame:
            plan["frame"] = True
        if unverified:
            plan["unverified"] = True
        # the writing pass starts from these pages (`Research.run`); kept off the wire
        if mat.web_search and findings.searched and mat.web_selected:
            plan[PLAN_RESEARCH] = research.carried(findings, mat.web_selected)
        # pictures only where the 서식 draws or when asked
        # a self-hosted image model draws on its own after writing (`Figures`): no card
        if req.image_model and not req.auto_image_model and not (
                bundle.spec.settings.draws == "when-asked"
                and not diagrams.asks_for_diagrams(instruction_part(request))):
            drawn = await figures.propose(
                request=request,
                title=title,
                parts=headings,
                model=req.outline_model or req.model,
                api_key=req.api_key,
                image_model=req.image_model,
            )
            apart = bool(req.outline_model)
            usage["outlineInputTokens" if apart else "inputTokens"] += drawn.usage["inputTokens"]
            usage["outlineOutputTokens" if apart else "outputTokens"] += drawn.usage[
                "outputTokens"]
            if drawn.figures:
                plan["figures"] = drawn.wire()
        bundle.plan.proposal = plan
        yield {"type": "proposal", "plan": plan}
        yield _usage(bundle)
        raise Stop("proposal offered")


_TITLE_PROMPT = """Write the cover title of the document this request asks for: a short noun
phrase (at most 30 characters) naming its subject and kind, taken from the request and the
material. Never copy the request sentence and never end with a request (「…만들어줘」).
Answer with the title only.
예: 「각 강의 한줄 요약을 담은 강의계획서 만들어줘」 with lecture notes on distributed systems →
분산 시스템 강의계획서

Request: {request}"""


def _fallback_title(bundle: Bundle) -> str:
    """The document noun the request names, else the format's name."""
    fmt = bundle.spec.format
    return doc_title.from_request(bundle.request.text) or (fmt.label if fmt is not None else "")


async def _named_title(bundle: Bundle, title: str) -> str:
    """A cover title for an outline whose title echoed the request: the planner asked once
    for the name alone, then the code's fallback."""
    report, req = _report(), bundle.request
    model = req.outline_model or req.model
    try:
        text, spent = await doc_stages.staged(
            report._complete, "plan", model,
            lambda used: _messages(bundle, _TITLE_PROMPT.format(
                request=prompt_request(req.text, 600)), used), req.api_key, 60, bundle.usage)
    except _CAUGHT as exc:
        log.info("report title retry failed: %s", exc)
    else:
        _count(bundle, spent, planner=True)
        named = next((line.strip(" \t\"'「」『』*#") for line in (text or "").splitlines()
                      if line.strip()), "")
        named = re.sub(r"^(?:제목|title)\s*[:：]\s*", "", named, flags=re.I).strip()
        if named and len(named) <= 60 and not doc_title.echoes_request(named, req.text):
            return named
    return _fallback_title(bundle) or title


# ── the writing pass ─────────────────────────────────────────────────────


def report_design(
    request: str,
    approved_plan: dict[str, Any] | None,
    design_tokens: dict[str, str] | None,
    template_id: str | None,
) -> dict[str, str] | None:
    """Stored design (None if none); template > project default > request, else plan picks style."""
    template = design_templates.get(template_id) if template_id else None
    if template is not None and template.look:
        return design.normalise_tokens({**(design_tokens or {}), "visualStyle": template.look})
    if design_tokens:
        return design_tokens
    requested_style = str((approved_plan or {}).get("visualStyle") or "")
    # an official navy unless the plan carries a colour (not the deck's topic rotation)
    accent = str((approved_plan or {}).get("accent") or design.DOC_ACCENT)
    if requested_style and requested_style != "editorial":
        return design.normalise_tokens(
            {
                "visualStyle": requested_style,
                "accent": accent,
                "font": design.font_for(request, requested_style),
            }
        )
    return design.report_look_for(request, accent)



class ApprovedPlan(Base):
    """Takes the approved 목차; emits title and planning sources."""

    name = "approved-plan"
    reads = ("request", "material.sources", "spec.format")
    writes = ("plan.title", "plan.headings", "plan.frame", "plan.unverified", "plan.figures")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, approved = _report(), bundle.request.approved_plan or {}
        plan = bundle.plan
        plan.title = str(approved.get("title") or "")
        if doc_title.echoes_request(plan.title, bundle.request.text):
            # an older plan carrying the request as its title: the code's name for it
            plan.title = _fallback_title(bundle) or plan.title
        plan.headings = [h for h in map(report._heading_of, approved.get("sections") or []) if h]
        plan.frame = bool(approved.get("frame"))
        plan.unverified = bool(approved.get("unverified"))
        if not plan.headings:
            yield {"type": "error", "message": "승인된 개요가 비어 있습니다."}
            yield _usage(bundle)
            raise Stop("approved outline is empty")
        # only when produced; caller keeps its fallback
        if plan.title:
            yield {"type": "title", "title": hangul.tidy_spacing(plan.title)[:200]}
        # look before first section, so the panel doesn't restyle on save
        req = bundle.request
        if look := report_design(req.text, approved, req.design_tokens, req.template_id):
            yield {"type": "design", "design": look}
        yield {"type": "sources", "sources": bundle.material.sources}
        plan.figures = {int(f.get("section", -1)): f for f in (bundle.request.figures_plan or [])
                        if f.get("prompt")}


def _given(bundle: Bundle) -> str:
    """Person-given material: request, files, code output."""
    req = bundle.request
    return "\n\n".join([_report()._request_material(req.text), *req.untrusted,
                         *req.tool_outputs]).strip()


def _records_meeting(bundle: Bundle) -> bool:
    """The document records one meeting (minutes): its head and days are that meeting's."""
    return bundle.spec.format_id == "minutes" or bundle.spec.settings.date_base == "meeting"


def _named_part(bundle: Bundle) -> source_focus.FilePart | None:
    """The one project file the request names as its source (「11월 10일 회의록」), or None."""
    names = [str(s.get("name") or "") for s in bundle.request.project_sources or []]
    return source_focus.requested_part(bundle.request.text, bundle.material.given or _given(bundle),
                                       names)


def _meeting_material(bundle: Bundle) -> str:
    """The material a minutes document's meeting is read from: the file the request names
    when it names one among several, else all of it."""
    given = bundle.material.given or _given(bundle)
    if not _records_meeting(bundle) or (part := _named_part(bundle)) is None:
        return given
    return "\n\n".join(x for x in (_report()._request_material(bundle.request.text), part.text)
                       if x).strip()


def _head_material(bundle: Bundle) -> str:
    """Source of a document's head fields: the meeting for minutes, else the request, turn files
    and code output, never the head of a project file it draws on."""
    if _records_meeting(bundle):
        return _meeting_material(bundle)
    req = bundle.request
    return "\n\n".join([_report()._request_material(req.text),
                         *source_focus.without_knowledge(req.untrusted),
                         *req.tool_outputs]).strip()


#: Writer note when the code calculation gave no values.
CALC_MISSING_NOTE = (
    "# 작성 메모(내부)\nThe code calculation did not finish; at most the given figures' own "
    "arithmetic is computed above. Work out the other figures the request asks for yourself "
    "from the material's numbers: write "
    "each as its formula with the result (「9,900원 × 12 = 118,800원」). Where the request "
    "allows estimates and the material lacks a rate or share, state it as an assumption "
    "(「가정: 전환율 2%」) and compute from it; never leave a requested figure as a formula name only. "
    "No code checked these figures: write 「(추정)」 right after each result you compute "
    "yourself (「118,800원(추정)」), so the reader tells them from the material's and the "
    "code's figures."
)


class Calc(Base):
    """Derived numbers computed by code; printed values go to every section as facts."""

    name = "calc"
    kind = "model"
    reads = ("request", "material.parts")
    writes = ("computed.values", "computed.calc_status", "material.trusted")

    def skip(self, bundle: Bundle) -> str:
        # person's material only, not search pages
        if not calc.needed(bundle.request.text, [_given(bundle)],
                           always=bundle.spec.settings.code_calc):
            return "nothing to compute in the request"
        return ""

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        yield {"type": "step", "id": "calc", "label": "코드로 수치 계산 중", "status": "running"}
        # planner model: more accurate values, always closes the code block
        computed, spent, status = await calc.computed_values(
            req.text, bundle.material.grounds, complete=report._complete, model=req.judge,
            api_key=req.api_key, always=bundle.spec.settings.code_calc)
        _count(bundle, spent, planner=True)
        bundle.computed.calc_status = status
        if computed:
            bundle.computed.values = computed
            bundle.material.trusted.append(Part(computed, "computed"))
        elif status in ("timeout", "unavailable", "failed"):
            # the given figures' own arithmetic done here; the writer works out the rest
            if given := calc.given_block(req.text, [_given(bundle)]):
                bundle.computed.values = given
                bundle.material.trusted.append(Part(given, "computed"))
            if status == "timeout":
                bundle.material.trusted.append(Part(CALC_MISSING_NOTE, "note"))
        yield {
            "type": "step", "id": "calc",
            "label": {
                "done": "코드로 수치 계산·검산",
                "partial": "코드로 수치 계산(검산 시간 초과, 1회 실행한 값)",
                "unavailable": "코드를 실행할 수 없어 모델이 계산",
                "disputed": "코드 계산 결과가 서로 달라 사용하지 않음",
                "timeout": "코드 계산 시간 초과, 모델이 계산한 값은 추정으로 표시",
            }
            .get(status, "코드 계산에 실패해 모델이 계산"),
            "status": "done" if status in ("done", "partial") else "error",
        }


class Announce(Base):
    """Announce sections up front for the panel."""

    name = "announce"
    reads = ("plan.headings",)
    writes = ("document.sections",)

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        bundle.document.sections = [
            {"id": f"s{i}_{uuid.uuid4().hex[:6]}", "heading": h, "level": 1}
            for i, h in enumerate(bundle.plan.headings)
        ]
        for section in bundle.document.sections:
            yield {
                "type": "section",
                "sectionId": section["id"],
                "heading": section["heading"],
                "content": "",
                "done": False,
            }


class Settle(Base):
    """Figures settled from the material before writing; sections checked against them."""

    name = "settle"
    kind = "model"
    reads = ("request",)
    writes = ("material.given", "computed.settled", "computed.conflicts")

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report, req = _report(), bundle.request
        # from files and code output, never `req.derived`
        given = _given(bundle)
        bundle.material.given = given
        if not given:
            return
        settled: list[key_figures.Figure] = []
        try:
            # judgement: planner model when set
            settled, bundle.computed.conflicts, spent = await key_figures.settle_all(
                given, report._complete, req.judge, req.api_key)
            _count(bundle, spent, planner=True)
        except Exception as exc:  # noqa: BLE001 — written without them
            log.info("key figures not settled: %s", exc)
        # derived values (margin, break-even, target profit) worked out by code
        bundle.computed.settled = [*settled, *key_figures.derived(settled)]


class Prepass(Base):
    """Format pre-pass: dates, quote, scores, periods settled by code, outside the settled cap."""

    name = "prepass"
    kind = "model"
    reads = ("request", "spec.format_id", "material.given", "computed.values")
    writes = ("computed.prepass", "computed.settled", "material.parts", "material.trusted")

    def skip(self, bundle: Bundle) -> str:
        return "" if bundle.spec.settings.runs_prepass else "no pre-pass calculations set"

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        format_id, given = bundle.spec.format_id, bundle.material.given
        if given and _records_meeting(bundle):
            # the meeting the request names, not the first dated meeting of another file
            given = _meeting_material(bundle)
        quiet = bundle.spec.settings.prepass_quiet
        prepass: report_checks.Prepass | None = None
        if not given and bundle.spec.settings.date_base == "meeting":
            # minutes from a memo typed as the request: its dates still count from the meeting
            given = req.text
        if given:
            prepass_usage: dict[str, int] = {"inputTokens": 0, "outputTokens": 0}
            try:
                prepass = await report.report_checks.prepare(
                    format_id, req.text, given, complete=report._complete,
                    model=req.judge, api_key=req.api_key, usage=prepass_usage,
                    today=dt.datetime.now(ZoneInfo(settings.timezone)).date(),
                    tiebreak_model=report._tiebreak_model(req.judge),
                    process=bundle.spec.settings, deliberate=report._complete_thinking,
                    strong=req.strong,
                )
            except Exception as exc:  # noqa: BLE001 — written without it; the step says so
                log.exception("report pre-pass failed")
                yield {"type": "step", "id": "prepass", "label": "사전 계산 실패",
                       "status": "error", "detail": f"코드 계산 없이 작성 ({type(exc).__name__})"}
            _count(bundle, prepass_usage, planner=True)
        elif not quiet:
            # pre-pass that doesn't run says why
            yield {"type": "step", "id": "prepass", "label": "사전 계산 해당 없음", "status": "done",
                   "detail": "요청과 첨부에 계산할 자료가 없음"}
        if bundle.spec.settings.prepass_always and prepass is None:
            # 개조식 shape/page check even with nothing attached
            prepass = report_checks.Prepass(format_id=format_id,
                                            process=bundle.spec.settings)
        bundle.computed.prepass = prepass
        computed = bundle.computed.values
        if prepass is not None and prepass.costs_withheld and computed:
            # cost readings disagree: no totals to writer or sandbox
            bundle.material.trusted = [p for p in bundle.material.trusted if p.text != computed]
        if prepass is not None and prepass.runs:
            settled = bundle.computed.settled
            bundle.computed.settled = [*settled, *[f for f in prepass.figures
                                                   if f.name not in {s.name for s in settled}]]
            bundle.material.parts = [*(Part(b, "prepass") for b in prepass.blocks),
                                     *bundle.material.parts]
            ran = [r["skill"] for r in prepass.runs if not r.get("skipped")]
            yield {
                "type": "step", "id": "prepass",
                "label": ("사전 계산: " + ", ".join(dict.fromkeys(ran))) if ran
                else "사전 계산 해당 없음",
                "status": "error" if any(r.get("error") for r in prepass.runs) else "done",
                "detail": " · ".join(f"{r['skill']}: {r['summary']}" for r in prepass.runs)[:1500],
            }
        elif prepass is not None and given and not quiet:
            yield {"type": "step", "id": "prepass", "label": "사전 계산 해당 없음", "status": "done",
                   "detail": "자료에 이 템플릿에서 계산할 값이 없음"}


class WriterNotes(Base):
    """Settled and conflicting figures in front of the writer."""

    name = "writer-notes"
    reads = ("request", "material.given", "material.sources", "computed.settled",
             "computed.conflicts", "computed.prepass", "spec.format_id")
    writes = ("material.parts",)

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        mat, com = bundle.material, bundle.computed
        if com.settled:
            mat.parts = [Part(key_figures.block(com.settled), "settled"), *mat.parts]
        # dates the request's own rules settle (「개시 30일 전」, 「개강일부터 5일간」), by code
        dated = date_rules.block(bundle.request.text, mat.given,
                                 dt.datetime.now(ZoneInfo(settings.timezone)).date())
        if dated:
            mat.parts = [Part(dated, "prepass"), *mat.parts]
        if com.settled or dated or (com.prepass is not None and com.prepass.blocks):
            # writer notes; block names never reach the page
            mat.parts = [*mat.parts, Part(internal_words.WRITER_NOTE, "note")]
            log.info("settled figures: %s", [(f.name, f.value) for f in com.settled])
        if paper_cites.asks_project_papers(bundle.request.text) and (
                cite_rule := paper_cites.rule(paper_cites.papers_of(
                    bundle.request.project_sources, mat.sources))):
            mat.parts = [*mat.parts, Part(f"# 논문 인용 규칙{cite_rule}", "note")]
        if com.conflicts:
            # both values with where/when; never merged
            mat.parts = [Part(key_figures.conflict_block(com.conflicts,
                                                              bundle.spec.settings.conflict_rule),
                              "conflicts"), *mat.parts]


class Draft(Base):
    """One-call draft for consistency, cut by headings; long docs section by section (`report._long_form`)."""

    name = "draft"
    kind = "model"
    reads = ("request", "spec.genre", "plan", "material")
    writes = ("document.long_form", "document.drafted", "document.hard")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, plan = _report(), bundle.request, bundle.plan
        single = one_pass(bundle)
        long_form = report._long_form(req.text) and not single
        bundle.document.long_form = long_form
        stages = doc_stages.CURRENT.get()
        if (stages is not None and stages.model("hard") and len(plan.headings) > 1
                and not single):
            # sections the objective signals mark as hard go to the upper model, one call
            # each (`Sections`); the writer drafts the rest
            hard = doc_stages.hard_report_sections(list(plan.headings), _material_text(bundle))
            bundle.document.hard = hard
            for why in hard.values():
                doc_stages.note_trigger(bundle.usage, "hard", why)
            if hard:
                log.info("report sections for the upper model: %s",
                         {plan.headings[i]: why for i, why in hard.items()})
        if long_form:
            yield {"type": "step", "id": "draft", "label": "절별로 자세히 작성 중", "status": "done"}
            return
        yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "running"}
        genre, sources = bundle.spec.genre, bundle.material.sources
        ordinary = [h for i, h in enumerate(plan.headings) if i not in bundle.document.hard]
        separate = [h for i, h in enumerate(plan.headings) if i in bundle.document.hard]
        try:
            draft_prompt = report._shaped(
                report._DRAFT_PROMPT.format(
                    outline="\n".join(f"## {h}" for h in ordinary),
                    refs=report._refs_block(sources),
                    facts=report._FRAME_RULE if plan.frame
                    else report._facts_line(
                        req.text, sources, "\n".join(bundle.material.grounds)),
                    genre=genre,
                    request=prompt_request(req.text, 1500),
                ),
                genre,
            )
            if separate:
                draft_prompt += (
                    "\n\nThe document's other sections are written separately by another "
                    "writer: do not write them and do not mention that they exist. They are: "
                    + " / ".join(separate) + ".")
            # the pages asked, shared out by section (「A4 3~5쪽」 → about 1,300자 each)
            targets = report.section_targets(req.text, list(plan.headings))
            mine = {n: targets[i] for n, i in enumerate(
                i for i, _ in enumerate(plan.headings) if i not in bundle.document.hard)
                if i in targets}
            draft_prompt += report.length_block(mine, ordinary)
            draft_text, spent = await _written(
                req.model,
                _messages(bundle, draft_prompt, req.model),
                req.api_key,
                max_tokens=min(12000 if mine else 11000, max(1400 * len(ordinary),
                                          sum(mine.values()) + 500 * len(ordinary))),
            )
            _count(bundle, spent)
            bundle.document.drafted = report._carry_table(
                req.text, ordinary, report._split_draft(draft_text, ordinary))
            yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "done"}
        except _CAUGHT as exc:
            log.warning("report draft failed, writing section by section: %s", exc)
            yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "error"}


class Sections(Base):
    """Sections in order: from draft or written alone (4 at a time, assumptions first), code-cleaned."""

    name = "sections"
    kind = "model"
    reads = ("request", "spec", "plan", "material", "computed", "document.drafted",
             "document.long_form")
    writes = ("document.sections", "document.written")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, plan = _report(), bundle.request, bundle.plan
        request, sections, drafted = req.text, bundle.document.sections, bundle.document.drafted
        long_form, written = bundle.document.long_form, bundle.document.written
        genre, sources, headings = bundle.spec.genre, bundle.material.sources, plan.headings
        wanted_figures, refs = plan.figures, report._refs_block(sources)
        outline_text = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(headings))
        document_context = bundle.material.document

        #: Assumptions section text once written, and its position.
        assumptions: dict = {"text": "", "index": -1}

        hard = bundle.document.hard
        # the pages asked, shared out by section; {} when the request sets none
        targets = report.section_targets(request, list(headings))

        async def write_section(index: int, section: dict, written: list[str],
                                tokens: int = 0, stage: str | None = None):
            """One section's call; `tokens` overrides its budget. A hard section is the hard
            stage's (upper model); `stage="repair"` writes it again after a failed check."""
            stage = stage or ("hard" if index in hard else None)
            role = report._section_role(section["heading"], index, len(sections),
                                        "\n".join(written))
            prompt = (report._shaped(report._SECTION_PROMPT.format(
                    heading=section["heading"],
                    outline=outline_text,
                    # tail only: whole doc crowds out the instruction
                    written="\n\n".join(written)[-4000:] or "(nothing yet)",
                    refs=refs,
                    request=prompt_request(request, 1500),
                    role=role[0],
                    blocks=role[1],
                    others=report._others_line(headings, index),
                    facts=report._FRAME_RULE if plan.frame
                    else report._facts_line(
                        request, sources or [], "\n".join(bundle.material.grounds)),
                    genre=genre,
                ), genre)
                    + (
                    # told before writing so the section can reference its figure
                    "\n\n"
                    + figures.note_for(
                        figures.Figure(
                            section=index,
                            caption=str(wanted_figures[index].get("caption") or ""),
                            prompt="",
                        )
                    )
                    if index in wanted_figures
                    else ""
                )
                    + (
                    # others compute from the assumptions section, not re-settle inputs
                    "\n\nThese are this document's settled key assumptions. For values such as "
                    "price, unit cost, fixed cost and churn, use only those below, and never set "
                    "a new value for the same assumption. Do not rebuild the assumptions table; "
                    "if needed, point to the 「핵심 가정」 section.\n"
                    + assumptions["text"][:3000]
                    if assumptions["text"] and index != assumptions["index"]
                    else ""
                )
                    + (
                    "\n\nThis document was requested at long length. Write this section in "
                    "five to eight paragraphs, 1,500 characters or more — develop it from the "
                    "material's figures, and do not pad it by repeating yourself."
                    if long_form
                    else ""
                )
                    + (f"\n\n{report.length_line(targets[index])}"
                       if index in targets and not long_form else ""))
            room = 2400 if long_form else max(1200, targets.get(index, 0) + 600)
            return await _staged(bundle, stage, lambda model: _messages(bundle, prompt, model),
                                 tokens or room)

        #: sections no call wrote, shown as such (never a blank heading)
        failed: set[int] = set()

        # assumptions section (「핵심 가정」, 「전제」) first: parallel sections would settle
        # conflicting inputs
        assumption_at = next(
            (
                i for i, sec in enumerate(sections)
                if re.search(r"가정|전제|assumption", str(sec["heading"]), re.I)
                and sec["heading"] not in drafted
            ),
            None,
        )
        early: dict[int, tuple[str, dict]] = {}
        if long_form and assumption_at is not None:
            try:
                early[assumption_at] = await write_section(assumption_at,
                                                           sections[assumption_at], [])
                assumptions["text"] = early[assumption_at][0]
                assumptions["index"] = assumption_at
            except _CAUGHT as exc:
                log.info("assumptions section not written first: %s", exc)

        # long: sections started `document_section_concurrency` at a time, taken in order (trim
        # runs in order); short: one draft
        gate = section_gate()

        async def gated(index: int, section: dict):
            async with gate:
                return await write_section(index, section, [])

        # a long document starts every section; otherwise the hard sections that need nothing
        # from the ones before them (the conclusion reads them, so it waits its turn)
        prefetched = {
            index: asyncio.ensure_future(gated(index, section))
            for index, section in enumerate(sections)
            if section["heading"] not in drafted and index not in early
            and (long_form or (index in hard and hard[index] != "conclusion"))
        }

        for index, section in enumerate(sections):
            # position in `progress` only; surface renders it
            label = str(section["heading"])
            progress = {"current": index + 1, "total": len(sections)}
            yield {
                "type": "step",
                "id": section["id"],
                "label": label,
                "status": "running",
                "progress": progress,
            }
            try:
                if section["heading"] in drafted:
                    body, spent = drafted[section["heading"]], {"inputTokens": 0,
                                                                "outputTokens": 0}
                elif index in early:
                    body, spent = early.pop(index)
                else:
                    body, spent = await (
                        prefetched.pop(index)
                        if index in prefetched
                        else write_section(index, section, written)
                    )
                if report.error_text(body, req.text):
                    # a tool or error message in place of the section: written once more
                    log.warning("section %r came back as an error message; written again",
                                section["heading"])
                    _count(bundle, spent)
                    doc_stages.note_trigger(bundle.usage, "repair", "error_text")
                    body, spent = await write_section(index, section, written, stage="repair")
                    if report.error_text(body, req.text):
                        raise ValueError("error message in place of the section")
                if internal_words.has_tool_call(body):
                    # a tool call written out (no tools while writing): written once more
                    log.warning("section %r came back as a tool call; written again",
                                section["heading"])
                    _count(bundle, spent)
                    doc_stages.note_trigger(bundle.usage, "repair", "tool_call")
                    body, spent = await write_section(index, section, written, stage="repair")
                    body = internal_words.strip_tool_calls(body)
                    if not body.strip():
                        raise ValueError("tool call in place of the section")
                noted = internal_words.strip_work_notes(body, request=req.text, document=True)
                if noted != body:
                    log.warning("section %r carried the writer's work notes; removed",
                                section["heading"])
                    body = noted
                if internal_words.cut_mid_sentence(body, min_chars=150):
                    # stops mid-sentence: written once more with more room, kept when the new
                    # one ends whole
                    log.warning("section %r stops mid-sentence; written again",
                                section["heading"])
                    _count(bundle, spent)
                    doc_stages.note_trigger(bundle.usage, "repair", "cut_mid_sentence")
                    again, spent = await write_section(index, section, written,
                                                       4800 if long_form else 2400,
                                                       stage="repair")
                    again = internal_words.strip_work_notes(
                        internal_words.strip_tool_calls(again), request=req.text, document=True)
                    if (again.strip() and not report.error_text(again, req.text)
                            and not internal_words.cut_mid_sentence(again, min_chars=150)):
                        body = again
                if not body.strip():
                    # empty, or notes only: written once more, never shipped empty
                    log.warning("section %r came back empty; written again", section["heading"])
                    _count(bundle, spent)
                    doc_stages.note_trigger(bundle.usage, "repair", "empty")
                    body, spent = await write_section(index, section, written, stage="repair")
                    body = internal_words.strip_work_notes(
                        internal_words.strip_tool_calls(body), request=req.text, document=True)
                    if not body.strip():
                        raise ValueError("empty section")
            except _CAUGHT as exc:
                log.warning("report section %r failed: %s; asked once more with more room",
                            section["heading"], exc)
                # one more call with a much larger budget (a model's unswitchable thinking can
                # take the whole section budget)
                body = ""
                doc_stages.note_trigger(bundle.usage, "repair", "failed_call")
                try:
                    body, spent = await write_section(index, section, written,
                                                      4800 if long_form else 3000,
                                                      stage="repair")
                    body = internal_words.strip_work_notes(
                        internal_words.strip_tool_calls(body), request=req.text, document=True)
                    if report.error_text(body, req.text):
                        body = ""
                except _CAUGHT as again:
                    log.warning("report section %r failed again: %s", section["heading"], again)
                if not body.strip():
                    failed.add(index)
                    yield {
                        "type": "step",
                        "id": section["id"],
                        "label": label,
                        "status": "error",
                        "progress": progress,
                    }
                    yield {
                        "type": "section",
                        "sectionId": section["id"],
                        "heading": section["heading"],
                        "content": FAILED_SECTION,
                        "done": True,
                    }
                    # said in the document, not left as a blank heading
                    section["content"] = FAILED_SECTION
                    continue

            _count(bundle, spent)
            # a section cut off mid-sentence ends at its last whole sentence
            body = report.cut_unfinished_tail(body)
            # stray ideographs to Hangul, table gaps closed once before storing
            body = richtext.detach_tables(report.unwrap_json_prose(body))
            if report.placeholder_heavy(body) and any(re.search(r"\d", m or "")
                                                      for m in document_context):
                # 「[측정값]」 cells under an attached numeric table: asked once more with the data
                doc_stages.note_trigger(bundle.usage, "repair", "placeholders")
                try:
                    refilled, more = await _staged(
                        bundle, "repair",
                        lambda model, section=section, body=body: _messages(
                            bundle, report._FILL_PROMPT.format(
                                heading=section["heading"], body=body[:6000]), model),
                        1600)
                except _CAUGHT as exc:
                    log.info("placeholder refill of %r failed: %s", section["heading"], exc)
                else:
                    _count(bundle, more)
                    refilled = richtext.detach_tables(report.unwrap_json_prose(refilled))
                    if refilled.strip() and not report.placeholder_heavy(refilled):
                        body = refilled
            if slipped := report.chinese_paragraphs(body, _slip_vocabulary(bundle)):
                # Chinese slipped into Korean: those paragraphs sent back to the writer, read
                # in Hanja only where the writer's paragraph does not hold
                body = await _korean_again(bundle, section["heading"], body, slipped)
            if word_fix.wanted(req.group, body):
                # a self-hosted writer's odd words: the judge names them, code swaps the safe ones
                body, more = await word_fix.fix(
                    body, model=word_fix.checker(req.model, req.judge), complete=report._complete,
                    api_key=req.api_key, given=f"{section['heading']}\n{_slip_vocabulary(bundle)}")
                _count(bundle, more, planner=True)
            section["content"] = _cleaned(bundle, index, section, body)
            if not section["content"].strip():
                # nothing left once cleaned (its own heading alone, or all of it said before):
                # written once more, never shipped as an empty section
                log.warning("section %r empty once cleaned; written again", section["heading"])
                doc_stages.note_trigger(bundle.usage, "repair", "empty_cleaned")
                try:
                    again, more = await write_section(index, section, written, stage="repair")
                    _count(bundle, more)
                    again = richtext.detach_tables(report.unwrap_json_prose(
                        internal_words.strip_work_notes(internal_words.strip_tool_calls(again),
                                                        request=req.text, document=True)))
                    section["content"] = _cleaned(bundle, index, section,
                                                  report.cut_unfinished_tail(again))
                    body = again
                except _CAUGHT as exc:
                    log.warning("section %r not written again: %s", section["heading"], exc)
                if not section["content"].strip():
                    section["content"] = FAILED_SECTION
            material = _material_text(bundle)
            if gaps := table_integrity.problems(section["content"], material):
                # rows dropped or not adding up: written once more with the defects named
                doc_stages.note_trigger(bundle.usage, "repair", "table_rows")
                try:
                    redone, more = await _staged(
                        bundle, "repair",
                        lambda model, section=section: _messages(
                            bundle, report._TABLE_FIX_PROMPT.format(
                                heading=section["heading"],
                                problems="\n".join(f"- {g}" for g in gaps),
                                body=section["content"][:6000]), model),
                        1600)
                except _CAUGHT as exc:
                    log.info("table rewrite of %r failed: %s", section["heading"], exc)
                else:
                    _count(bundle, more)
                    redone = _cleaned(bundle, index, section, richtext.detach_tables(
                        report.unwrap_json_prose(redone)))
                    if redone.strip() and len(table_integrity.problems(redone, material)) < len(gaps):
                        section["content"] = redone
                section["content"] = table_integrity.mend(section["content"], material)

            # drawn after prose: failed drawing leaves no dangling reference
            if (drawing := wanted_figures.get(index)) is not None:
                yield {
                    "type": "step",
                    "id": f"fig{index}",
                    "label": drawing.get("caption") or "이미지 생성 중",
                    "status": "running",
                    "progress": progress,
                }
                picture = await report._draw(drawing, req.image_model, req.api_key)
                if picture is None:
                    yield {
                        "type": "step",
                        "id": f"fig{index}",
                        "label": drawing.get("caption") or "이미지",
                        "status": "error",
                        "progress": progress,
                    }
                else:
                    bundle.usage["inputTokens"] += picture.pop("_in", 0)
                    bundle.usage["outputTokens"] += picture.pop("_out", 0)
                    # appended as Markdown: panel, page view, exporters all read the body
                    caption = str(picture.get("caption") or "").replace("]", " ")
                    section["content"] = (
                        f"{section['content'].rstrip()}\n\n![{caption}]({picture['src']})"
                    )
                    yield {
                        "type": "step",
                        "id": f"fig{index}",
                        "label": drawing.get("caption") or "이미지",
                        "status": "done",
                        "progress": progress,
                    }
            written.append(f"## {section['heading']}\n{body}")
            yield {
                "type": "step",
                "id": section["id"],
                "label": label,
                "status": "done",
                "progress": progress,
            }
            yield {
                "type": "section",
                "sectionId": section["id"],
                "heading": section["heading"],
                "content": report.shown_while_writing(body),
                "done": True,
            }
        if sections and len(failed) == len(sections):
            # nothing written: no document to check or save
            yield {"type": "error",
                   "message": "보고서를 작성하지 못했습니다. 잠시 뒤 다시 시도하세요."}
            yield _usage(bundle)
            raise Stop("every section failed")
        if (hard or long_form) and sections and _SUMMARY_HEADING.search(
                str(sections[0].get("heading") or "")) and 0 not in failed:
            # summary was written before the apart-written sections: redo from the finished body
            await _summary_last(bundle, sections)
        if not long_form and not one_pass(bundle):
            # a document short of the pages asked: its shortest sections added to once
            async for event in _lengthened(bundle, sections, targets, outline_text):
                yield event


#: a summary section's heading
_SUMMARY_HEADING = re.compile(r"^\s*(?:\d+[.)]\s*)?(?:요약|개요\s?및\s?요약|핵심\s?요약|executive summary|summary)\s*$",
                              re.I)
_SUMMARY_PROMPT = """Below is a finished document. Rewrite its first section, 「{heading}」, so that it
states what the document as written concludes: the key figures and the recommendation exactly
as the later sections give them (if a later section recommends one option, the summary
recommends that same option). Keep it about as long as it is now, in the document's language
and style. Use only figures that appear in the document; do not add anything new. Output only
the section's body, without its heading.

Document:
{document}"""
_NUMBER_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")


async def _summary_last(bundle: Bundle, sections: list[dict]) -> None:
    """The summary said again from the finished sections; kept only when every figure it
    writes is in the document and it is not much shorter or longer."""
    report, req = _report(), bundle.request
    old = str(sections[0].get("content") or "")
    document = "\n\n".join(f"## {s.get('heading')}\n{s.get('content') or ''}" for s in sections)
    try:
        said, spent = await _written(
            req.model, _messages(bundle, _SUMMARY_PROMPT.format(
                heading=sections[0].get("heading"), document=document[:14000]), req.model),
            req.api_key, max_tokens=max(800, len(old) + 600))
    except _CAUGHT as exc:
        log.info("summary not said again: %s", exc)
        return
    _count(bundle, spent)
    said = richtext.detach_tables(report.unwrap_json_prose(
        internal_words.strip_work_notes(said, request=req.text, document=True))).strip()
    rest = "\n".join(str(s.get("content") or "") for s in sections[1:])
    figures = {n.replace(",", "") for n in _NUMBER_TOKEN.findall(said)}
    known = {n.replace(",", "") for n in _NUMBER_TOKEN.findall(rest + "\n" + old + "\n" + req.text)}
    if (not said or report.error_text(said, req.text) or not figures <= known
            or not 0.5 * len(old) <= len(said) <= 1.8 * len(old) + 200):
        log.info("summary said again was not kept")
        return
    sections[0]["content"] = _cleaned(bundle, 0, sections[0], said)


#: sections one document lengthens at most
_LENGTHEN_AT_MOST = 4


async def _lengthened(bundle: Bundle, sections: list[dict], targets: dict[int, int],
                      outline: str) -> AsyncIterator[dict]:
    """Short sections (`report.short_sections`) lengthened once by the writer; an answer that
    changes what was written, or adds nothing, is rejected."""
    report, req = _report(), bundle.request
    short = [i for i in report.short_sections(sections, targets)
             if sections[i].get("content") != FAILED_SECTION][:_LENGTHEN_AT_MOST]
    if not short:
        return
    material = _material_text(bundle) or prompt_request(req.text, 6000)
    gate = section_gate()

    async def one(index: int):
        content = str(sections[index].get("content") or "")
        prompt = report.lengthen_prompt(
            heading=str(sections[index]["heading"]), content=content,
            have=report.body_chars(content), want=targets[index], outline=outline,
            material=material)
        async with gate:
            return await _staged(bundle, None, lambda model: _messages(bundle, prompt, model),
                                 min(6000, targets[index] + len(content) // 2 + 800))

    doc_stages.note_trigger(bundle.usage, "repair", "short_sections")
    replies = await asyncio.gather(*(one(i) for i in short), return_exceptions=True)
    for index, reply in zip(short, replies, strict=True):
        if isinstance(reply, BaseException):
            log.info("lengthening %r failed: %r", sections[index]["heading"], reply)
            continue
        text, spent = reply
        _count(bundle, spent)
        before = str(sections[index].get("content") or "")
        # a figure appended after the prose stays last
        figure = re.search(r"\n\n!\[[^\]]*\]\([^)]*\)\s*$", before)
        prose = before[:figure.start()] if figure else before
        added = richtext.detach_tables(report.unwrap_json_prose(
            internal_words.strip_work_notes(text, request=req.text, document=True))).strip()
        # the prompt's 「절:」 label read back, as the first line or before a part it repeats
        added = report.cut_unfinished_tail(
            re.sub(r"(?m)^[ \t]*절[ \t]*[:：][ \t]*(?:\n|$)", "", added).strip())
        if not report.only_added(prose, added):
            log.info("lengthened %r not taken: existing text changed", sections[index]["heading"])
            continue
        # an added sentence holding a value the material does not give (a target, a day, a
        # threshold the writer set itself) goes, and one leaning on it with it
        added, unbacked = report.grounded_addition(
            prose, added, [material], request=req.text,
            worked="\n".join(str(s.get("content") or "") for s in sections) + "\n" + added)
        if unbacked:
            log.info("lengthening %r: %d added sentence(s) without backing cut: %s",
                     sections[index]["heading"], len(unbacked), unbacked[0][:80])
        if report.body_chars(added) < report.body_chars(prose) + 200:
            log.info("lengthened %r not taken", sections[index]["heading"])
            continue
        added = _cleaned(bundle, index, sections[index], added)
        sections[index]["content"] = added + (before[figure.start():] if figure else "")
        log.info("lengthened %r: %d → %d chars", sections[index]["heading"],
                 report.body_chars(before), report.body_chars(sections[index]["content"]))
        yield {"type": "section", "sectionId": sections[index]["id"],
               "heading": sections[index]["heading"],
               "content": report.shown_while_writing(sections[index]["content"]),
               "done": True}


def _slip_vocabulary(bundle: Bundle) -> str:
    """Text whose ideographs are the person's or a page's, never a writer's slip."""
    research = bundle.material.research
    return "\n".join([_material_text(bundle), *bundle.request.untrusted,
                      research.context if research is not None else ""])


#: paragraphs of one section sent back at most
_SLIPS_SENT_BACK = 6


async def _korean_again(bundle: Bundle, heading: str, body: str,
                        slipped: list[tuple[int, list[str]]]) -> str:
    """`body` with Chinese-slip paragraphs rewritten in Korean; an answer losing a number or
    citation is rejected."""
    report, req = _report(), bundle.request
    paragraphs = body.split("\n\n")
    given = _slip_vocabulary(bundle)

    async def again(i: int, slips: list[str]) -> tuple[int, str]:
        doc_stages.note_trigger(bundle.usage, "repair", "language_slip")
        try:
            text, spent = await _staged(
                bundle, "repair",
                # the paragraph alone, no material: only its words change
                lambda model: build_document_messages(
                    SessionKind.report, report._KOREAN_AGAIN_PROMPT.format(
                        heading=heading, words=", ".join(f"「{w}」" for w in slips[:8]),
                        paragraph=paragraphs[i][:4000]), request=req.text, model=model),
                min(2400, 200 + len(paragraphs[i])),
            )
        except _CAUGHT as exc:
            log.info("Korean rewrite of a paragraph in %r failed: %s", heading, exc)
            return i, paragraphs[i]
        _count(bundle, spent)
        text = internal_words.strip_tool_calls(text).strip()
        return i, text if report.korean_again(paragraphs[i], text, given) else paragraphs[i]

    for i, text in await asyncio.gather(*(again(i, w) for i, w in slipped[:_SLIPS_SENT_BACK])):
        if text != paragraphs[i]:
            log.info("paragraph %d of %r written again in Korean", i, heading)
        paragraphs[i] = text
    return "\n\n".join(paragraphs)


#: what a section no call could write says, in place of a blank heading
FAILED_SECTION = "_이 절은 쓰지 못했습니다. 이 절만 다시 써 달라고 요청해 주세요._"


def _cleaned(bundle: Bundle, index: int, section: dict, body: str) -> str:
    """Section as stored: trims, block repair, number/owner guards — code, never a rewrite."""
    report, request = _report(), bundle.request.text
    sections, doc_format = bundle.document.sections, bundle.spec.format
    prepass, sources = bundle.computed.prepass, bundle.material.sources
    document_context = bundle.material.document
    # 「[2309.06180]」 keyed by a file name or arXiv id: the source's number, so every later
    # check and the reference list see it
    body = citations.numbered_by_name(body, sources)
    # cut by code: model rewording invents content
    earlier = [str(s.get("content") or "") for s in sections[:index]]
    if doc_format is not None and doc_format.id == "minutes":
        # minutes state a decision, its discussion and the next meeting each in its own part
        earlier = []
    # reference lists exempt from prose number/owner guards
    is_reference = bool(report._REFERENCE_HEADING.search(str(section["heading"] or "")))
    trimmed: list[str] = []
    # a strong writer's sentences are its own: no code cut on a reading of 「restated」
    if not is_reference and not bundle.request.strong:
        body, trimmed = report.trim_restatements(
            body, earlier, keep_items=doc_format is not None and doc_format.lists == "gaejo",
            question=bool(report.QUESTION_HEADING.search(str(section["heading"] or ""))),
        )
    if trimmed:
        log.info("trimmed %d sentence(s) from %r: %s", len(trimmed), section["heading"],
                 trimmed[0][:80])
    clean, _ = hangul.read_back(report._without_own_heading(body, section["heading"]))
    # a script neither Korean nor the material's left after the writer's second try: the run goes
    clean = hangul.drop_foreign_runs(clean, _slip_vocabulary(bundle))[0]
    # a written-out picture that does not open is the writer's invention; a fence around
    # it (or around a table) taken off first, never left holding the table
    clean = pictures.drop_broken(richtext.unquote_tables(report.unfence_pictures(clean)))
    # section = level-two heading; subheadings below
    clean = report._FIGURE_MARK.sub(lambda m: f"\n\n{m.group(0)}\n\n", clean)
    clean = report.split_long_paragraphs(
        report.demote_subheadings(
            # fences onto own lines, then counted and paired
            report.balance_fences(report.unglue_blocks(report.repair_pipe_tables(
                report.split_glued_tables(clean))))
        )
    )
    clean = hangul.tidy_spacing(clean)
    if is_reference:
        return clean
    given_text = "\n".join([request, *document_context])
    clean = units.fix_magnitude_slips(units.fix_unit_labels(clean, given_text), given_text)
    clean = report.drop_kpi(report.drop_repeated_figures(clean))
    # owners and dates from request, material or source only
    clean = report._unsourced_owner_dates(
        clean,
        "\n".join(
            [request, *document_context, *[str(s.get("quote") or "") for s in sources or []]]
        ),
        prepass.bound_dates if prepass is not None and prepass.bound_dates else None,
    )
    # a row that restates a source action item holds that item's owner and day
    clean = action_rows.fix(clean, action_rows.items_of(document_context), request)
    today = report.local_today()
    computed = {str(d.get("date") or "") for d in (prepass.dates if prepass is not None else [])}
    if (doc_format is not None and doc_format.id == "minutes"
            and today.isoformat() not in computed):
        # minutes carry the memo's dates; the writer's today is none of them
        clean = report.blank_today(clean, "\n".join([request, *document_context]), today)
    if bundle.plan.unverified and index == 0:
        # stated at the head of the first section
        clean = report._UNVERIFIED_NOTE + "\n\n" + clean
    # 「A × B = C」 checked by arithmetic
    clean = report.fix_restated_amounts(
        report.fix_table_formulas(units.fix_written_sums(
            units.fix_written_arithmetic(clean), printed=[bundle.computed.values])),
        given_text,
    )
    # a formula a unit off and a profit its own figures do not leave: marked
    clean = units.mark_profit_contradictions(units.mark_slipped_formulas(clean))
    clean = report._grounded_figures(
        report.trim_table_echo(
            report.fix_point_units(
                report.undouble_words(
                    report.fix_percent_formulas(
                        report.fix_ledger_magnitudes(
                            report.fix_value_then_product(report.fix_products(clean)),
                            request,
                        )
                    )
                )
            )
        ),
        bundle.material.grounded,
    )
    # after the arithmetic fixes, so a mark never splits a formula they read
    clean = _unbacked_marked(
        clean, [given_text, *(report._source_text(row) for row in sources or [])],
        computed=bundle.computed.values or "", grounded=bundle.material.grounded,
        worked="\n".join(str(s.get("content") or "") for s in sections[:index]))
    return richtext.tidy_tables(clean)


def _unbacked_marked(text: str, evidence: list[str], *, computed: str, grounded: bool,
                     worked: str = "") -> str:
    """Unsourced percentages and money are marked, never blanked; money only when the material
    has no figures; an unstated fraction of a count is marked. `worked`: earlier sections whose formulas back results here."""
    report = _report()
    if not grounded:
        text = report._without_invented_money(text, evidence)
    text = report._without_fractional_counts(text, evidence)
    return report._without_invented_percents(text, [*evidence, computed], worked)


def _figure_says_more(made: dict, sections: list[dict], asked: bool,
                      own: dict | None = None) -> bool:
    """Whether a drawn figure is kept. A structure of fewer than four boxes is not. A comparison
    that only repeats one of the report's tables is not, unless the request asked for figures:
    then the figure stands and the table it repeats is taken out."""
    if diagrams.too_thin(made):
        return False
    report = _report()
    if not asked and own is not None and diagrams.repeated_list(
            made, str(own.get("content") or "")):
        # a flow naming the steps the section lists right beside it: one of them is enough
        # (asked for figures: both stay, the person wanted the figure)
        return False
    for section in sections:
        content = str(section.get("content") or "")
        for table in report._TABLE.finditer(content):
            if diagrams.repeats_table(made, table.group(0)):
                if not asked:
                    return False
                section["content"] = report.drop_table(content, table.group(0))
                return True
    return True


class Figures(Base):
    """Mermaid figures: writer-placed first, then the planner's."""

    name = "figures"
    kind = "model"
    reads = ("request", "plan.figures", "material", "document.sections")
    writes = ("document.sections",)

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        request, sections = req.text, bundle.document.sections
        # a mark written inside a table row stands after the table (its row would break it)
        for section in sections:
            if isinstance(section.get("content"), str):
                section["content"] = report.figure_marks_out_of_tables(section["content"])
        # planned on written sections; skipped for peer review, one-page 개조식, 회의록;
        # approved pictures kept
        draws_nothing = report._genre_rule(request).startswith("Genre: 학회 피어리뷰") or (
            (bundle.spec.settings.draws == "when-asked" or report.form_document(request))
            and not diagrams.asks_for_diagrams(instruction_part(request))
        )
        figure_cap = min(5, max(diagrams.MAX_FIGURES, len(sections) // 2 + 1))
        asked = diagrams.asks_for_diagrams(instruction_part(request))
        # writer-placed (〔그림〕) first; planner only looks at sections with none
        drawn = 0
        # labels and captions in the document's language (an English report: English ones)
        language = "en" if output_language.reads_english(
            "\n".join(str(s.get("content") or "") for s in sections)) else "ko"
        # drawn flowcharts: one figure per procedure; a numbered procedure shows every step
        flows: list[str] = []
        steps = diagrams.given_steps(instruction_part(request))
        for index, section in enumerate(sections):
            marks = report.figure_marks(str(section.get("content") or ""))
            for mark in marks:
                content = str(section.get("content") or "")
                again = mark["kind"] == "flow" and not diagrams.drop_repeated_flows(
                    [diagrams.Planned(index, "flow", mark["description"], mark["caption"])],
                    flows)
                if not mark["kind"] or draws_nothing or drawn >= figure_cap or again:
                    section["content"] = report.drop_figure(content, mark["mark"])
                    continue
                name = mark["caption"] or diagrams.FIGURES[mark["kind"]]
                progress = {"current": index + 1, "total": len(sections)}
                yield {"type": "step", "id": f"dia{index}", "label": f"{name} 그리는 중",
                       "status": "running", "progress": progress}
                try:
                    made, spent, png = await diagrams.make(
                        diagrams.Planned(index, mark["kind"], mark["description"],
                                         mark["caption"], context=content,
                                         document="\n\n".join(
                                             str(s.get("content") or "") for s in sections),
                                         steps=steps, language=language),
                        model=req.model, api_key=req.api_key, slide=False,
                    )
                except Exception as exc:  # noqa: BLE001 — the text stands without its figure
                    log.warning("placed figure %r not drawn: %s", name, exc)
                    section["content"] = report.drop_figure(content, mark["mark"])
                    yield {"type": "step", "id": f"dia{index}", "label": name,
                           "status": "error", "progress": progress}
                    continue
                _count(bundle, spent)
                if not _figure_says_more(made, sections, asked, section):
                    log.info("placed figure %r left out: it repeats the text", name)
                    section["content"] = report.drop_figure(content, mark["mark"])
                    yield {"type": "step", "id": f"dia{index}", "label": name,
                           "status": "done", "progress": progress}
                    continue
                content = str(section.get("content") or "")
                section["content"] = content.replace(
                    mark["mark"], report._figure_markdown(made, png), 1)
                drawn += 1
                if made.get("figure") == "flow":
                    flows.append(str(made.get("source") or ""))
                yield {"type": "step", "id": f"dia{index}", "label": name, "status": "done",
                       "progress": progress}
            if marks:
                yield {"type": "section", "sectionId": section["id"],
                       "heading": section["heading"], "content": section["content"],
                       "done": True}
        charted = 0
        async for event in _chart_tables(bundle, sections, language, draws_nothing):
            if event.get("type") == "section":
                charted += 1
            yield event
        has_figure = {
            i for i, section in enumerate(sections)
            if re.search(r"data:image/png|```mermaid", str(section.get("content") or ""))
        }
        eligible = [
            i
            for i, section in enumerate(sections)
            if i not in bundle.plan.figures and i not in has_figure
            and str(section.get("content") or "").strip() and not draws_nothing
        ]
        if drawn >= figure_cap:
            eligible = []
        planned, spent = await diagrams.plan(
            parts=[(str(s["heading"]), str(s.get("content") or "")) for s in sections],
            eligible=eligible,
            request=request,
            model=req.model,
            api_key=req.api_key,
            complete=report._complete,
            slide=False,
            # ~1 per 2 sections, 3–5, writer's counted
            limit=max(1, figure_cap - drawn),
            # 2 for 5+ sections, else 1
            at_least=max(0, (2 if len(sections) >= 5 else 1) - drawn - charted),
            wrap=lambda prompt: _messages(bundle, prompt),
            language=language,
        )
        _count(bundle, spent)
        # one figure per procedure: the writer's own flow is not drawn again
        planned = [dataclasses.replace(row, steps=steps) if row.figure == "flow" else row
                   for row in diagrams.drop_repeated_flows(planned, flows)]
        if not planned:
            log.info("report figures: none planned for %d eligible sections", len(eligible))
        for row in planned:
            section = sections[row.index]
            name = row.caption or diagrams.FIGURES[row.figure]
            progress = {"current": row.index + 1, "total": len(sections)}
            yield {
                "type": "step",
                "id": f"dia{row.index}",
                "label": f"{name} 그리는 중",
                "status": "running",
                "progress": progress,
            }
            try:
                made, spent, png = await diagrams.make(
                    row, model=req.model, api_key=req.api_key, slide=False)
            except Exception as exc:  # noqa: BLE001 — a section without its figure is still one
                log.warning("report figure %r not drawn: %s", name, exc)
                yield {
                    "type": "step",
                    "id": f"dia{row.index}",
                    "label": name,
                    "status": "error",
                    "progress": progress,
                }
                continue
            _count(bundle, spent)
            if not _figure_says_more(made, sections, asked, section):
                log.info("report figure %r left out: it repeats the text", name)
                yield {"type": "step", "id": f"dia{row.index}", "label": name,
                       "status": "done", "progress": progress}
                continue
            section["content"] = (f"{section['content'].rstrip()}\n\n"
                                  f"{report._figure_markdown(made, png)}")
            yield {
                "type": "step",
                "id": f"dia{row.index}",
                "label": name,
                "status": "done",
                "progress": progress,
            }
            yield {
                "type": "section",
                "sectionId": section["id"],
                "heading": section["heading"],
                "content": section["content"],
                "done": True,
            }
        if req.auto_image_model and not draws_nothing and illustrations.wanted(request):
            async for event in _illustrate(bundle, sections):
                yield event


async def _chart_tables(bundle: Bundle, sections: list[dict], language: str,
                        draws_nothing: bool) -> AsyncIterator[dict]:
    """A chart under each table of numbers over time or categories, drawn by code from the
    table's own values (no model writes a number); a table is charted once per report."""
    report, req = _report(), bundle.request
    if table_charts.declined(req.text) or (
            draws_nothing and not re.search(r"차트|그래프|chart|graph", req.text, re.I)):
        return
    if not (await settings_store.tools_config()).exec:
        # no code sandbox: no chart is drawn, so none is announced either
        return
    taken: set[str] = set()
    made = 0
    for index, section in enumerate(sections):
        if made >= table_charts.MAX_CHARTS:
            break
        if report._REFERENCE_HEADING.search(str(section.get("heading") or "")):
            continue
        content = str(section.get("content") or "")
        for chart in table_charts.find(content, request=req.text, english=language == "en",
                                       taken=taken):
            if made >= table_charts.MAX_CHARTS:
                break
            name, sid = chart.caption, f"chart{index}-{made}"
            progress = {"current": index + 1, "total": len(sections)}
            yield {"type": "step", "id": sid, "label": f"{name} 그리는 중",
                   "status": "running", "progress": progress}
            try:
                png = await chart_code.render(table_charts.code_for(chart))
            except Exception as exc:  # noqa: BLE001 — the table stands without its chart
                log.warning("table chart %r not drawn: %s", name, exc)
                yield {"type": "step", "id": sid, "label": name,
                       "status": "error", "progress": progress}
                continue
            markdown = table_charts.figure_markdown(chart, diagram_render.data_uri(png))
            section["content"] = table_charts.insert(str(section.get("content") or ""),
                                                     chart, markdown)
            made += 1
            yield {"type": "step", "id": sid, "label": name, "status": "done",
                   "progress": progress}
            yield {"type": "section", "sectionId": section["id"],
                   "heading": section["heading"], "content": section["content"], "done": True}


async def _illustrate(bundle: Bundle, sections: list[dict]) -> AsyncIterator[dict]:
    """Pictures the report draws for itself with a self-hosted model, after its diagrams."""
    report, req = _report(), bundle.request
    pictured = {
        i for i, section in enumerate(sections)
        if re.search(r"data:image/|```mermaid", str(section.get("content") or ""))
    }
    eligible = [i for i, section in enumerate(sections)
                if i not in pictured and i not in bundle.plan.figures
                and str(section.get("content") or "").strip()]
    planned, spent = await illustrations.plan(
        parts=[(str(s["heading"]), str(s.get("content") or "")) for s in sections],
        eligible=eligible,
        request=req.text,
        model=req.model,
        api_key=req.api_key,
        complete=report._complete,
        slide=False,
        wrap=lambda prompt: _messages(bundle, prompt),
        limit=1 if len(sections) < 5 else illustrations.MAX_PICTURES,
    )
    _count(bundle, spent)
    for row in planned:
        section = sections[row.index]
        name = row.caption or "이미지"
        progress = {"current": row.index + 1, "total": len(sections)}
        yield {"type": "step", "id": f"fig{row.index}", "label": f"{name} 그리는 중",
               "status": "running", "progress": progress}
        picture = await illustrations.draw(
            row, image_model=req.auto_image_model, api_key=req.api_key, aspect="4:3")
        if picture is None:
            yield {"type": "step", "id": f"fig{row.index}", "label": name, "status": "error",
                   "progress": progress}
            continue
        bundle.usage["inputTokens"] += picture.pop("_in", 0)
        bundle.usage["outputTokens"] += picture.pop("_out", 0)
        # appended as Markdown, as an approved picture is: every view and exporter reads it
        caption = str(picture.get("caption") or "").replace("]", " ")
        section["content"] = f"{section['content'].rstrip()}\n\n![{caption}]({picture['src']})"
        yield {"type": "step", "id": f"fig{row.index}", "label": name, "status": "done",
               "progress": progress}
        yield {"type": "section", "sectionId": section["id"], "heading": section["heading"],
               "content": section["content"], "done": True}


class Additions(Base):
    """Additions the draft left out (citations, endpoints, question set, tables, open comparison cells), never rewrites."""

    name = "additions"
    kind = "model"
    reads = ("request", "material", "computed.values", "document.sections")
    writes = ("document.sections",)

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        sections = bundle.document.sections
        material_text = _material_text(bundle)
        for index, addition in report.additions_needed(sections, req.text, material_text):
            try:
                amended, spent = await report._complete(
                    req.model,
                    [{"role": "user", "content": report._AMEND_PROMPT.format(
                        instruction=addition, content=sections[index]["content"]
                    )}],
                    req.api_key,
                    max_tokens=min(9000, 2 * len(sections[index]["content"]) + 1500),
                )
            except _CAUGHT as exc:
                log.info("amending %r failed: %s", sections[index]["heading"], exc)
                continue
            _count(bundle, spent)
            amended = richtext.detach_tables(report.unwrap_json_prose(amended)).strip()
            if report.only_added(sections[index]["content"], amended):
                sections[index] = {**sections[index], "content": amended}
            else:
                log.info("amendment of %r changed the text; kept the draft",
                         sections[index]["heading"])
        findings, sources = bundle.material.research, bundle.material.sources
        # references looked up when search is on; unfound marked, not removed
        if findings.searched:
            sections = await report._mark_unverified_references(sections)
        sections = report.add_missing_endpoints(sections, material_text)
        # person's material only, not search pages
        sections = report.carry_question_set(sections, bundle.material.given, req.text)
        # writer-rebuilt computed table replaced by the computed one
        if computed := bundle.computed.values:
            sections, replaced = calc.replace_tables(sections, computed)
            if replaced:
                log.info("replaced %d table(s) with the computed values", replaced)
        # open comparison cell (「배포 방식 명시 없음」) gets its own search
        if findings.searched and sources is not None:
            try:
                sections, spent = await report.fill_gaps_from_search(
                    sections, sources, model=req.judge, api_key=req.api_key
                )
                _count(bundle, spent, planner=True)
                yield {"type": "sources", "sources": sources}
            except Exception:  # noqa: BLE001 — the cells stay as written
                log.exception("gap search failed")
        bundle.document.sections = sections


class Normalize(Base):
    """All format mends in fixed order (verify repeats it), then list shape."""

    name = "normalize"
    reads = ("request", "material", "computed.settled", "computed.values",
             "computed.calc_status", "spec.format", "document.sections")
    writes = ("document.sections",)

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report = _report()
        sections = report.normalize_document(
            bundle.document.sections, settled=bundle.computed.settled,
            sources=bundle.material.sources, request=bundle.request.text,
            context=_material_text(bundle))
        if not bundle.material.grounded:
            sections = report.unmark_worked(sections, [
                bundle.request.text, *bundle.material.document,
                *(report._source_text(row) for row in bundle.material.sources or [])])
        sections = report.gaejo_body(sections, bundle.spec.format)
        sections = _figures_marked(bundle, sections)
        if bundle.spec.format_id in report.PLAIN_FORMATS or report.form_document(
                bundle.request.text):
            whole = "\n".join(str(s.get("content") or "") for s in sections)
            sections = [{**s, "content": report.plain_blocks(str(s.get("content") or ""), whole)}
                        for s in sections]
        bundle.document.sections = sections


#: calculation outcomes after which the writer worked figures out itself
UNCHECKED_CALC = ("timeout", "partial", "unavailable", "failed", "disputed")


def _figures_marked(bundle: Bundle, sections: list[dict]) -> list[dict]:
    """Marks what code finds in figures but cannot settle (every writer): a figure ten times a
    worked result, uncalculated own results (「(추정)」), a company-assumption label on ungiven figures."""
    person = "\n".join([bundle.request.text, bundle.material.given])
    known = "\n".join([person, bundle.computed.values or ""])
    unchecked = bundle.computed.calc_status in UNCHECKED_CALC
    whole = "\n".join(str(s.get("content") or "") for s in sections)
    report = _report()
    out = []
    for sec in sections:
        content = str(sec.get("content") or "")
        if not content or report._REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            out.append(sec)
            continue
        marked = units.label_assumptions(units.mark_scaled_restatements(content, whole), person)
        if unchecked:
            marked = units.label_estimates(marked, known)
        out.append({**sec, "content": marked} if marked != content else sec)
    return out


class TitleBlock(Base):
    """Purpose-shaped document head, filled only from the request."""

    name = "title-block"
    kind = "model"
    reads = ("request", "spec.format", "plan.title", "material.given", "computed.prepass")
    writes = ("document.head_block", "findings.head_fixed", "findings.client_problem")

    def skip(self, bundle: Bundle) -> str:
        return "" if bundle.spec.format is not None else "no document format"

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, prepass = _report(), bundle.request, bundle.computed.prepass
        # the agent's 지시 fills the head too (「작성자는 …로 적는다」, 「…께 올리는 보고」)
        given = "\n".join([_head_material(bundle),
                           *workspace_context.standing_of(req.trusted)]).strip()
        block, spent = await report.title_block_for(
            bundle.spec.format, req.text, bundle.plan.title, req.judge, req.api_key, given)
        bundle.usage["inputTokens"] += spent.get("inputTokens", 0)
        bundle.usage["outputTokens"] += spent.get("outputTokens", 0)
        usage_fields.add_cached(bundle.usage, spent)
        if prepass is not None and prepass.rfp and "rfp-client" in prepass.settings.head:
            # cover names the RFP's client, never a guess or the proposer
            head_fixed, client_problem = report_checks.client_head(
                block, prepass.rfp, f"{req.text}\n{given}")
            bundle.findings.head_fixed = head_fixed
            bundle.findings.client_problem = client_problem
            block = head_fixed or block
        if output_language.reads_english("\n".join(
                str(s.get("content") or "") for s in bundle.document.sections)):
            # an English document's head in English: 「Date」, 「Location」, 「[Location]」
            block = doc_formats.in_english(block) or block
        block = report_checks.minutes_head(block, prepass, report.local_today()) or block
        if prepass is not None and "meeting-date" in prepass.settings.head:
            # an empty 회의명·장소·참석자 or a clockless 일시 the memo gives, by code
            block = meeting_memo.fill_head(block, _meeting_given(bundle)) or block
        bundle.document.head_block = block
        yield {"type": "titleBlock", "titleBlock": block}


# ── checks: find, repair, find again ─────────────────────────────────────


def checks_of(bundle: Bundle) -> tuple[list, list]:
    """Verify and format code checks as functions, rebuilt per request (`runs.REBUILT`)."""
    report, req = _report(), bundle.request
    settled, prepass = bundle.computed.settled, bundle.computed.prepass
    judge = req.judge
    run_checks = list(checks.CODE_CHECKS)
    if not _records_meeting(bundle):
        # minutes keep 「미정」 owners the meeting left open; other documents name a department
        run_checks.append(checks.owner_cells)
    # judge reads figure sentences only when not the writer (writer over-flags itself)
    if req.outline_model and settled:
        run_checks.append(checks.judge_figures(req.outline_model, req.api_key))
    # web check of writer knowledge; judge works each assessment item
    if bundle.material.web_search:
        run_checks.append(fact_check.web_facts(judge, req.api_key))
    run_checks.append(fact_check.solve_questions(judge, req.api_key))
    format_checks = report_checks.checks(prepass)
    run_checks.extend(format_checks)
    # judged format checks: one call each, shown, never rewritten
    run_checks.extend(report_checks.model_checks(
        prepass, complete=report._complete, judge=judge, api_key=req.api_key))
    if prepass is None and bundle.spec.settings.rules and judge:
        # 검토 규칙 judged with or without a pre-pass
        run_checks.append(report_checks.judge_rules(bundle.spec.settings.rules,
                                                    report._complete, judge, req.api_key))
    # 서식 structure rules: shown, never rewritten
    run_checks.extend(report_checks.structure_checks(bundle.spec.settings))
    return run_checks, format_checks


def _rebuild_checks(bundle: Bundle) -> None:
    bundle.findings.checks, bundle.findings.format_checks = checks_of(bundle)


runs.REBUILT["checks-plan"] = _rebuild_checks


class ChecksPlan(Base):
    """Verify-stage checks, attached check skills, settled rows mended."""

    name = "checks-plan"
    reads = ("request", "computed", "material.web_search", "findings.client_problem",
             "document.sections")
    writes = ("document.sections", "findings.checks", "findings.format_checks",
              "findings.before", "findings.check_keys", "findings.traced")

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report, req, found = _report(), bundle.request, bundle.findings
        settled = bundle.computed.settled
        bundle.document.sections = [
            sec if report._REFERENCE_HEADING.search(str(sec.get("heading") or ""))
            else {**sec, "content": key_figures.mend_rows(str(sec.get("content") or ""),
                                                          settled)}
            for sec in bundle.document.sections
        ]
        found.checks, found.format_checks = checks_of(bundle)
        if found.client_problem:
            found.before.append("client_name")
        # every value traces to given/computed, else blank; skills before and after verify
        keys = req.check_keys
        if keys is None:
            template = design_templates.get(req.template_id)
            keys = check_skills.attached(
                template_checks=template.check_skills if template else (),
                specs=req.skill_specs)
        found.check_keys = tuple(keys)
        found.traced = check_skills.Outcome("")


class MinutesRepair(Base):
    """Minutes repair: 출처/비고 on action rows, bound dues, no dates without a meeting date, owners/quantities."""

    name = "minutes-repair"
    reads = ("request", "material.given", "material.parts", "computed.prepass",
             "document.sections")
    writes = ("document.sections", "findings.before")

    def skip(self, bundle: Bundle) -> str:
        if not bundle.spec.settings.has_stage(self.name):
            return "not set for this document"
        return "" if bundle.computed.prepass is not None else "no pre-pass"

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        prepass, before = bundle.computed.prepass, bundle.findings.before
        known = f"{bundle.request.text}\n{bundle.material.given}"
        sections, widened = report_checks.minutes_columns(bundle.document.sections,
                                                          prepass.dates)
        before += ["minutes_columns"] * widened
        # one meeting, no mail: a 출처 column of 「회의」 on every row says nothing
        sections, _ = report_checks.minutes_one_source(sections, prepass.dates)
        # 「미정(사유)」: reason to 비고 by code, so no rewrite reads it as an owner
        sections, _ = report_checks.minutes_deferred(sections)
        sections, filled = report_checks.minutes_due_fill(sections, prepass.dates)
        sections = report_checks.minutes_head_day(sections, bundle.document.head_block, prepass)
        # a column the memo never names and no cell fills (「납기 | 미정」)
        sections, blank = report_checks.minutes_blank_columns(sections, known)
        before += ["minutes_blank_column"] * blank
        before += ["minutes_due"] * filled
        if prepass.undated:
            # no meeting date: nothing dated as the meeting's
            sections, undated = report_checks.minutes_undated(sections, prepass.dates, known)
            before += undated
        # 「오전 10시」 for the memo's bare 「10시」: the 오전 off by code, the clock kept
        sections, _ = stated_meeting.bare_clocks(sections, _meeting_given(bundle))
        # owners/quantities repaired by code, rechecked after verify rewrites
        repaired, ungrounded = report_checks.minutes_grounding(sections, known)
        before += ungrounded
        bundle.document.sections = settled_sections(sections, repaired, [known])


def settled_sections(before: list[dict], after: list[dict], evidence: list[str]) -> list[dict]:
    """Sections a code guard repaired, its value blanks and emptied blocks undone."""
    from app.services import value_guard

    out = []
    whole = "\n".join(str(row.get("content") or "") for row in before)
    for old, new in zip(before, after, strict=True):
        a, b = str(old.get("content") or ""), str(new.get("content") or "")
        out.append({**new, "content": value_guard.settle(
            a, b, value_guard.Evidence.of(evidence, answer=a, worked=whole)).text}
            if a != b else new)
    return out


def _person_given(bundle: Bundle) -> str:
    """What the person gave: request, files, pasted text, card answers, agent instructions;
    none of the pipeline's own blocks (settled figures under model-made names, notes, pages)."""
    mat = bundle.material
    # minutes: the memo typed as the request, though its amounts alone made the material
    asked = (meeting_memo.of_request(bundle.request.text)
             if bundle.spec.settings.date_base == "meeting" else "")
    return "\n".join([
        *([asked] if asked and asked not in (mat.given or "") else []),
        mat.given or ("" if asked else bundle.request.text),
        *(p.text for p in mat.parts if p.origin in ("attachment", "pasted", "answer")),
        *(p.text for p in mat.trusted if p.origin == "trusted"),
    ])


def _meeting_given(bundle: Bundle) -> str:
    """What the person gave of the meeting: request, files, pasted text, card answers, and the
    instructions' lines asking for a mail; no skills or other instructions (a skill's 「메일」,
    「다음 회의 (일시·장소·예정 안건)」 are no memo's)."""
    mat = bundle.material
    standing = workspace_context.standing_of([p.text for p in mat.trusted])
    # a memo typed as the request is the meeting even when its amounts alone made the material
    asked = meeting_memo.of_request(bundle.request.text)
    return "\n".join([
        *([asked] if asked and asked not in (mat.given or "") else []),
        *([given] if (given := _meeting_material(bundle) if mat.given else "")
          and given not in asked else []),
        *(p.text for p in mat.parts if p.origin in ("attachment", "pasted", "answer")),
        *stated_meeting.mail_lines(standing),
    ])


def _doc(bundle: Bundle) -> verify.Doc:
    return verify.Doc(bundle.document.sections, _material_text(bundle), bundle.request.text,
                      list(bundle.material.sources or []), bundle.computed.settled,
                      bundle.computed.conflicts, _person_given(bundle), _meeting_given(bundle))


class FormatFind(Base):
    """Format code checks found once before repair (for the record)."""

    name = "format-find"
    kind = "check"
    reads = ("findings.format_checks", "document.sections", "material", "computed")
    writes = ("findings.before",)

    def skip(self, bundle: Bundle) -> str:
        return "" if bundle.findings.format_checks else "the format has no code checks"

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        first, _ = await verify.find(_doc(bundle), bundle.findings.format_checks)
        bundle.findings.before += [f.code for f in first]


def keep_blanks(before: list[dict], after: list[dict], traced: Any) -> list[dict]:
    """`after` with values grounding blanked kept blank where a repair wrote them back."""
    blanked = {(str(f.get("text") or "").strip(), str(f.get("placeholder") or ""))
               for f in (getattr(traced, "found", None) or [])}
    blanked = {(text, mark) for text, mark in blanked
               if mark and len(text) >= 2 and re.search(r"\d", text)}
    if not blanked:
        return after
    old = {str(row.get("heading") or ""): str(row.get("content") or "") for row in before}
    out = []
    for row in after:
        content = str(row.get("content") or "")
        was = old.get(str(row.get("heading") or ""), "")
        mended = content
        for text, mark in blanked:
            if text in mended and text not in was:
                mended = mended.replace(text, mark)
        if mended != content:
            log.info("verify wrote back blanked values in %r", logs.safe(row.get("heading")))
        out.append({**row, "content": mended} if mended != content else row)
    return out


#: a request asking for unconfirmed points to be marked: 「확인 못 한 건 확인 필요로 표시해 줘」
_MARKS_ASKED = re.compile(
    r"확인\s{0,2}필요[^\n]{0,12}(?:표시|표기|적어|달아|붙여)|(?:표시|표기)[^\n]{0,12}확인\s{0,2}필요"
    r"|(?:미확인|확인\s{0,2}(?:못|안)\s{0,2}(?:한|된))[^\n]{0,24}(?:표시|표기)")
_MARK = "(확인 필요)"


def mark_unsettled(sections: list[dict], still: list) -> list[dict]:
    """Sections with 「(확인 필요)」 after each sentence a model check left unsettled (a web
    claim, a judged figure), once each; table rows and marked sentences stay as they are."""
    out = [dict(sec) for sec in sections]
    for f in still:
        if getattr(f, "auto", True) or not f.sentence or not 0 <= f.section < len(out):
            continue
        sentence = f.sentence.rstrip()
        content = str(out[f.section].get("content") or "")
        if sentence.lstrip().startswith("|") or sentence not in content or _MARK in sentence:
            continue
        at = content.find(sentence) + len(sentence)
        if content[at:at + len(_MARK) + 2].lstrip().startswith(_MARK):
            continue
        body = sentence
        tail = ""
        while body and body[-1] in ".!?。":
            tail = body[-1] + tail
            body = body[:-1]
        content = content.replace(sentence, f"{body} {_MARK}{tail}", 1)
        out[f.section]["content"] = content
    return out


def mark_policy(sections: list[dict], still: list, doc: verify.Doc | None = None
                ) -> list[dict]:
    """Sections with 「(확인 필요)」 on sentences or cells stating a limit, approval, rule
    (`stated_policy`) or weekday (`stated_days`) the material does not; with `doc`, re-read over the current sections."""
    out = [dict(sec) for sec in sections]
    standing = [(f.section, f.sentence, stated_policy.untraced(f.sentence, ""))
                for f in still if getattr(f, "code", "") == "unsourced_policy"]
    if doc is not None:
        material, quotes = checks.policy_material(doc)
        refs = _report()._REFERENCE_HEADING
        standing += stated_policy.findings(out, material, refs, quotes)
        standing += stated_days.findings(out, material, refs)
    for index, sentence, said in standing:
        if not 0 <= index < len(out):
            continue
        content = str(out[index].get("content") or "")
        # a sentence an earlier check already marked reads one mark (「[1] (확인 필요)」)
        out[index]["content"] = value_guard.tidy_marks(stated_policy.mark(content, sentence, said))
    return out


#: a number-binding finding's own words: 「「14달」은 자료에서 「납기 2주」의 값일 수 있다」
_BOUND = re.compile(r"^「(?P<n>[^」]{1,24})」은 자료에서 「(?P<b>[^」]{0,80})」")


def bound_token(finding: Any, evidence: str) -> str:
    """The value with its unit a number-binding finding names (spaces out), when its sentence
    has it and code confirms it is in none of the evidence; else "" (the judge's reading is
    then shown, never acted on)."""
    m = _BOUND.match(str(getattr(finding, "why", "") or ""))
    digits = re.search(r"\d[\d,.]*", m.group("n")) if m else None
    if not m or not digits:
        return ""
    number = digits.group(0).rstrip(",.")
    unit = m.group("n")[digits.end():].strip()
    tail = re.escape(unit) if unit else r"[가-힣%]{1,2}"
    hit = re.search(rf"(?<![\d,.]){re.escape(number)}\s?{tail}", finding.sentence or "")
    if not hit:
        return ""
    token = re.sub(r"\s+", "", hit.group(0))
    squeezed = re.sub(r"\s+", "", evidence or "").replace(",", "")
    # the shortest reading of the value: 「14달」 of 「14달은」
    if any(token[:k].replace(",", "") in squeezed for k in range(len(number) + 1, len(token) + 1)):
        return ""
    return token if unit else token[:len(number) + 1]


def bound_repair(finding: Any, token: str) -> Any:
    """A confirmed number-binding finding as a repair item: wrong while `token` stands, the
    source's own value for that place as evidence."""
    m = _BOUND.match(str(getattr(finding, "why", "") or ""))
    return dataclasses.replace(
        finding, auto=True, still=lambda s: token in re.sub(r"\s+", "", s),
        evidence=f"자료에서 이 숫자 자리의 값: 「{m.group('b')}」" if m else "")


class Verify(Base):
    """Find, repair once, find again; leftovers reported, never passed off."""

    name = "verify"
    kind = "check"
    reads = ("request", "material", "computed", "findings.checks", "document.sections")
    writes = ("document.sections", "findings.still", "findings.after")

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report, req = _report(), bundle.request
        settled, sources = bundle.computed.settled, bundle.material.sources
        context_text = _material_text(bundle)
        still: list[verify.Finding] = []
        before = list(bundle.document.sections)
        try:
            bundle.document.sections, still, spent = await verify.verify_and_repair(
                _doc(bundle),
                bundle.findings.checks,
                # the repair stage's upper model when the turn has one
                complete=_repair_complete(bundle),
                # a strong writer's sentences are repaired by the writer, never a weaker model
                model=req.reviser,
                api_key=req.api_key,
                clean=lambda s: units.fix_written_sums(units.fix_written_arithmetic(s)),
                normalize=lambda secs: report.normalize_document(
                    secs, settled=settled, sources=sources, request=req.text,
                    context=context_text
                ),
            )
            _count(bundle, spent, planner=True)
        except Exception:  # noqa: BLE001 — the sentences stay as written; the gate reports them
            log.exception("verify stage failed")
        bundle.document.sections = keep_blanks(before, bundle.document.sections,
                                               bundle.findings.traced)
        # a cell still giving an item another item's attribute says the material lacks it
        bundle.document.sections, unbound = item_claims.settled(bundle.document.sections,
                                                                _person_given(bundle))
        if unbound:
            log.info("cells holding another item's attribute set to 자료 없음: %d", unbound)
        disputed = [f for f in still if f.code == "fact" and not f.auto]
        if disputed and req.strong:
            # the web check's contradictions go back to the strong writer once, evidence
            # attached; it fixes the sentence or keeps it when the page is about something else
            try:
                bundle.document.sections, unfixed, spent = await verify.repair(
                    _doc(bundle), [dataclasses.replace(f, auto=True) for f in disputed],
                    complete=_repair_complete(bundle), model=req.reviser, api_key=req.api_key)
                _count(bundle, spent, planner=True)
                kept = {(f.section, f.sentence) for f in unfixed}
                still = [f for f in still if f not in disputed
                         or (f.section, f.sentence) in kept]
            except Exception:  # noqa: BLE001 — the sentences stay; they are marked below
                log.exception("hand-back of web disputes failed")
        # a judged figure code still finds at odds with a settled figure is fixed once, by the
        # writer when strong and by the planner otherwise, and marked if it stands
        confirmed = [f for f in still if not f.auto and f.code == "judged_figure"
                     and f.still is not None and f.still(f.sentence)]
        # a number a judge read as another item's whose value with its unit is in none of the
        # evidence goes the same way (「납기 14달」 against the source's 「납기 2주」)
        evidence = "\n".join([context_text, bundle.computed.values,
                              *(str(getattr(x, "value", "")) for x in settled or [])])
        bound = {id(f): token for f in still if not f.auto and f.code == "number_binding"
                 and (token := bound_token(f, evidence))}
        confirmed += [f for f in still if id(f) in bound]
        if confirmed:
            try:
                bundle.document.sections, unfixed, spent = await verify.repair(
                    _doc(bundle), [bound_repair(f, bound[id(f)]) if id(f) in bound
                                   else dataclasses.replace(f, auto=True) for f in confirmed],
                    complete=_repair_complete(bundle), model=req.reviser, api_key=req.api_key,
                    clean=lambda s: units.fix_written_sums(units.fix_written_arithmetic(s)))
                _count(bundle, spent, planner=True)
                kept = {(f.section, f.sentence) for f in unfixed}
                still = [f for f in still if f not in confirmed
                         or (f.section, f.sentence) in kept]
            except Exception:  # noqa: BLE001 — the sentences stay; they are marked below
                log.exception("repair of confirmed judged figures failed")
            confirmed = [f for f in confirmed if f in still]
        if (pre := bundle.computed.prepass) is not None and pre.musts and not req.strong:
            # a recommendation still against the must-have matrix: the code's verdict instead;
            # a strong writer's recommendation stands, the finding reported
            bundle.document.sections, still = report_checks.settle_verdict(
                bundle.document.sections, still, pre.musts, pre.scores)
        if _MARKS_ASKED.search(req.text or ""):
            # the person asked for unconfirmed points to be marked: a sentence a check found at
            # odds with the sources and no rule could settle is marked where it stands
            bundle.document.sections = mark_unsettled(bundle.document.sections, still)
        elif disputed or confirmed:
            # a sentence a web page contradicts, or a figure code still finds wrong, standing,
            # is marked for the reader whatever the request said
            bundle.document.sections = mark_unsettled(
                bundle.document.sections, [f for f in still if f.code == "fact"] + confirmed)
        # a limit, approval, rule or weekday the material only asks about or never gives,
        # standing after its repair, is marked where it stands whatever the writer
        bundle.document.sections = mark_policy(bundle.document.sections, still, _doc(bundle))
        pre = bundle.computed.prepass
        if pre is not None and "minutes-rows" in pre.settings.code_checks:
            # unsourced meeting length, month part, open question or ownerless row after repair:
            # marked for a strong writer, else removed
            doc = _doc(bundle)
            bundle.document.sections = report_checks.settle_unsourced(
                bundle.document.sections, doc.memo or doc.given or doc.material,
                strong=req.strong)
        bundle.findings.still = still
        format_codes = set(report_checks.LABELS)
        bundle.findings.after += [f.code for f in still if f.code in format_codes]


class MinutesReground(Base):
    """Minutes owner/quantity repair after verify rewrites; second-pass leftovers stay."""

    name = "minutes-reground"
    kind = "check"
    reads = ("request", "material.given", "material.parts", "computed.prepass",
             "document.sections", "document.head_block")
    writes = ("document.sections", "findings.after")

    def skip(self, bundle: Bundle) -> str:
        if not bundle.spec.settings.has_stage(self.name):
            return "not set for this document"
        return "" if bundle.computed.prepass is not None else "no pre-pass"

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        known = f"{bundle.request.text}\n{bundle.material.given}"
        # a due the checks blanked to 「[기한]」 gets the material's date back
        sections, _ = report_checks.minutes_due_fill(bundle.document.sections,
                                                     bundle.computed.prepass.dates, blanked=True)
        sections, again = report_checks.minutes_grounding(sections, known)
        if again:
            sections, left = report_checks.minutes_grounding(sections, known)
            bundle.findings.after += left
        sections = settled_sections(bundle.document.sections, sections, [known])
        # prose calling a deadline open that its action row dates from the memo
        sections, _ = report_checks.minutes_open_due(sections, bundle.computed.prepass.dates)
        if "minutes-rows" in bundle.computed.prepass.settings.code_checks:
            # what the memo never says, written again by a repair after the verify settle
            sections = report_checks.settle_unsourced(sections, _meeting_given(bundle),
                                                      strong=bundle.request.strong)
        # false absences (day, clock, place, 「다음 회의」 deadline), changed decision values,
        # duplicate rows, stale counts
        memo = _meeting_given(bundle)
        sections, _ = meeting_memo.false_absences(sections, memo)
        sections, _ = meeting_memo.false_dues(sections, memo)
        sections, _ = meeting_memo.decided_values(sections, memo)
        sections, _ = meeting_memo.dedupe_rows(sections)
        # a count before a table or list that rows dropped above left behind
        sections, _ = meeting_memo.counted(sections)
        # the memo's lines pasted as they stand, a phrase said over and over, a marker alone
        sections, _ = meeting_memo.settle_copies(sections, memo, strong=bundle.request.strong)
        sections, _ = meeting_memo.bare_marks(sections)
        # a date's weekday flag said once, and a 「확인 필요:」 line a marked row already holds
        sections, _ = meeting_memo.restated_checks(sections)
        sections, _ = weekdays.flag_once(sections)
        # the meeting held told in the past; what comes next stays ahead
        bundle.document.sections, _ = meeting_tense.held(sections, _report()._REFERENCE_HEADING)


class FormatAmend(Base):
    """Required format content added (one amendment each), rechecked; missing RFP client counted."""

    name = "format-amend"
    kind = "model"
    reads = ("request", "material.given", "computed", "document", "findings.client_problem",
             "findings.head_fixed")
    writes = ("document.sections", "findings.after", "findings.added_before",
              "findings.added_after")

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report, req, found = _report(), bundle.request, bundle.findings
        if found.client_problem and found.head_fixed is None:
            found.after.append("client_name")
        prepass, sections = bundle.computed.prepass, bundle.document.sections
        if prepass is None:
            return
        for amendment in report_checks.amendments(
            prepass, sections, bundle.material.given, req.text, bundle.computed.conflicts,
            bundle.document.head_block
        ):
            found.added_before.append(amendment.code)
            index = amendment.section
            content = str(sections[index].get("content") or "")
            if amendment.report_only:
                pass
            elif amendment.append:
                sections[index] = {**sections[index],
                                   "content": content.rstrip() + "\n\n" + amendment.append}
            else:
                doc_stages.note_trigger(bundle.usage, "repair", f"format:{amendment.code}")
                try:
                    amended, spent = await _staged(
                        bundle, "repair",
                        lambda _model, amendment=amendment, content=content: [
                            {"role": "user", "content": report._AMEND_PROMPT.format(
                                instruction=amendment.instruction, content=content)}],
                        min(9000, 2 * len(content) + 1500))
                    _count(bundle, spent)
                    amended = richtext.detach_tables(report.unwrap_json_prose(amended)).strip()
                    if report.only_added(content, amended):
                        sections[index] = {**sections[index], "content": amended}
                except _CAUGHT as exc:
                    log.info("amendment %s failed: %s", amendment.code, exc)
            if amendment.missing(sections):
                found.added_after.append(amendment.code)


class CareerPeriods(Base):
    """Periods in one format, for readers and ATS."""

    name = "career-periods-tidy"
    reads = ("document.sections",)
    writes = ("document.sections",)

    def skip(self, bundle: Bundle) -> str:
        return "" if bundle.spec.settings.has_stage(self.name) else "not set for this document"

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        bundle.document.sections, tidied = report_checks.tidy_periods(bundle.document.sections)
        if tidied:
            log.info("career periods written one way: %d", tidied)


class PageLimit(Base):
    """Page limit on rendered body: 개조식 over limit condensed, proposal over limit reported."""

    name = "page-limit"
    kind = "model"
    reads = ("request", "spec", "plan.title", "material.given", "computed.prepass",
             "document")
    writes = ("document.sections", "findings.added_before", "findings.added_after",
              "findings.pages_note")

    def skip(self, bundle: Bundle) -> str:
        return "" if bundle.spec.settings.has_stage(self.name) else "not set for this document"

    async def apply(self, bundle: Bundle, ctx: Context) -> None:
        report, req, found = _report(), bundle.request, bundle.findings
        doc_format, process = bundle.spec.format, bundle.spec.settings
        limit = (report_checks.page_limit(process, req.text, bundle.material.given)
                 if bundle.computed.prepass is not None or process.structure.page_limit
                 else None)
        if not limit:
            return
        title, sections = bundle.plan.title, bundle.document.sections
        shown_block, design_tokens = bundle.document.head_block, req.design_tokens
        # 개조식: both exported files through 붙임 and 「끝.」; longer counts
        by_hwpx = bool(process.structure.page_limit)

        async def counted(rows: list[dict]) -> tuple[int | None, str]:
            body = report.gaejo_body(rows, doc_format)
            if by_hwpx:
                hwpx, pdf = await report_checks.body_pages(title, body, shown_block,
                                                           design_tokens)
            else:
                hwpx, pdf = None, await report_checks.page_count(
                    title, body, shown_block, design_tokens)
            note = " · ".join(f"{name} {n}페이지" for name, n in (("HWPX", hwpx), ("PDF", pdf))
                              if n)
            return max(hwpx or 0, pdf or 0) or None, note

        pages, counts = await counted(sections)
        if pages and pages > limit and not by_hwpx:
            # over RFP limit: reported, not cut — proposer's call
            found.added_before.append("page_over")
            found.added_after.append("page_over")
            found.pages_note = f"본문 분량({counts}) / 제한 {limit}페이지"
        elif pages and pages > limit:
            found.added_before.append("page_over")
            # ≤2 rounds; round not shortening (or losing a number) dropped
            for _ in range(report_checks.CONDENSE_ROUNDS):
                condensed = await report_checks.condense(
                    sections, pages=pages, limit=limit, complete=report._complete,
                    model=req.model, api_key=req.api_key, usage=bundle.usage,
                )
                again, again_counts = await counted(condensed)
                if again and again < pages:
                    sections = condensed
                    pages, counts = again, again_counts
                if pages <= limit:
                    break
            if pages > limit:
                found.added_after.append("page_over")
            found.pages_note = f"본문 분량({counts}) / 요청 {limit}페이지"
        elif pages:
            found.pages_note = f"본문 분량({counts}) / 요청 {limit}페이지"
        bundle.document.sections = sections


class FormatStep(Base):
    """Format check record: found before repair → left after."""

    name = "format-step"
    reads = ("findings",)
    writes = ()

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        f = bundle.findings
        traced = f.traced if f.traced is not None else check_skills.Outcome("")
        if not (f.format_checks or f.added_before or f.pages_note or traced.found):
            return
        before, after = f.before, f.after
        record = report_checks.summary(before + f.added_before, after + f.added_after)
        if traced.found:
            record = " · ".join(x for x in (traced.summary, record) if x)
        yield {
            "type": "step", "id": "format_checks",
            "label": "템플릿 검사: 문제 없음" if not before and not f.added_before
            else f"템플릿 검사 {len(before) + len(f.added_before)}건 → 수정 후 "
                 f"{len(after) + len(f.added_after)}건",
            "status": "error" if after or f.added_after else "done",
            "detail": " · ".join(x for x in (record, f.pages_note) if x)[:1500],
        }


#: the request asking unconfirmed points to be marked in the text
_ASKS_MARKS = re.compile(
    r"확인\s{0,2}(?:이\s{0,2})?필요[^\n]{0,20}(?:표시|적|달|남겨|밝혀)"
    r"|(?:확인|검증)(?:하지\s{0,2}못한|\s{0,2}못\s{0,2}한|되지\s{0,2}않은|\s{0,2}안\s{0,2}된)"
    r"[^\n]{0,30}(?:표시|구분|밝혀|적어)")


def mark_web_disputes(sections: list[dict], still: list, request: str) -> int:
    """Sentences the web check found contradicted, still standing after the repair, marked
    「(확인 필요)」 in the text when the request asked unconfirmed points to be marked.
    Returns how many were marked."""
    if not _ASKS_MARKS.search(instruction_part(request or "")):
        return 0
    marked = 0
    for x in still:
        if x.code != "fact" or not 0 <= x.section < len(sections):
            continue
        content = sections[x.section].get("content")
        sentence = x.sentence.strip()
        if not isinstance(content, str) or not sentence or sentence not in content:
            continue
        at = content.index(sentence) + len(sentence)
        if value_guard.MARK in sentence or content[at:at + 12].lstrip().startswith(
                value_guard.MARK):
            continue
        body = sentence.rstrip(".。 ")
        end = content.index(sentence) + len(body)
        sections[x.section] = {**sections[x.section],
                               "content": f"{content[:end]} {value_guard.MARK}{content[end:]}"}
        marked += 1
    return marked


#: quality findings on a table's or figure's shape, mended by code and read again
_SHAPE_CODES = frozenset({"pipe_rows_not_a_table", "stray_caption", "table_without_caption",
                          "table_rows", "unmentioned"})
#: a header-only table still standing after the mend, marked under the table
_EMPTY_TABLE_MARK = "(확인 필요: 이 표에는 값이 없습니다)"


def _markdown(sec: dict) -> bool:
    return (isinstance(sec.get("content"), str)
            and str(sec.get("format") or "markdown") == "markdown"
            and not _report()._REFERENCE_HEADING.search(str(sec.get("heading") or "")))


def _rows_marked(body: str) -> str:
    """A header-only table marked once under its rule."""
    lines = body.split("\n")
    out: list[str] = []
    for i, line in enumerate(lines):
        out.append(line)
        header = i >= 1 and lines[i - 1].lstrip().startswith("|")
        rule = re.match(r"^\s*\|?\s*:?-{2,}", line) and header
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        after = next((ln.strip() for ln in lines[i + 1:] if ln.strip()), "")
        if rule and not nxt.startswith("|") and after != _EMPTY_TABLE_MARK:
            out += ["", _EMPTY_TABLE_MARK]
    return "\n".join(out)


def mend_shapes(sections: list[dict], findings: list[dict], *, gaejo: bool = False) -> list[dict]:
    """Code-only mend of broken table/figure shape: rebuild pipe tables (`table_mend.rebuild`),
    caption tables, point at unnamed tables/figures, turn stray pipe lines into items, mark
    header-only tables. `Quality` re-reads the result."""
    report = _report()
    codes = {x["code"] for x in findings}
    if not codes & _SHAPE_CODES:
        return sections
    out = [{**sec, "content": table_mend.rebuild(sec["content"])} if _markdown(sec) else sec
           for sec in sections]
    if out != sections or codes & {"table_without_caption", "stray_caption"}:
        out = report.caption_figures_and_tables(out)
    again = quality_gate.report_findings(out)
    for x in again:
        if x["code"] != "unmentioned":
            continue
        for index, sec in enumerate(out):
            if _markdown(sec) and (cited := table_mend.cite(
                    sec["content"], x["where"], str(sec.get("heading") or ""),
                    gaejo=gaejo)) != sec["content"]:
                out[index] = {**sec, "content": report.fix_number_particles(cited)}
                break
    loose = any(x["code"] == "pipe_rows_not_a_table" for x in again)
    for index, sec in enumerate(out):
        if not _markdown(sec):
            continue
        body = table_mend.flatten(sec["content"]) if loose else sec["content"]
        if any("만 있고 행이 없다" in gap for gap in table_integrity.problems(body, "")):
            body = _rows_marked(body)
        if body != sec["content"]:
            out[index] = {**sec, "content": body}
    return out


class Quality(Base):
    """Final read for reader-facing defects, reported in steps and log; then the document goes out."""

    name = "quality"
    reads = ("material", "computed.settled", "document", "findings", "spec.format")
    writes = ("findings.quality", "document.sections")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, f = _report(), bundle.findings
        # verbatim repeat of an earlier section's line dropped from the later one
        sections, repeated = lint.drop_repeats(bundle.document.sections)
        if repeated:
            log.info("dropped %d repeated line(s) across sections", len(repeated))
            bundle.document.sections = sections
        material = _material_text(bundle)
        # amounts scaled twice go back to the material's form before the read
        restored = [
            {**s, "content": units.restore_material_scale(str(s.get("content") or ""), material)}
            if isinstance(s.get("content"), str) else s
            for s in sections
        ]
        if restored != sections:
            log.info("restored double-scaled amounts to the material's form")
            sections = bundle.document.sections = restored
        if mark_web_disputes(sections, f.still, bundle.request.text):
            bundle.document.sections = sections
        format_codes = set(report_checks.LABELS)

        def read(secs: list[dict]) -> list[dict]:
            found = quality_gate.report_findings(secs, material, bundle.computed.settled)
            for sec in secs:
                for gap in table_integrity.problems(str(sec.get("content") or ""), material):
                    found.append({"code": "table_rows", "where": str(sec.get("heading") or ""),
                                  "detail": gap})
            return found

        findings = read(sections)
        # a broken table or an unnamed one is mended by code and read again, once; kept only
        # when it adds no finding nor a new kind
        mended_count = 0
        gaejo = getattr(bundle.spec.format, "lists", "") == "gaejo"
        if (mended := mend_shapes(sections, findings, gaejo=gaejo)) != sections:
            again = read(mended)
            if (len(again) <= len(findings)
                    and {x["code"] for x in again} <= {x["code"] for x in findings}):
                log.info("quality read: %d finding(s) mended by code", len(findings) - len(again))
                mended_count = len(findings) - len(again)
                sections = bundle.document.sections = mended
                findings = again
        for x in [x for x in f.still if x.code in format_codes][:12]:
            findings.append({"code": x.code,
                             "where": str(sections[x.section].get("heading") or ""),
                             "detail": f"{x.sentence[:80]} — {report.reader_note(x.code, x.why)}"})
        for code in f.added_after:
            findings.append({"code": code, "where": "document",
                             "detail": f.pages_note if code == "page_over" else ""})
        # model findings no rule confirmed: listed for the reader
        for x in [x for x in f.still if not x.auto][:12]:  # web, question, judged figures
            findings.append({"code": x.code,
                             "where": str(sections[x.section].get("heading") or ""),
                             "detail": f"{x.sentence[:80]} — {report.reader_note(x.code, x.why)}"})
        if findings:
            log.warning("report quality findings: %s",
                        logs.safe([(x["code"], x["where"]) for x in findings][:12], 2000))
        f.quality = findings
        # bracket blanks (「[담당자]」) counted as gaps, not defects
        blanks, named = placeholders.summary([str(s.get("content") or "") for s in sections],
                                             bundle.document.head_block)
        # places to check: web/question findings no rule could confirm
        detail = " · ".join([f"채울 빈칸: {named}"] * bool(blanks)
                            + [x["detail"] for x in findings
                               if x["code"] in report._TO_CHECK])[:1500]
        yield {
            "type": "step", "id": "quality",
            "label": ("품질 점검: 문제 없음" if not findings else f"품질 점검 {len(findings)}건: "
                      + ", ".join(dict.fromkeys(report._QUALITY_LABELS.get(x["code"], x["code"])
                                                for x in findings)))
            + (f" · {mended_count}곳 수정" if mended_count else "")
            + (f" · 빈칸 {blanks}개" if blanks else ""),
            "status": "done" if not findings else "error",
            **({"detail": detail} if detail else {}),
        }
        # list shape reset after repair rewrites
        bundle.document.sections = report.untitled_body(
            report.gaejo_body(sections, bundle.spec.format), bundle.spec.settings.outline)
        yield {"type": "report", "sections": bundle.document.sections}
        yield _usage(bundle)


def coverage_items(req, sources: list[dict]) -> list[coverage.Item]:
    """The project files an each-item request is about, with their citation numbers."""
    ordinals = {str(src.get("id") or ""): int(src.get("ordinal") or 0) for src in sources or []}
    return coverage.asked_of(coverage.distinct([
        coverage.Item(str(item.get("name") or ""), str(item.get("label") or ""),
                      str(item.get("title") or ""), ordinals.get(str(item.get("id") or ""), 0))
        for item in req.project_sources or []
        if not item.get("attached") and item.get("state") in ("included", "truncated")
    ]), req.text)


class Coverage(Base):
    """An each-item request (「각 강을 요약」) answered for fewer files than the project holds
    says which it left out, at the end of the document — never a silent drop."""

    name = "coverage"
    reads = ("request", "material.sources", "document.sections")
    writes = ("document.sections",)

    def skip(self, bundle: Bundle) -> str:
        if not coverage.asks_each(bundle.request.text):
            return "not an each-item request"
        if len(coverage_items(bundle.request, bundle.material.sources)) < 2:
            return "fewer than two project files"
        return ""

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report = _report()
        items = coverage_items(bundle.request, bundle.material.sources)
        sections = list(bundle.document.sections)
        # the body only: a file named in the reference list is cited, not covered
        whole = "\n".join(f"{s.get('heading') or ''}\n{s.get('content') or ''}" for s in sections
                          if not report._REFERENCE_HEADING.search(str(s.get("heading") or "")))
        left = coverage.missing(items, whole)
        if not left:
            yield {"type": "step", "id": "coverage", "label": f"자료 {len(items)}건 모두 반영",
                   "status": "done"}
            return
        # the note closes the body, before the references
        at = next((i for i in range(len(sections) - 1, -1, -1)
                   if not report._REFERENCE_HEADING.search(str(sections[i].get("heading") or ""))),
                  None)
        if at is None:
            return
        section = sections[at]
        content = str(section.get("content") or "").rstrip()
        section = {**section, "content": f"{content}\n\n{coverage.note(left, len(items))}"}
        sections[at] = section
        bundle.document.sections = sections
        yield {"type": "step", "id": "coverage",
               "label": f"자료 {len(items)}건 중 {len(left)}건 누락",
               "status": "done", "detail": ", ".join(item.shown for item in left)}
        yield {"type": "section", "sectionId": section.get("id"),
               "heading": section.get("heading"), "content": section["content"], "done": True}


_PAPER_PROMPT = """The request below asks the document to cite the project's papers that belong
to its topic. The papers listed here are not cited yet. Write the missing paragraphs.

Request: {request}

Sections of the document (number: heading):
{sections}

Papers not cited yet (each with the opening of its own text):
{papers}

For each paper answer with one block, nothing else:
### [n] -> k
one paragraph of 3 to 5 sentences, in the language and register of the document
or, for a paper whose main subject lies outside the request's topic:
### [n] SKIP

Rules:
- k is the number of the section the paragraph belongs in, by what that section is about.
- Say what the paper proposes or finds, using only its own text above and the material; no
  number, name or claim the paper does not give. Put its number [n] at the end of each sentence
  that uses it, and cite no other paper.
- A paper marked MUST is on the topic: write its paragraph. For the others write one only when
  their main subject is within the request's topic; when unsure, SKIP.
- Do not repeat what the document already says about other papers."""

_PAPER_BLOCK = re.compile(r"^#{2,4}\s{0,2}\[(\d{1,3})\]\s{0,2}(?:->|→|:)?\s{0,2}(SKIP|\d{1,3})?[^\n]*$",
                          re.M | re.I)
_PAPER_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_ANY_CITE = re.compile(r"\[\d{1,3}(?:\s{0,2}[,\-–]\s{0,2}\d{1,3})*\]")


def paper_paragraphs(answer: str, wanted: dict[int, str], sections: int) -> dict[int, tuple[int | None, str]]:
    """The paragraphs a repair answer gives, by paper number: `(section number or None, text)`.
    A paragraph with a figure its paper's text does not hold loses that sentence; one citing no
    paper but its own gets its number back, and a SKIP gives none."""
    out: dict[int, tuple[int | None, str]] = {}
    marks = list(_PAPER_BLOCK.finditer(answer or ""))
    for i, m in enumerate(marks):
        number = int(m.group(1))
        if number not in wanted or str(m.group(2) or "").upper() == "SKIP":
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(answer)
        body = " ".join(answer[m.end():end].split())
        # only its own number is cited
        own = f"[{number}]"
        body = _ANY_CITE.sub(lambda c, own=own: c.group(0) if c.group(0) == own else "", body)
        known = wanted[number]
        kept = []
        for sentence in re.split(r"(?<=[.!?다요])\s+", body):
            figures = _PAPER_NUMBER.findall(re.sub(r"\[\d{1,3}\]", "", sentence))
            if all(f.strip(",") in known for f in figures):
                kept.append(sentence)
        body = " ".join(kept).strip()
        if len(body) < 40:
            continue
        if f"[{number}]" not in body:
            body = re.sub(r"([.!?다요])?\s*$", rf" [{number}]\1", body, count=1)
        at = int(m.group(2)) if m.group(2) and m.group(2).isdigit() else None
        out[number] = (at if at and 1 <= at <= sections else None, body)
    return out


async def _stored_texts(ids: dict[int, str]) -> dict[int, str]:
    """Citation number -> opening of that project file's stored text (title, abstract,
    introduction), for papers the writer was not given whole."""
    if not ids:
        return {}
    from app.core.db import SessionLocal
    from app.models.workspace import StoredFile

    out: dict[int, str] = {}
    try:
        async with SessionLocal() as db:
            for number, file_id in ids.items():
                row = await db.get(StoredFile, file_id)
                if row is not None and row.text:
                    out[number] = row.text[:6000]
    except Exception as exc:  # noqa: BLE001 — the repair then runs on what it has
        log.warning("project paper text unreadable: %s", exc)
    return out


class PaperCites(Base):
    """A request that cites the project's papers on a topic: every paper that belongs to it is
    cited at least once. A relevant paper no `[n]` cites gets one targeted paragraph from the
    writer, from its own text; one still missing after that is named at the end of the body."""

    name = "paper-cites"
    kind = "model"
    reads = ("request", "material", "document.sections")
    writes = ("document.sections",)

    def skip(self, bundle: Bundle) -> str:
        if not paper_cites.asks_project_papers(bundle.request.text):
            return "the request does not ask to cite the project's papers"
        if len(paper_cites.papers_of(bundle.request.project_sources,
                                     bundle.material.sources)) < 2:
            return "fewer than two project papers"
        return ""

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req = _report(), bundle.request
        papers = paper_cites.papers_of(req.project_sources, bundle.material.sources)
        sections = list(bundle.document.sections)
        heading = report._REFERENCE_HEADING
        material = bundle.material.document
        certain, maybe = paper_cites.required(papers, sections, req.text, material, heading)
        if not certain and not maybe:
            yield {"type": "step", "id": "paper-cites", "label": "프로젝트 논문 모두 인용됨",
                   "status": "done"}
            return
        body = [i for i, sec in enumerate(sections)
                if not heading.search(str(sec.get("heading") or ""))]
        if not body:
            return
        full = paper_cites.texts_of(material, papers, most=400_000)
        # papers the writer saw only as list entries: their own text, read from the project
        missing = {p.ordinal for p in [*certain, *maybe] if not full.get(p.ordinal)}
        if missing:
            ids = paper_cites.file_ids(req.project_sources, bundle.material.sources)
            full.update(await _stored_texts({n: ids[n] for n in missing if n in ids}))
        opening = {n: t[:1800] for n, t in full.items()}
        listing = "\n\n".join(
            f"[{p.ordinal}] {p.shown}{' (MUST)' if p in certain else ''}\n"
            f"{opening.get(p.ordinal, '')}" for p in [*certain, *maybe])
        outline = "\n".join(f"{n}: {sections[i].get('heading') or ''}"
                            for n, i in enumerate(body, 1))
        try:
            answer, spent = await _written(
                req.model,
                _messages(bundle, _PAPER_PROMPT.format(
                    request=prompt_request(req.text, 1200), sections=outline, papers=listing),
                    req.model),
                req.api_key, 2500)
        except _CAUGHT as exc:
            log.warning("paper citation repair failed: %s", exc)
            answer = ""
        else:
            _count(bundle, spent)
        wanted = {p.ordinal: full.get(p.ordinal, "") + req.text for p in [*certain, *maybe]}
        added = paper_paragraphs(answer, wanted, len(body))
        changed: list[int] = []
        for at, text in added.values():
            if at is None:
                words = set(re.findall(r"[A-Za-z가-힣]{3,}", text.lower()))
                at = max(range(1, len(body) + 1), key=lambda n: len(words & set(re.findall(
                    r"[A-Za-z가-힣]{3,}", str(sections[body[n - 1]].get("content") or "").lower()))))
            i = body[at - 1]
            content = str(sections[i].get("content") or "").rstrip()
            sections[i] = {**sections[i], "content": f"{content}\n\n{text}"}
            changed.append(i)
        # the ones the document must cite and still does not: said, never dropped silently
        left = [p for p in certain if p.ordinal not in paper_cites.cited_numbers(sections)]
        if left:
            last = body[-1]
            content = str(sections[last].get("content") or "").rstrip()
            names = ", ".join(f"「{p.shown}」" for p in left)
            sections[last] = {**sections[last], "content": (
                f"{content}\n\n※ 프로젝트 논문 중 {names}은(는) 이 주제와 관련되지만 이 문서에 "
                "반영하지 못했습니다. 필요하면 해당 논문을 지정해 다시 요청해 주세요.")}
            changed.append(last)
        bundle.document.sections = sections
        got = len(added)
        yield {"type": "step", "id": "paper-cites",
               "label": (f"논문 {got}편 인용 보충" if got else "논문 인용 점검")
               + (f" · {len(left)}편 누락" if left else ""),
               "status": "done", **({"detail": ", ".join(p.shown for p in left)} if left else {})}
        for i in dict.fromkeys(changed):
            yield {"type": "section", "sectionId": sections[i].get("id"),
                   "heading": sections[i].get("heading"), "content": sections[i]["content"],
                   "done": True}


class SourceConflicts(Base):
    """A labelled quantity two source files give differently (「총사업비」 3.2억 vs 3.5억) that
    the document states one value of: both values and their files are reported beside it,
    the decision left as a named blank — never settled by the writer."""

    name = "source-conflicts"
    reads = ("request", "material.parts", "document.sections")
    writes = ("document.sections",)

    def skip(self, bundle: Bundle) -> str:
        return "" if len(source_conflicts.source_files(bundle.material.document)) >= 2 \
            else "fewer than two source files"

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report = _report()
        found = source_conflicts.conflicts(source_conflicts.source_files(bundle.material.document))
        if not found:
            return
        sections, marked = source_conflicts.mark(bundle.document.sections, found,
                                                 report._REFERENCE_HEADING)
        if not marked:
            return
        changed = [i for i, (a, b) in enumerate(zip(bundle.document.sections, sections,
                                                      strict=True)) if a != b]
        bundle.document.sections = sections
        yield {"type": "step", "id": "source-conflicts",
               "label": f"자료끼리 값이 다른 항목 {len(marked)}건 표시", "status": "done",
               "detail": ", ".join(c.label for c in marked)}
        for i in changed:
            yield {"type": "section", "sectionId": sections[i].get("id"),
                   "heading": sections[i].get("heading"), "content": sections[i]["content"],
                   "done": True}


for _stage in (
    Research(), Assemble(), Outline(), ApprovedPlan(), Calc(), Announce(), Settle(), Prepass(),
    WriterNotes(), Draft(), Sections(), Figures(), Additions(), Normalize(), TitleBlock(),
    ChecksPlan(), MinutesRepair(), FormatFind(), Verify(), MinutesReground(), FormatAmend(),
    CareerPeriods(), PageLimit(), FormatStep(), Coverage(), PaperCites(), SourceConflicts(), Quality(),
):
    registry.register(_stage)


def sibling_note(bound: doc_formats.DocFormat, asked: doc_formats.DocFormat) -> str:
    """Writer note when the request asked for the bound format's sibling."""
    note = (
        f"# 작성 메모(내부)\nThis document is a {asked.label}, not a {bound.label}. Instructions "
        f"above written for a {bound.label} apply only where the two share a part; never turn "
        f"this document into a {bound.label} or name it one."
    )
    if asked.id == "agenda":
        note += (
            " An agenda is written before the meeting: no decisions or action items yet. "
            "Within the meeting length the request gives, propose a time for each item and "
            "mark the split as a proposal (「시간 배분(안)」). A presenter the material names "
            "goes beside the item; with none named, leave the presenter column out rather "
            "than fill it with 「미정」."
        )
    return note


def bundle_for(*, request: str, model: str, api_key: str, **kwargs: Any) -> Bundle:
    """Report bundle from `report.write`'s arguments, format and genre settled."""
    from app.pipeline.bundle import Request, Spec

    report = _report()
    req = Request(text=request, model=model, api_key=api_key,
                  trusted=list(kwargs.pop("trusted_context", None) or []),
                  untrusted=list(kwargs.pop("untrusted_context", None) or []), **kwargs)
    # explicit 서식 > agent's bound format > instruction words (first sentence first)
    doc_format = doc_formats.detect(lead_instruction(request), req.template_id, req.format_id)
    if doc_format is None:
        doc_format = doc_formats.detect(instruction_part(request), req.template_id, req.format_id)
    format_id = doc_format.id if doc_format is not None else ""
    bound = doc_formats.TEMPLATE_FORMATS.get(req.template_id or "")
    if bound and format_id and bound != format_id:
        # the request asked for the bound format's sibling (안건 under 회의록): that format's
        # own 서식 governs its settings, questions and head
        own_template = design_templates.for_format(format_id)
        req.template_id = own_template.id if own_template is not None else None
        # the agent skill's rules for the bound format's parts (회의록 「미정」 owners, 확인 필요
        # line) would empty the asked document's cells
        req.trusted = [*req.trusted, sibling_note(doc_formats.BY_ID[bound], doc_format)]
    # 서식 settings, then the agent's own; repair stages of one format stay on it
    governing = process_settings.governing_template(req.template_id, format_id)
    process = process_settings.only_for_format(
        process_settings.resolve(template_id=req.template_id, format_id=format_id,
                                 own=req.process), format_id,
        process_settings.of_template(governing) if governing is not None else None)
    if governing is not None and governing.check_options:
        # 서식 strictness joins the agent's
        req.check_options = {**{k: True for k in governing.check_options},
                             **dict(req.check_options or {})}
    genre = report._genre_rule(request, doc_format, req.template_id)
    if not process.has_stage("page-limit") and (length := report.page_length_rule(request)):
        # 「A4 2~3쪽」: the planner and the writer both held to it (a 서식 with its own page
        # limit stage counts the rendered pages instead)
        genre = f"{genre}\n{length}".strip()
    spec = Spec(format=doc_format, format_id=format_id, genre=genre, process=process)
    # outline tokens apart: planning may use another model
    usage = {"inputTokens": 0, "outputTokens": 0, "outlineInputTokens": 0,
             "outlineOutputTokens": 0}
    return Bundle(request=req, spec=spec, usage=usage)


__all__ = ["bundle_for"]
