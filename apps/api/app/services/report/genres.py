"""What kind of document is asked for, and the rules of each kind."""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.services import asked_form, design_templates, doc_formats
from app.services.context import instruction_part, lead_instruction, requests_web_search
from app.services.report.calls import _complete, _json_object_of
from app.services.report.common import log

#: option-weighing request: only fit for cost-table advice
_DECISION = re.compile(r"대안|결정|권고|비용|타당성|선택")

#: 개조식 genre marker; `_shaped` drops prose paragraph rules
_GAEJO_STYLE = "Style: 개조식."

#: per-format genre rules from each 서식's `genre.md`
_FORMAT_GENRES: dict[str, str] = design_templates.format_genres()
#: same request words as `doc_formats`, so head and body agree
_FORMAT_PATTERNS: dict[str, re.Pattern[str]] = {
    key: re.compile(doc_formats.BY_ID[key].match, re.I) for key in _FORMAT_GENRES
}

#: genre rules from `app/genres.toml`, in order: (pattern, rule, unless, only for format)
_Genre = tuple[re.Pattern[str], str, re.Pattern[str] | None, str]


def _load_genres() -> tuple[_Genre, ...]:
    import tomllib
    from pathlib import Path

    raw = tomllib.loads((Path(__file__).resolve().parents[2] / "genres.toml")
                        .read_text(encoding="utf-8"))
    out: list[_Genre] = []
    for entry in raw.get("genres") or []:
        if fmt := str(entry.get("format") or ""):
            if fmt in _FORMAT_GENRES:
                out.append((_FORMAT_PATTERNS[fmt], _FORMAT_GENRES[fmt], None, ""))
            continue
        unless = str(entry.get("unless") or "")
        out.append((re.compile(str(entry["match"])), str(entry["rule"]),
                    re.compile(unless) if unless else None, str(entry.get("for_format") or "")))
    return tuple(out)


_GENRES: tuple[_Genre, ...] = _load_genres()


_OWN_GENRES = re.compile(
    r"주간|월간|업무 ?보고|진행 ?상황|현황 ?보고|회의록|녹취|장애(?!인)|사고|실험|측정"
)


def _own_material(request: str) -> bool:
    """Request about the person's own material, carried with it (no web search)."""
    instruction = instruction_part(request)
    if _SCHOLARLY_DOC.search(instruction):
        return False
    return bool(_OWN_GENRES.search(instruction)) and _carries_material(request)


#: work documents sourced entirely from the person; web adds only unrelated refs
_MATERIAL_FORMATS = frozenset({
    "press", "official", "result_report", "minutes", "internal_draft", "gaejo", "event_plan",
    "status", "incident",
})
_GRANT_APPLICATION = re.compile(r"공모|지원\s{0,3}사업|보조\s{0,3}사업|보조금|사업\s{0,3}신청")


#: the ask names outside facts to look up (「국내 시장 규모와 성장 전망(공개 자료 기준)」)
_PUBLIC_FACTS = re.compile(
    r"공개(?:된)?\s{0,2}자료|공식\s{0,2}(?:자료|통계)|시장\s{0,2}(?:규모|전망|점유율|동향)|"
    r"성장\s{0,2}전망|경쟁(?:사|업체|\s{0,2}제품)|업계\s{0,2}동향|산업\s{0,2}(?:환경|동향)"
)


def asks_public_sources(request: str) -> bool:
    """Whether the instruction asks for outside facts, whatever the 서식 says; memo lines are
    not asks."""
    instruction = instruction_part(request)
    asks = [instruction.strip().split("\n\n")[0]] + [
        line for line in instruction.splitlines() if _ASK_LABEL.match(line)]
    return requests_web_search(instruction) or bool(_PUBLIC_FACTS.search("\n".join(asks)))


#: the ask names the project's own files as what to use: 「프로젝트 논문 중 해당되는 것들을
#: 인용」, 「이 프로젝트의 자료로」, 「업로드한 논문만」, 「올려 둔 PDF를 참고해서」
_PROJECT_MATERIAL = re.compile(
    r"(?:프로젝트(?:에\s{0,2}(?:있는|올린|넣은|넣어\s{0,2}둔|올려\s{0,2}둔))?|업로드(?:한|된|해\s{0,2}둔)|올린"
    r"|올려\s{0,2}(?:둔|놓은|놨던)|넣어\s{0,2}둔|저장(?:한|된|해\s{0,2}둔)|공유(?:한|된|해\s{0,2}둔)"
    r"|첨부(?:한|된|해\s{0,2}둔))\s{0,2}(?:의\s{0,2})?(?:[가-힣A-Za-z]{1,6}\s{0,2})?"
    r"(?:논문|자료|파일|문헌|PDF|pdf)")
