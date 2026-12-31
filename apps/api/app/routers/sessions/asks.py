"""What a request asks for, read from its words."""

from __future__ import annotations

import re
from typing import Any

from app.models.chat import ChatSession, Message, Role, SessionKind
from app.models.workspace import Agent as WorkspaceAgent
from app.pipeline import registry as pipeline_registry
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.bundle import Request as PipelineRequest
from app.pipeline.runner import Runner as PipelineRunner
from app.pipeline.stage import StepRecord
from app.routers.sessions.calculations import _material_text
from app.services import design_templates, freshness, patterns, skill_specs
from app.services import report as report_service
from app.services.context import literature_request, requests_web_search
from app.services.tools.base import Tool
from app.services.tools.builtin import MAX_GIVEN_LINKS
from app.services.workspace_context import WorkspaceContext

#: Question shape: 「얼마」, 「몇」, 「누구」, 「언제」, "?".
_ASKS = re.compile(
    r"얼마|몇\s{0,2}[가-힣]|누구|언제|어디|인가요|나요|\?|？"
    r"|\b(?:what|who|when|how\s+much)\b", re.I)
#: Ask to write/arrange/proofread what follows: 「안건 초안을 잡아 줘」, 「교정자가 되어 줘 …
#: 글을 주면」 (its pasted 「마감일이 … 변경」 is the text to fix, not a present fact).
_DRAFTS = re.compile(
    r"초안|써\s{0,2}줘|작성|정리|잡아\s{0,2}줘|만들어|요약|다듬|"
    r"교정|교열|첨삭|윤문|퇴고|맞춤법|띄어쓰기|문법|고쳐\s{0,2}(?:줘|주세요)|번역|proofread|translate",
    re.I,
)


def _asks_about_now(instruction: str) -> bool:
    """Whether the instruction asks a present-state question (「지금 주가랑」)."""
    return freshness.names_the_present(instruction) and (
        freshness.current_fact_required(instruction) or bool(_ASKS.search(instruction)))


def _reads_pasted_material(content: str) -> bool:
    """Request about pasted material, whose dates/prices are as stated, not about now."""
    from app.services.context import instruction_part, pasted_material

    if pasted_material(content):
        return not _asks_about_now(instruction_part(content))
    head = (content or "").partition("\n\n")[0]
    if "\n\n" not in (content or ""):
        head = (content or "").partition("\n")[0]
    return _memo_pasted(content) and (
        (bool(_POINTS_AT_MEMO.search(head)) and not _NOW_WORD.search(head))
        or not _asks_about_now(head))


#: an ask pointing at the memo below it: 「이번 업데이트 내용으로」, 「아래 목록대로」
_POINTS_AT_MEMO = re.compile(
    r"(?:이|이번|아래|다음|위)\s{0,2}(?:[가-힣]{1,8}\s{0,2})?(?:내용|목록|자료|메모|기록)"
    r"(?:으로|을|를|대로|에서|만)")
_NOW_WORD = re.compile(r"지금|현재|오늘|최신|요즘|실시간")


#: a memo line: a list item or a labelled line (「- fix(docs): …」, 「상황: …」)
_MEMO_LINE = re.compile(r"\s{0,8}(?:[-*•·]|\d{1,2}[.)]|\(|[가-힣A-Za-z ]{1,20}[:：])\s{0,4}\S")


#: a line about the person themselves: 「- 나이: 34세 / 성별: 여성」, 「키 165cm, 몸무게 72kg」
_PROFILE_LINE = re.compile(
    r"나이|성별|키\s{0,2}\d|신장|몸무게|체중|혈액형|직업|목표|생활\s{0,2}(?:습관|패턴)|운동\s{0,2}(?:경험|제약|습관|수준)"
    r"|식(?:단|습관)|수면|병력|질환|복용|알레르기|체력|부상|통증|가족\s{0,2}(?:구성|력)|흡연|음주|활동량")
#: the label over such a list: 「고객 정보:」, 「내 정보」, 「프로필」
_PROFILE_HEAD = re.compile(
    r"(?:고객|회원|환자|본인|내|제|나의?|대상자?)\s{0,2}(?:정보|프로필|상황|상태)|프로필")


def _profile(rest: str) -> bool:
    """Whether the pasted part is a profile of the person (or their client), not a memo.

    A short labelled list mostly describing the person; tracing it as material would turn
    advice built on it into values to source."""
    lines = [line for line in (rest or "").splitlines() if line.strip()]
    if not 3 <= len(lines) <= 30 or len(rest) > 2000:
        return False
    about = sum(1 for line in lines if _PROFILE_LINE.search(line))
    return bool(_PROFILE_HEAD.search(lines[0])) and about >= 0.4 * len(lines) or (
        about >= 0.6 * len(lines))


