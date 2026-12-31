"""Model-written method/flow/concept figures: a fixed kind's slots (`figure_kinds`) or a
mermaid flowchart, drawn with the .pptx export's shapes."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services import diagram_render, diagram_shapes, figure_kinds
from app.services.report.calls import _complete

log = logging.getLogger(__name__)

#: figure kinds as the prompt describes them
FIGURES: dict[str, str] = {
    "method": "제안 방법의 구조도 — 구성 요소와 그 사이의 데이터 흐름",
    "flow": "처리 흐름도 — 입력이 단계를 거쳐 결과가 되기까지",
    "concept": "개념도 — 개념들의 관계와 층위",
    "compare": "비교도 — 기존(또는 A안)과 제안(B안)의 대비를 나란히",
}

_RULES = """
너는 학술 논문의 방법 그림(method figure)을 mermaid 로 그리는 도식가다.
사람이 적어 준 설명을 읽고 **그 사람의 방법**을 그려라. 설명에 없는 구성
요소를 지어내지 마라. 이름은 설명에 쓰인 용어를 그대로 써라.

출력은 ```mermaid 블록 하나와, 그 아래 한 줄의 그림 설명(캡션)뿐이다.

## 형태
- 방법 구조도·처리 흐름도는 `flowchart LR`. 왼쪽이 입력, 오른쪽이 결과.
  층(세로 깊이)은 3개 이하.
- 개념도는 `flowchart TB`. 바탕이 되는 개념이 위, 갈래가 가운데, 목표가
  아래. 위계는 위아래로 읽힌다. **분류(같은 급의 갈래 여럿)는 상위 개념에서 각
  갈래로만 선을 긋는다.** 같은 급의 갈래끼리 화살표로 잇지 마라 — 분류는 순서가
  아니다. 화살표의 연쇄는 단계·처리 흐름에만 쓴다.
- 성과 수치(「탐지 시간 90% 단축」)는 처리 단계가 아니다. 흐름의 마지막 노드로
  넣지 말고 본문이나 캡션에 둔다.
- 처리 흐름은 단계가 많아도 `flowchart LR` 하나로 순서대로 써라. 줄을 접거나
  세로로 돌리는 것은 그리는 쪽이 지면 폭에 맞춰 한다 — 직접 접지 마라.
  단계가 5개를 넘으면 **단계군(phase) subgraph 2~4개로 묶어라**. 한 단계군은
  2~4단계이고, 그리는 쪽은 단계군 하나를 한 줄에 둔다.
- 되돌아가는 흐름(재시도, 재검색, 오류 시 이전 단계로)은 돌아갈 단계로 가는 점선
  하나다(`gate -.->|불확실| ret`). 그 선을 실선으로 쓰거나 두 번 쓰지 마라.
- 비교도는 `flowchart LR` 에 subgraph 둘(기존/제안, A안/B안)을 나란히 두고,
  각 subgraph 첫 줄에 `direction TB` 를 적어 항목이 위에서 아래로 서게 한다.
  같은 자리의 항목이 마주 보게 같은 순서로 놓고, 순서는 보이지 않는 연결
  `a1 ~~~ a2` 로 고정한다. **노드 이름에는 그 쪽의 값을 적는다**
  (`a1[지식: 학습 시점 내재]` / `b1[지식: 사전 + 외부 문서]`) — 같은 이름의
  상자를 양쪽에 놓는 것은 비교가 아니다. 두 subgraph 사이에는 선을 긋지 않거나
  subgraph id 끼리 `old -.->|대비| new` 하나만 둔다(노드끼리 이으면 세로 배치가
  풀린다). 제안 쪽의 달라진 항목 하나에 `:::hot`.
- **자기 자신으로 가는 화살표는 없다.** 「A 는 x·y 를 포함한다」는 x·y 를
  A 아래의 노드로 두거나, 이름에 넣어라(`a[정보 리터러시: 검색·평가]`).
  고리는 되먹임에만 쓰고, 되먹임은 다른 노드로 돌아가는 점선이다.
- 단계나 영역은 `subgraph` 로 묶어라. 제목은 짧게. 2~4개가 알맞다.
  `subgraph enc["인코더"]` 처럼 id 와 표시 이름을 나눠 써라.
- 노드 모양은 뜻을 담는다. **아래 넷만** 쓰고, 괄호를 섞지 마라
  (`{(…)}` 같은 것은 문법 오류다):
  - 처리·모듈·연산은 둥근 모양 `id(이름)`
  - 데이터·텐서·문서는 각진 모양 `id[이름]`
  - 저장소·버퍼·데이터베이스는 원통 `id[(이름)]`
  - 판단·조건은 마름모 `id{이름}`
- 노드 id 는 영문 소문자, 이름은 한 번만 정의한다. 화살표 양끝은 반드시
  **이미 정의한 id** 다 — 이름 없는 id 하나만 덜렁 두지 마라.
- 노드는 12개 이하, 이름은 8자 안팎(길어도 12자). 상자 글자는 인쇄 크기에서 읽혀야
  한다 — 이름이 길면 상자가 넓어지고 한 줄에 놓을 단계가 줄어든다. `/` 로 둘을 한
  칸에 넣지 마라.
- **첫 줄은 반드시 `flowchart LR` 또는 `flowchart TB` 다.** sequenceDiagram·mindmap·
  classDiagram·timeline 같은 다른 mermaid 종류는 그릴 수 없다. 노드가
  {max_nodes}개를 넘는 그림도 그릴 수 없다 — 묶음으로 줄여라.

## 선
- 본류(순전파, 주 데이터 흐름)는 실선 `-->`.
- 보조 흐름(기울기, 되먹임, 건너뛰기, 손실 계산)은 점선 `-.->`.
- 선 위 글자는 `A -->|글자| B` 하나뿐이고 4자 안팎(길어도 6자). 길어지면 붙이지
  마라. 분기의 조건(예/아니오, 통과/실패)처럼 선을 구별할 때만 붙인다.
- 연산 기호는 노드로 두지 말고 선 위 글자로: `-->|⊕|`, `-->|⊗|`.

## 강조
- 학습되는 부분이나 최종 출력 **하나**에만 `:::hot` 을 붙여라.
  예: `out[결과]:::hot`. 둘 이상에 붙이면 강조가 아니다.
- 설명이 「학습하지 않고 고정」한다고 말한 모듈에만 `:::frozen` 을 붙인다(`:::hot` 과 겹치지 않게).
- `style`, `classDef`, `linkStyle` 을 쓰지 마라. 색은 서식이 정한다.

## 캡션
- mermaid 블록 아래 한 줄. 「그림: 」으로 시작. 무엇을 보여 주는 그림인지
  한 문장. 수식 기호가 필요하면 캡션에 쓰고 노드 이름에는 쓰지 마라.
"""


#: size rules when sharing a slide with words

_SLIDE_RULES = """
## 슬라이드용
이 그림은 발표 슬라이드 제목 아래 가로로 긴 띠(가로:세로 약 5:1)에 들어가고, 그 아래에
짧은 글이 붙는다. 뒷자리에서도 읽혀야 한다.
- **한 줄로 그려라**: `flowchart LR`, 노드 6개 이하, 이름은 8자 안쪽. 세로로 쌓지 마라.
- subgraph 는 2~3개까지, 가로로 나란히. 그 안도 한 줄이다.
- 비교도만 예외: subgraph 둘을 나란히 두고 각각 `direction TB` 로 항목 3개 이하.
- 선 위 글자는 꼭 필요할 때만, 4자 안쪽.
- 캡션은 12자 안쪽의 이름. 「그림: 」 뒤에 이름만.
"""


#: a relationship figure: what it is, after what to draw
_RELATION = (
    "\nThis is a relationship figure (관계도): draw the things as boxes and connect only the "
    "pairs the description relates, each line labelled with how the two relate in a word or "
    "two (관리, 선택, 포함 / manages, selects, contains). Do not line the things up as a chain "
    "of steps."
)


def _messages(
    description: str, figure: str, language: str, slide: bool = False, relation: bool = False
) -> list[dict[str, str]]:
    what = FIGURES.get(figure, FIGURES["method"])
    lang = "영어로" if language == "en" else "한국어로"
    return [
        {
            "role": "system",
            "content": _RULES.replace("{max_nodes}", str(diagram_shapes.MAX_NODES))
            + (_SLIDE_RULES if slide else ""),
        },
        {
            "role": "user",
            "content": (
                f"그릴 것: {what}{_RELATION if relation else ''}\n"
                f"노드 이름과 캡션은 {lang} 쓴다.\n\n설명:\n{description.strip()}"
            ),
        },
    ]


_BLOCK = re.compile(r"```mermaid\s*\n(.*?)```", re.S)
_JSON = re.compile(r"```json\s*\n(.*?)```", re.S)
_CAPTION = re.compile(r"^\s*(?:그림|Figure)\s*[:：]\s*(.+)$", re.M)


def _parse_kind(
    text: str, language: str, *, band: bool = False, material: str = "", described: str = ""
) -> tuple[str, str] | None:
    """Stored source and caption from an answer filling a figure kind, else None; `band` for a
    slide's figure strip; slots kept to what `described` (the figure's description) and
    `material` say (`figure_kinds.grounded`)."""
    block = _JSON.search(text)
    if not block:
        return None
    try:
        data = json.loads(block.group(1))
    except ValueError:
        return None
    if isinstance(data, dict):
        data["band"] = band
    slots = figure_kinds.spec(data, language)
    if slots is None:
        return None
    slots = figure_kinds.grounded(slots, material, described)
    caption = _CAPTION.search(text[block.end():])
    return figure_kinds.to_source(slots), (caption.group(1).strip() if caption else "")


def _parse(text: str) -> tuple[str, str]:
    """Mermaid source and caption from the answer."""
    block = _BLOCK.search(text)
    source = (block.group(1) if block else text).strip()
    # style lines would override the house palette
    source = "\n".join(
        line
        for line in source.splitlines()
        if not re.match(r"^\s*(style|classDef|linkStyle)\b", line)
    )
    source = _mend(source)
    after = text[block.end() :] if block else ""
    caption = _CAPTION.search(after)
    return source, (caption.group(1).strip() if caption else "")


#: mixed bracket shapes mermaid refuses → one shape
_MIXED = (
    (re.compile(r"\{\(([^)}]*)\)\}"), r"(\1)"),
    (re.compile(r"\(\{([^)}]*)\}\)"), r"{\1}"),
    (re.compile(r"\[\{([^\]}]*)\}\]"), r"{\1}"),
    (re.compile(r"\{\[([^\]}]*)\]\}"), r"[\1]"),
)


def _mend(source: str) -> str:
    """Rewrite mixed bracket shapes to one valid shape."""
    for pattern, replacement in _MIXED:
        source = pattern.sub(replacement, source)
    return source


#: kinds a method figure (a model's or system's structure) is never drawn as
_NOT_METHOD = ("steps", "messages")
#: figures that are structures (a concept's parts and relations too): never a line of phases or
#: a talk between parties
_STRUCTURE = ("method", "concept")


async def _fixed_kind(
    description: str, figure: str, model: str, api_key: str, language: str, slide: bool,
    material: str = "",
) -> tuple[tuple[str, str] | None, dict[str, Any]]:
    """`((source, caption) | None, usage)`: the figure as a fixed kind when its shape is one."""
    what = FIGURES.get(figure, FIGURES["method"])
    text, usage = await _complete(
        model, figure_kinds.choose_messages(description, what), api_key, max_tokens=16
    )
    kind = figure_kinds.chosen(text)
    if kind is None or (kind in _NOT_METHOD and figure in _STRUCTURE):
        # a method figure is a structure, never a line of phases or a talk between parties
        return None, usage
    text, more = await _complete(
        model, figure_kinds.fill_messages(kind, description, language, material), api_key,
        max_tokens=1600,
    )
    usage = _added(usage, more)
    drawn = _parse_kind(text, language, band=slide, material=material, described=description)
    got = (figure_kinds.from_source(drawn[0]) or {}).get("kind") if drawn else None
    # stages written without their tasks come back as a line of steps
    if got is None or (got != kind and (kind, got) != ("stages", "steps")) or (
            got in _NOT_METHOD and figure in _STRUCTURE):
        log.info("figure slots for %s did not make the figure; drawing it as mermaid", kind)
        return None, usage
    return drawn, usage


async def draw(
    *,
    description: str,
    figure: str,
    model: str,
    api_key: str,
    language: str = "ko",
    broken: str = "",
    error: str = "",
    slide: bool = False,
    material: str = "",
    relation: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    """One figure: (source, caption, usage); broken/error for one retry; `material`, the text
    the figure goes with, gives a fixed-shape figure its values; `relation`, things and how
    they relate: no fixed shape, every line named."""
    messages = _messages(description, figure, language, slide, relation)
    if broken:
        messages.append({"role": "assistant", "content": f"```mermaid\n{broken}\n```"})
        messages.append(
            {
                "role": "user",
                "content": (
                    "위 mermaid 는 그리지 못했다. 오류: "
                    f"{error[:300] or '문법 오류'}\n"
                    "같은 그림을 문법만 고쳐 다시 써라. 규칙의 네 가지 노드 모양만 쓰고, "
                    "괄호를 섞지 말고, 화살표 양끝은 정의된 id 만 써라."
                ),
            }
        )
    if not broken and not relation:
        # a figure with a fixed shape: its slots, drawn to that shape
        kind, usage = await _fixed_kind(
            description, figure, model, api_key, language, slide, material)
        if kind is not None:
            return (*kind, usage)
    else:
        usage = {}
    text, more = await _complete(model, messages, api_key, max_tokens=1600)
    usage = _added(usage, more)
    source, caption = _parse(text)
    if "flowchart" not in source and "graph" not in source:
        raise ValueError("no_diagram")
    return source, caption, usage


#: figure accent outside a deck
ACCENT = "#2563EB"

#: retry note for sources the shapes can't draw
_NOT_DRAWABLE = (
    "이 그림판은 flowchart 만 그린다. 첫 줄을 `flowchart LR` 또는 `flowchart TB` 로 하고, "
    "노드를 {n}개 이하로 줄여라."
)


class Undrawable(ValueError):
    """Figure undrawable after rewrite, or no renderer; usage still chargeable."""

    def __init__(self, reason: str, usage: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.usage = usage or {}


def _added(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    keys = set(left) | set(right)
    return {
        k: int(left.get(k) or 0) + int(right.get(k) or 0)
        for k in keys
        if isinstance(left.get(k, 0), int | float) and isinstance(right.get(k, 0), int | float)
    }


async def draw_native(
    *,
    description: str,
    figure: str,
    model: str,
    api_key: str,
    language: str = "ko",
    slide: bool = False,
    accent: str = ACCENT,
    material: str = "",
    relation: bool = False,
    wide: bool = False,
) -> tuple[str, str, dict[str, Any], bytes]:
    """One figure drawn natively to PNG: (source, caption, usage, png); no fallback; `wide`, a
    figure on its own page, is laid out landscape."""
    source, caption, usage = await draw(
        description=description, figure=figure, model=model, api_key=api_key,
        language=language, slide=slide, material=material, relation=relation,
    )
    if diagram_shapes.parse(source) is None:
        log.info("figure source not drawable as shapes; asking for a flowchart once")
        try:
            source, again, more = await draw(
                description=description, figure=figure, model=model, api_key=api_key,
                language=language, slide=slide, broken=source,
                error=_NOT_DRAWABLE.format(n=diagram_shapes.MAX_NODES), relation=relation,
            )
        except ValueError as exc:
            raise Undrawable("not_drawable", usage) from exc
        usage = _added(usage, more)
        caption = again or caption
        if diagram_shapes.parse(source) is None:
            raise Undrawable("not_drawable", usage)
    # `wide` only when asked: the deck and report callers draw to their own boxes
    png = await diagram_render.render_png(
        source, accent or ACCENT, **({"wide": True} if wide else {}))
    if not png:
        log.warning("figure not drawn: the picture renderer did not answer")
        raise Undrawable("renderer_unavailable", usage)
    return source, caption, usage, png


__all__ = ["ACCENT", "FIGURES", "Undrawable", "draw", "draw_native"]