#: …while also asking for the web: 「최신 연구도 찾아서」, 「외부 자료도」, 「웹에서」
_WEB_TOO = re.compile(r"웹|인터넷|온라인|검색|최신|최근\s{0,2}(?:연구|논문|동향|자료)|외부\s{0,2}(?:자료|논문|문헌)"
                      r"|찾아\s{0,2}(?:서|봐|보고)|추가로\s{0,2}(?:찾|조사)", re.I)


def uses_project_material(request: str) -> bool:
    """Whether the ask says to write from (and cite) the project's own files and names no
    outside search: then the web adds pages the person did not ask for, cited in place of
    their papers."""
    instruction = instruction_part(request)
    return bool(_PROJECT_MATERIAL.search(instruction)) and not (
        requests_web_search(instruction) or _WEB_TOO.search(instruction))


def material_complete(request: str, format_id: str | None, *, has_files: bool = False) -> bool:
    """Work document written from the person's material alone (no web unless asked)."""
    instruction = instruction_part(request)
    if asks_public_sources(request) or _SCHOLARLY_DOC.search(instruction):
        return False
    named = (format_id or "") in _MATERIAL_FORMATS or bool(
        _GRANT_APPLICATION.search(lead_instruction(request)))
    if (format_id or "") == "comparison" and not named:
        # priced options decided as given; unpriced ones still looked up
        priced = len(_MONEY.findall(request)) >= 2
        return has_files or (priced and _carries_material(request))
    if named and (has_files or _carries_material(request)):
        return True
    # any other work document built on attached files or a given memo, nothing to look up
    if (format_id or "") in _RESEARCH_FORMATS and not _FORM_GENRES.search(instruction):
        return False
    return (has_files or _given_memo(instruction)) and not _LOOKS_UP.search(_ask_lines(instruction))


#: an ask that points at the material given with it: 「아래 초록과 실험 결과로」, 「아래 메모로」,
#: 「이 변경 목록을 정리해 줘」
_FROM_GIVEN = re.compile(
    r"(?:아래|위|이|다음|첨부(?:한|된)?|붙인|붙여\s{0,2}넣은|준|주신)\s{0,2}"
    r"(?:[가-힣]{1,10}\s{0,2}(?:와|과|및|,)\s{0,2}){0,3}[가-힣 ]{0,10}"
    r"(?:자료|내용|메모|초안|초록|결과|목록|기록|정보|표|데이터|보도\s{0,2}자료|발표문|공지|문서|원고)"
    r"\s{0,2}(?:만으로|만|으로|로|대로|를|을|에서|기반으로|바탕으로|참고해)")
#: material the person marks as made up or complete: 「(가상)」, 「아래 자료가 전부임」 — the web
#: holds nothing about it
_SELF_CONTAINED = re.compile(
    r"\(\s{0,2}가상|가상\s{0,2}[)—-]|가상\s{0,2}(?:회사|제품|자료|기업|서비스|사례)|"
    r"(?:아래|위)(?:\s{0,2}(?:자료|내용))?(?:가|이)\s{0,2}전부")


def given_material_suffices(request: str, *, has_files: bool = False) -> bool:
    """The ask works on material the person gives (pasted under it, attached, or marked made
    up) and names nothing to look up: an automatic web search adds only unrelated pages. An
    explicit 「조사해서」, 「찾아봐」, 「최신」 still searches."""
    if edits_given_text(request, has_files=has_files):
        # the ask alone is read: 「만족도 조사」 in the text to polish asks for nothing
        return True
    instruction = instruction_part(request)
    asks = f"{lead_instruction(request)}\n{_ask_lines(instruction)}"
    if requests_web_search(instruction) or _EXPLICIT_LOOKUP.search(asks):
        return False
    if _SELF_CONTAINED.search(request):
        # 「아래 자료가 전부임」: even a 「고객 사례 한 줄」 comes from it
        return True
    if asks_public_sources(request) or _LOOKS_UP.search(asks):
        return False
    return (has_files or _carries_material(request)) and bool(
        _FROM_GIVEN.search(lead_instruction(request)))