#: an ask that works on the pasted text itself (summarise, report, translate, proofread)
_WORKS_ON_TEXT = re.compile(
    r"정리|요약|보고\s{0,2}(?:용|서)|번역|교정|윤문|다듬|옮겨|바꿔|작성|써\s{0,2}줘|만들어|발표문|보도"
    r"|맞춤법|띄어쓰기|어투|문체|군더더기|오탈자")


def _ask_of(content: str) -> str:
    """The ask that decides forced search and advice reading: the instruction alone when it works
    on pasted text, else the whole message."""
    from app.services.context import lead_instruction, pasted_material

    if edited := report_service.genres.edit_ask(content):
        return edited
    if pasted_material(content) or _memo_pasted(content):
        ask = lead_instruction(content)
        if ask and _WORKS_ON_TEXT.search(ask):
            return ask
    return content


def _memo_pasted(content: str) -> bool:
    """A short ask, a blank line, then a memo or document of the person's (a profile of the
    person is neither)."""
    head, gap, rest = (content or "").partition("\n\n")
    if gap and _profile(rest):
        return False
    if not gap:
        # 「…써 줘.\n(변경 목록)\n- …\n- …」: the ask's line, then a listed memo, no blank line
        head, _, rest = (content or "").partition("\n")
        lines = [line for line in rest.splitlines() if line.strip()]
        listed = sum(1 for line in lines if _MEMO_LINE.match(line))
        return (len(head) <= 300 and len(rest.strip()) >= 120 and len(lines) >= 4
                and listed >= 0.6 * len(lines) and bool(_DRAFTS.search(head)))
    lines = [line for line in rest.splitlines() if line.strip()]
    looks_pasted = len(rest.strip()) >= 120 and (
        len(lines) >= 3 or bool(re.match(r"[\[#|「<]", rest.lstrip()))
        or bool(_DRAFTS.search(head)))
    return len(head) <= 300 and looks_pasted


#: Context blocks holding the person's own material (files, project knowledge).
_MATERIAL_BLOCKS = frozenset({"attachment", "attachment.earlier", "project.knowledge"})


def _carries_material(workspace: WorkspaceContext) -> bool:
    """Whether the turn reads attached, carried or project-file text."""
    return any(block.source in _MATERIAL_BLOCKS and block.text.strip()
               for block in workspace.blocks)


def _pasted_in(turns: list[dict]) -> bool:
    """Whether the person pasted material into the conversation (`turns`: theirs, no envelope)."""
    from app.services.context import pasted_material

    return any(pasted_material(text) or _memo_pasted(text)
               for one in turns if one.get("role") == "user"
               for text in (_material_text([one]),))


def _traced(keys: tuple[str, ...], material: bool) -> tuple[str, ...]:
    """Check skills with the grounding check added on the person's material."""
    from app.pipeline.check_stages import TRACE

    return (*keys, TRACE) if material and TRACE not in keys else tuple(keys)


def _advice_checks(keys: tuple[str, ...], advice: str | None) -> tuple[str, ...]:
    """A legal, tax, financial or medical turn carries the grounding check, as a person's
    agent that turned it on would."""
    from app.pipeline.check_stages import TRACE

    return (*keys, TRACE) if advice and TRACE not in keys else tuple(keys)


def _material_only_turn(session: ChatSession, payload: Any, forced_tool: str | None,
                        content: str, workspace: WorkspaceContext, *,
                        kind: SessionKind | None = None) -> bool:
    """A chat turn on 「auto」 search whose material the person gives and whose ask names
    nothing to look up (`report.genres.given_material_suffices`): the search tool is not offered.
    A forced first search (a current fact, a hotline, advice) stays."""
    return ((kind or session.kind) is SessionKind.chat and payload.web_search == "auto"
            and forced_tool is None
            and report_service.genres.given_material_suffices(
                content, has_files=_grounded_in_files(workspace)))


def _grounded_in_files(workspace: WorkspaceContext) -> bool:
    """Whether this turn carries readable file text that reached the model."""
    return any(
        file.state in ("included", "truncated")
        for file in (*workspace.attachments, *workspace.carried, *workspace.knowledge)
    )


#: Words pointing past the files: 「웹에서」, 「인터넷」, 「공식 사이트」.
_NAMES_THE_WEB = re.compile(r"웹|인터넷|온라인|외부\s{0,2}자료|공식\s{0,2}(?:사이트|홈페이지)|링크")


def _answers_from_files(content: str, workspace: WorkspaceContext) -> bool:
    """Whether the carried files are the question's subject (no search/now ask)."""
    return (
        _grounded_in_files(workspace)
        and not requests_web_search(content)
        and not _NAMES_THE_WEB.search(content or "")
        and not freshness.names_the_present(content)
        and not literature_request(content)
    )


