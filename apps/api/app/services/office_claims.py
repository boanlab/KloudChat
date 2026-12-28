"""A chat turn's claims about an office document, held to what it saved: a reply saying it wrote,
filled or changed the document while no version was saved gets a sentence saying the document is
as it was; a reply saying it could not while versions were saved gets those versions and their
changes. Based on the tools' record (`ToolContext` `hwp`/`docx`/`pptx`/`xlsx` `saved`), every model
alike."""

from __future__ import annotations

import re
from typing import Any

#: a sentence claiming the document changed: 「작성했습니다」, 「표로 바꿨습니다」, 「채웠습니다」
_CLAIMS = re.compile(
    r"(?:작성|수정|변경|추가|삭제|반영|저장|정리|교체|이동|복제|적용)(?:을|를)?\s{0,2}(?:했|하였|완료했)"
    r"|(?:고쳤|바꿨|바꾸었|넣었|채웠|만들었|옮겼|지웠|뺐|붙였|늘렸|줄였|나눴|합쳤|띄웠|다듬었|손봤)"
    r"|바뀐\s{0,2}곳"
    r"|\b(?:updated|changed|added|filled|wrote|written|replaced|moved|inserted|removed|saved)\b",
    re.I,
)
#: what a claim is about: the document or a part of it
_ABOUT = re.compile(
    r"문서|문단|장|절|표|칸|빈칸|슬라이드|공문|보고서|파일|제목|머리글|바닥글|그림|쪽|항목|시트|셀|수식|"
    r"\b(?:document|slide|table|paragraph|section|cell|file)s?\b", re.I)
#: a sentence saying it could not
_FAILED = re.compile(r"못했|실패|할 수 없|불가능|\b(?:could not|couldn't|failed|unable)\b", re.I)
#: what each kind is called in the note
_NAMES = {"hwp": "한글 문서", "docx": "Word 문서", "pptx": "PowerPoint 문서",
          "xlsx": "시트",
          "report": "웹 보고서", "deck": "웹 슬라이드"}


def _state(ctx: Any, kind: str) -> dict:
    """The tools' record of a kind: the office ones on the context, the web ones in its
    sandbox (`tools/web_doc`)."""
    if kind in ("report", "deck"):
        return (getattr(ctx, "sandbox", None) or {}).get(f"_{kind}") or {}
    return getattr(ctx, kind, None) or {}


def saved_by(ctx: Any) -> list[tuple[str, dict]]:
    """(kind, record) for every version the office tools saved this turn."""
    out = []
    for kind in _NAMES:
        for record in _state(ctx, kind).get("saved") or []:
            out.append((kind, record))
    return out


#: a sentence saying the deck has a chart, a picture
_CHART = re.compile(r"차트|그래프|\bcharts?\b|\bgraphs?\b", re.I)
_PICTURE = re.compile(r"그림|이미지|사진|도표|\bfigures?\b|\bimages?\b|\bpictures?\b", re.I)
#: 「12장짜리」, 「PPT 8장을」: the slide count a sentence gives the deck
_SLIDES = re.compile(
    r"(?<![\d.])(\d{1,2})\s{0,2}장(?:짜리|으로|을|를|의|이|입니다|(?![가-힣]))")
#: a sentence about a missing or not-yet part, not a claim that it is there
_ABSENT = re.compile(r"없|않|못|대신|빠|넣으면|붙여|직접|필요하시면|보내 주시면")


def _held_note(reply: str, ctx: Any) -> str:
    """What the reply says the PowerPoint file holds that the saved file does not: a chart, a
    picture, or a slide count (counted from the file, `pptx_edit.contents`)."""
    held = [record.get("contents") for record in _state(ctx, "pptx").get("saved") or []]
    held = [c for c in held if isinstance(c, dict)]
    if not held:
        return ""
    last = held[-1]
    sentences = [x for x in re.split(r"(?<=[.!?。다요])\s+|\n+", reply or "") if x.strip()]
    claimed = [x for x in sentences if not _FAILED.search(x) and not _ABSENT.search(x)]
    wrong = []
    if not last.get("chart") and any(_CHART.search(x) for x in claimed):
        wrong.append("차트가 없습니다")
    if not last.get("picture") and any(_PICTURE.search(x) for x in claimed):
        wrong.append("이미지가 없습니다")
    # the deck's size is the first count a claiming sentence gives (「15장(표지 + 본문 13장)」)
    said = [int(m.group(1)) for x in claimed if _CLAIMS.search(x) or "짜리" in x
            for m in list(_SLIDES.finditer(x))[:1]]
    if said and last.get("slides") != said[0]:
        wrong.append(f"슬라이드는 {last.get('slides')}장입니다")
    if not wrong:
        return ""
    return "\n\n(확인: 저장된 PowerPoint 파일에는 " + ", ".join(wrong) + ".)"


def note(reply: str, ctx: Any, offered: set[str]) -> str:
    """The sentence to add to `reply`, or `` when it says what happened. `offered`: the office
    kinds whose tools the turn had."""
    if not offered:
        return ""
    held = _held_note(reply, ctx) if "pptx" in offered else ""
    return _saved_note(reply, ctx, offered) + held + _draft_note(reply, ctx)


#: a reply that calls the file a draft
_SAYS_DRAFT = re.compile(r"초안|임시|미완성|\bdraft\b", re.I)


def _draft_note(reply: str, ctx: Any) -> str:
    """A file the server saved from the model's last arguments (a draft, `agent.run_turn`) is
    never left looking finished: a reply that does not call it a draft gets the sentence."""
    drafts = [record for kind, record in saved_by(ctx) if record.get("draft")]
    if not drafts or _SAYS_DRAFT.search(reply or ""):
        return ""
    held = drafts[-1].get("contents") if isinstance(drafts[-1].get("contents"), dict) else {}
    size = f" 슬라이드 {held.get('slides')}장," if held.get("slides") else ""
    return ("\n\n(확인: 편집이 여러 번 실패해 마지막 내용으로 저장한 "
            f"초안입니다.{size} 완성본이 아니므로 확인한 뒤 수정하세요.)")


def _saved_note(reply: str, ctx: Any, offered: set[str]) -> str:
    saved = saved_by(ctx)
    sentences = re.split(r"(?<=[.!?。다요])\s+|\n+", reply or "")
    claims = any(_CLAIMS.search(x) and _ABOUT.search(x) and not _FAILED.search(x)
                 for x in sentences)
    if not saved:
        if not claims:
            return ""
        kinds = [k for k in _NAMES if k in offered]
        seen = [_state(ctx, k) for k in kinds]
        version = next((s.get("version") for s in seen if s.get("version")), None)
        at = f" v{version}" if version else ""
        named = "·".join(_NAMES[k] for k in kinds)
        return (f"\n\n(확인: 이번 답변에서는 {named}에 저장된 변경 사항이 없습니다. 문서는{at} "
                "그대로입니다. "
                "변경하려면 다시 요청하세요.)")
    if not _FAILED.search(reply or "") and claims:
        return ""
    lines = []
    for kind, record in saved:
        changes = "; ".join(str(c) for c in (record.get("changes") or [])[:6])
        lines.append(f"{_NAMES[kind]} v{record.get('version')}" + (f" ({changes})" if changes
                                                                   else ""))
    return "\n\n(확인: 이번 답변에서 저장한 버전: " + ", ".join(lines) + ")"