#: an ask to edit the given text itself, not to add to it
_EDITS_TEXT = re.compile(
    r"맞춤법|띄어쓰기|교정|윤문|퇴고|다듬|어투|말투|문체|군더더기|오탈자|비문|매끄럽게")


def edit_ask(request: str, *, has_files: bool = False) -> str:
    """The ask when it proofreads or polishes the text that comes with it and names nothing to
    look up; else "". That text is the whole job (「아직」 in a pasted report is no search)."""
    instruction = instruction_part(request or "")
    head, gap, rest = instruction.strip().partition("\n\n")
    ask = head if gap and rest.strip() else instruction
    # a pasted paragraph is the text to edit, short as it may be
    given = has_files or len(rest.strip()) >= 80 or _carries_material(request or "")
    if not given or not _EDITS_TEXT.search(ask):
        return ""
    if requests_web_search(ask) or _EXPLICIT_LOOKUP.search(ask):
        return ""
    return ask


def edits_given_text(request: str, *, has_files: bool = False) -> bool:
    return bool(edit_ask(request, has_files=has_files))


#: an ask to look something up, whatever material comes with it
_EXPLICIT_LOOKUP = re.compile(r"조사|검색|찾아|최신|요즘|현재|공개\s{0,2}(?:자료|정보)")


#: formats that cite outside work even with a memo
_RESEARCH_FORMATS = frozenset({"plan", "paper", "term", "review", "lab", "proposal"})
#: forms and notices: the person's facts only
_FORM_GENRES = re.compile(r"IRB|심의|신청서|공고|공지|안내|FAQ|자주\s{0,2}묻는|가이드|매뉴얼", re.I)
#: asks for outside facts
_LOOKS_UP = re.compile(
    r"조사|동향|사례|검색|찾아|최신|트렌드|벤치마킹|국내외|해외|다른\s{0,2}(?:대학|기관|학교|회사)"
    r"|타\s{0,2}(?:대학|기관|학교|사)|통계|법령|근거\s{0,2}자료"
    # a market-entry review asks what the person's memo cannot hold
    r"|공개\s{0,2}(?:자료|통계|출처)|시장\s{0,2}규모|성장\s{0,2}전망|경쟁사|경쟁\s{0,2}구도|산업\s{0,2}환경")
#: a memo line that is the ask itself: 「알고 싶은 것: 시장 규모와 …」
_ASK_LABEL = re.compile(r"^[ \t]{0,8}(?:[-*•·]\s{0,2})?(?:알고\s{0,2}싶은|궁금한|요청\s{0,2}사항|원하는\s{0,2}것"
                        r"|질문|검토\s{0,2}(?:사항|항목|내용))[^:：\n]{0,10}[:：]")
#: 「항목: 값」 line, bulleted or not
_KEY_VALUE = re.compile(
    r"^[ \t]{0,8}(?:[-*•·□○◦▪]\s{0,2}|\d{1,2}[.)]\s{0,2})?[가-힣A-Za-z][^:：\n]{0,24}[:：]\s{0,2}\S",
    re.M)


def _given_memo(instruction: str) -> bool:
    """The facts come with the request: 3+ 「항목: 값」 lines or 3+ numbered steps."""
    return (len(_KEY_VALUE.findall(instruction)) >= 3
            or len(re.findall(r"[①-⑳]", instruction)) >= 3)


def _ask_lines(instruction: str) -> str:
    """The instruction's own lines, memo lines left out."""
    return "\n".join(line for line in instruction.splitlines()
                     if line.strip() and (_ASK_LABEL.match(line) or (
                         not _KEY_VALUE.match(line)
                         and not re.match(r"^\s{0,8}[-*•·□○◦▪]\s", line))))


_SCHOLARLY_DOC = re.compile(
    r"논문\s{0,3}초안|논문을\s{0,3}써|투고|학회\s{0,3}논문|워크숍\s{0,3}논문|관련\s{0,3}연구|"
    r"연구\s{0,3}동향|문헌|선행\s{0,3}연구|서베이|survey|literature|related work",
    re.I,
)


def scholarly_document(request: str) -> bool:
    """Paper-sourced document (literature mode)."""
    return bool(_SCHOLARLY_DOC.search(instruction_part(request)))