def _asked_about(content: str, history: list[Message]) -> str:
    """Text to read a carried file around: this question, then the previous one."""
    previous = next((m.content for m in reversed(history) if m.role is Role.user), "")
    return f"{content} {previous}".strip() if previous else content


_LINK = re.compile(r"https?://[^\s<>()\[\]「」\"']+")


def _source_call(applied, tools: list[Tool], content: str) -> tuple[str, dict[str, Any]] | None:
    """`(tool, {param: link})` for a connector tool an applied skill declares, when this message
    gives a link and the tool's only required input is a URL; None otherwise."""
    link = _LINK.search(content or "")
    if link is None:
        return None
    by_name = {tool.name: tool for tool in tools}
    for skill in applied:
        for name in getattr(skill, "required_tools", ()) or ():
            tool = by_name.get(name)
            if tool is None or not name.startswith("mcp__") or tool.read_only is not True:
                continue
            required = list((tool.parameters or {}).get("required") or [])
            if len(required) == 1 and "url" in str(required[0]).lower():
                return name, {required[0]: link.group(0).rstrip(".,;:!?)」")}
    return None


def _deep_search(keys, specs: dict | None) -> bool:
    """Whether a skill on the turn searches deep (its 진행 과정 설정 「깊이 검색」)."""
    # a shipped skill with no stored fields reads its package's (`skill_specs.resolve`)
    return any(bool((spec := skill_specs.resolve(key, specs)) is not None
                    and spec.process.get("deep_search")) for key in keys)


def render_template_checks(session: ChatSession, pattern: str | None = None) -> tuple[str, ...]:
    """Check skills attached by the session's 서식, else by the report's pattern (the format
    the request names, `patterns.report_format`)."""
    template = design_templates.get(session.render_template_id)
    if template is not None:
        return template.check_skills
    return patterns.check_skills(pattern)


#: Agent turn whose material the server searched first.
_MATERIAL_FIRST_RULE = (
    "Material first: the server has already searched this agent's attached material with the "
    "question, and the passages are the first search_knowledge result, numbered like [1]. "
    "Where they answer the question, answer from them and put the passage number at the end "
    "of each sentence that uses one, like [1]. If they do not hold the answer, search again "
    "with other words; what the material does not cover, say so instead of filling it in "
    "from memory."
)


_GIVEN_LINKS_RULE = (
    "Links given: the person put links in this message and the server has already read them "
    "(the first fetch_url result, numbered like [1]). Answer about those links from what was "
    "read and cite them. A link that could not be read is named as unread, not as missing; "
    "never say a link the person gave did not appear in your search results. Search the web "
    "after that only for what the links leave open."
)


def given_links_in(content: str) -> list[str]:
    """Links in the person's message, in order, at most `MAX_GIVEN_LINKS`."""
    links = [m.rstrip(".,;:!?)」") for m in _LINK.findall(content or "")]
    return list(dict.fromkeys(link for link in links if "://" in link))[: MAX_GIVEN_LINKS]


def _with_system_rule(messages: list[dict], rule: str) -> list[dict]:
    """`messages` with `rule` appended to the system turn (copy; envelope shared)."""
    if messages and messages[0].get("role") == "system":
        head = {**messages[0], "content": f"{messages[0].get('content') or ''}\n\n{rule}"}
        return [head, *messages[1:]]
    return [{"role": "system", "content": rule}, *messages]


def _agent_web_search(agent: WorkspaceAgent | None) -> bool | str:
    """Toggle for a turn that sent none: the agent's `web_search_default`, else off."""
    if agent is None:
        return False
    return {"auto": "auto", "on": True}.get(agent.web_search_default, False)


#: an explicit ask for the deep research mode
_DEEP_RESEARCH = re.compile(r"심층\s{0,2}(?:리서치|조사)|딥\s{0,2}리서치|deep\s{0,2}research", re.I)


def _deep_research_tool(content: str, tools: list[Tool]) -> str | None:
    """The deep-research connector's thorough mode when the ask names deep research and the
    connector offers it (else its quick mode), or None."""
    if not _DEEP_RESEARCH.search(_ask_of(content)):
        return None
    names = sorted(tool.name for tool in tools)
    for mode in ("detailed_research", "quick_research"):
        if found := next((name for name in names if name.endswith(f"__{mode}")), None):
            return found
    return None


async def _route_turn(facts: dict[str, Any]) -> tuple[str, StepRecord]:
    """`route` stage over the router's result: target and record."""
    from app.pipeline.route_stages import TARGETS

    work = PipelineBundle(request=PipelineRequest(text="", model="", api_key="",
                                                  turn={"route": facts}))
    async for _event in PipelineRunner([pipeline_registry.stage("route")], name="route",
                                       emit_records=False).run(work):
        pass
    record = work.steps[-1]
    record.summary = TARGETS.get(work.plan.route, work.plan.route)
    return work.plan.route, record