def _genre_rule(request: str, fmt: doc_formats.DocFormat | None = None,
                template_id: str | None = None) -> str:
    """Genre shape rule from the instruction, or `""`; 서식 format rule first."""
    template = design_templates.get(template_id) if template_id else None
    if template is not None and template.user and template.genre:
        return template.genre
    if fmt is not None and fmt.id in _FORMAT_GENRES:
        return _FORMAT_GENRES[fmt.id]
    # ask's first paragraph first: memo lines don't change the genre
    for instruction in dict.fromkeys((lead_instruction(request), instruction_part(request))):
        for pattern, rule, unless, only in _GENRES:
            # a format's own genre stays off a document of another format (a 회의록 whose
            # memo mentions 「강의계획서 초안」)
            if only and fmt is not None and fmt.id != only:
                continue
            # what the ask is for: 「회의록 서비스 시장 조사」 is no 회의록
            if doc_formats.asked(pattern, instruction) and not (
                    unless and unless.search(instruction)):
                # the request's own parts come first (no genre closing 「시행일·문의처」
                # over a report that names its sections)
                return f"{rule} {GENRE_YIELD}" if asked_form.asked(request) else rule
    return ""


#: told after a genre rule when the request names its own form (`asked_form`)
GENRE_YIELD = ("The request names its own parts, order or counts: those come first, and this "
               "genre's shape applies only where the request leaves the form open.")


def _plain_register(prompt: str) -> str:
    """「~합니다」 register rules replaced by one 「~다」 rule."""
    out: list[str] = []
    dropping, placed = False, False
    for line in prompt.split("\n"):
        if line.startswith("- "):
            dropping = any(phrase in line for phrase in _POLITE_RULES)
            if dropping and not placed:
                out.append(_PLAIN_RULE)
                placed = True
        elif not line.startswith("  "):
            dropping = False
        if not dropping:
            out.append(line)
    return "\n".join(out)


_PROSE_ONLY = (
    "Prose is the default",
    "A section is at least two",
    "Break into paragraphs",
    "One register for the whole document",
    "Every sentence ends in the",
)


#: plain 「~다」 register genre marker
_PLAIN_REGISTER = "Register: 「~다」"
_POLITE_RULES = ("One register for the whole document", "Every sentence ends in the")
_PLAIN_RULE = ("- One register for the whole document: 「~다」 (「제안한다」, 「필요하다」, "
               "「~이다」). Never 「~합니다」 / 「~입니다」, table cells and list items aside.")


def _shaped(prompt: str, genre: str) -> str:
    """Prompt adjusted for 개조식 and 「~다」 genres."""
    if _PLAIN_REGISTER in genre and _GAEJO_STYLE not in genre:
        return _plain_register(prompt)
    if _GAEJO_STYLE not in genre:
        return prompt
    out: list[str] = []
    dropping = False
    for line in prompt.split("\n"):
        if line.startswith("- "):
            dropping = any(phrase in line for phrase in _PROSE_ONLY)
        elif not line.startswith("  "):
            dropping = False
        if not dropping:
            out.append(line)
    return "\n".join(out)


def gaejo_body(sections: list[dict], fmt: doc_formats.DocFormat | None) -> list[dict]:
    """개조식 bodies as canonical list Markdown with 공문서 dates; 공문 as 1. 가. items."""
    if fmt is not None and fmt.id == "official":
        return [
            {**sec, "content": doc_formats.official_body(
                doc_formats.official_notation(str(sec.get("content") or "")))}
            if not _REFERENCE_HEADING.search(str(sec.get("heading") or "")) else sec
            for sec in sections
        ]
    if fmt is None or fmt.lists != "gaejo":
        return sections
    return [
        {
            **sec,
            "content": doc_formats.gaejo_markdown(
                doc_formats.official_notation(str(sec.get("content") or ""))
            ),
        }
        if not _REFERENCE_HEADING.search(str(sec.get("heading") or ""))
        else sec
        for sec in sections
    ]


#: the whole amount, its larger units too: 「3만2070원」 (news style), 「5조 4,000억 원」, 「1억 2,000만 원」 —
#: not just the 「2070원」 after the 만, which no source states
_MONEY = re.compile(
    r"(?<![\d,.])(?=\d)(?:\d[\d,]{0,15}(?:\.\d{1,3})?\s{0,3}(?:조|억|만)\s{0,3}(?=\d|원))*"
    r"(?:\d[\d,]{0,15}(?:\.\d{1,3})?\s{0,3}(?:억|만|천|백)?\s{0,3})?원(?!인|리|칙|자)"
)


#: plain-text formats: no KPI tiles or callouts
PLAIN_FORMATS = frozenset({"official", "press", "minutes", "result_report", "internal_draft"})
#: forms and notices read as text: no pictures unless asked, no tiles or callouts
_FORM_DOCUMENT = re.compile(
    r"IRB|심의\s{0,2}신청|신청서|공고문|모집\s{0,2}공고|FAQ|자주\s{0,2}묻는\s{0,2}질문|안내문", re.I)


def form_document(request: str) -> bool:
    """Whether the ask is a form or notice (IRB 신청서, 공고문, FAQ, 안내문)."""
    return bool(_FORM_DOCUMENT.search(lead_instruction(request or "")))
_BOX = re.compile(r"^```(?P<kind>kpi|callout)[ \t]*\n(?P<body>.*?)^```[ \t]*$\n?", re.S | re.M)


def plain_blocks(text: str, document: str = "") -> str:
    """kpi rows and callouts as plain lines; a kpi value `document` already states dropped."""
    told = re.sub(r"\s", "", _BOX.sub("", document or ""))

    def one(m: re.Match) -> str:
        lines = [line.strip() for line in m.group("body").splitlines() if line.strip()]
        if not lines:
            return ""
        if m.group("kind") == "kpi":
            rows = []
            for line in lines:
                value, _, name = line.partition("|")
                if told and re.sub(r"\s", "", value) in told:
                    continue
                rows.append(f"- {name.strip()}: {value.strip()}" if name.strip() else f"- {value.strip()}")
            return "\n".join(rows) + "\n" if rows else ""
        head, rest = lines[0], " ".join(lines[1:])
        return f"※ {head}" + (f": {rest}" if rest else "") + "\n"
    return _BOX.sub(one, text or "")


#: lone 「본문」 section: no chapters, printed without heading
_BODY_ONLY = re.compile(r"^\s*(?:본문|내용|body)\s*$", re.I)


def untitled_body(sections: list[dict], outline: tuple[str, ...] | list[str]) -> list[dict]:
    """Heading dropped for a lone 「본문」 outline."""
    if len(outline) != 1 or not _BODY_ONLY.match(outline[0]) or len(sections) != 1:
        return sections
    return [{**sections[0], "heading": ""}]


#: empty block makes the model invent citations
_NO_REFS = "(none. Do not use numbered citations.)"


async def title_block_for(
    fmt: doc_formats.DocFormat, request: str, title: str, model: str, api_key: str,
    material: str = "",
) -> tuple[dict[str, Any], dict[str, int]]:
    """Format head fields: code-read labels first, model for the rest, else blank."""
    given = f"{request}\n{material}" if material.strip() else request
    read = doc_formats.head_values(fmt, given)
    spent = {"inputTokens": 0, "outputTokens": 0}
    answer: dict[str, Any] = {}
    if any(not read.get(name) for name in fmt.fields) or fmt.subtitle or fmt.keywords:
        try:
            text, spent = await _complete(
                model,
                [{"role": "user", "content": doc_formats.fill_prompt(fmt, request, title, material)}],
                api_key,
                400,
            )
            answer = _json_object_of(text)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.info("title block fill failed: %s", exc)
    return doc_formats.title_block(fmt, answer, given, read), spent


#: words pointing at an upload: 「첨부 파일의」, 「표를 붙여」, 「학위논문 3장」
_UPLOAD = re.compile(
    r"파일|첨부|학위논문|논문 ?\d+ ?장|(?:표|자료)를 (?:붙|드립|줍|보냅|첨부)")
#: words pointing at unattached material
_MATERIAL = re.compile(
    r"녹취|녹음|피드백|기록을|표가 있|파일|첨부|메모를|학위논문|논문 ?\d+ ?장"
    r"|(?:표|자료)를 (?:붙|드립|줍|보냅|첨부)"
)


def _carries_material(request: str) -> bool:
    """Request carries its own material (long, or has a table)."""
    return len(request) >= 300 or "|" in request


_REFERENCE_HEADING = re.compile(r"참고\s{0,3}문헌|references|bibliography|인용\s{0,3}문헌", re.I)
