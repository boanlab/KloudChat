"""Image generation. OpenRouter models: chat/completions with `modalities`, aspect via
image_config and prompt, an edit sends the source picture as an image content part. KloudLLM's
self-hosted models (`local/`): `/images/generations` (JSON, aspect as a size) and
`/images/edits` (multipart, the source as a file), answered with `data[0].b64_json`."""

from __future__ import annotations

import base64
import binascii
import io
import json
import logging
import re
import uuid
from dataclasses import dataclass
from math import gcd
from typing import Any

import httpx
from PIL import Image

from app.services import files as file_service
from app.services import image_text, settings_store, thinking, usage_fields

log = logging.getLogger(__name__)

#: per image, generated one at a time
_TIMEOUT = 180.0
#: self-hosted diffusion queues on one GPU
_SELF_HOSTED_TIMEOUT = 420.0
#: route prefix of self-hosted models; `_local_size` maps the ratio to a size
_SELF_HOSTED = ("local/",)

#: style chip → prompt Style sentence
_STYLE_PHRASE = {
    "도식": (
        "Style: clean academic vector diagram, white background, rounded boxes with thin "
        "borders, thin labeled connectors, restrained palette of two or three hues "
        "(navy, teal, amber), sans-serif labels, no decoration, no gradients, no icons that "
        "are not part of the system. Suitable for a paper figure or a technical slide"
    ),
    "인포그래픽": (
        "Style: clean educational infographic, white background, three or four flat hues, "
        "simple geometric icons, clear visual hierarchy with one focal element, generous "
        "spacing, sans-serif labels. Suitable for a lecture opening or a review article"
    ),
    "미니멀": (
        "Style: minimal flat illustration, generous whitespace, one or two hues on a plain "
        "ground, no texture, no outlines heavier than a hairline"
    ),
    "사진": (
        "Style: photorealistic photograph, natural light, shallow depth of field, true "
        "colour, no text, no watermark, no illustration"
    ),
    "일러스트": (
        "Style: editorial illustration, confident hand-drawn linework, flat colour fills in "
        "a limited palette, textured paper feel, no photorealism"
    ),
    "3D 렌더": (
        "Style: clean 3D render, soft studio lighting, subtle material detail, neutral "
        "backdrop, no text"
    ),
    "수채화": (
        "Style: watercolour painting, visible paper texture, soft bleeding edges, light "
        "washes, no hard outlines"
    ),
}

#: styles drawn as shapes or a chart: their labels are the diagram's own
FIGURE_STYLES = frozenset({"도식", "구조도", "흐름도", "개념도", "차트"})

#: screen chips (mirrored in web's STYLE_GROUPS): the picture model's looks, then the
#: figures drawn as shapes or a chart, then the prompt as written. 도식, 미니멀 and 3D 렌더
#: are accepted (document figures pass 미니멀) but not offered.
STYLE_CHOICES = [
    "자동",
    "사진",
    "일러스트",
    "인포그래픽",
    "수채화",
    "구조도",
    "흐름도",
    "개념도",
    "차트",
    "없음",
]

#: label handling by labels value; else planner decides
_LABEL_RULE = {
    "ko": "Labels are allowed and must be the exact Korean strings from the request, written "
    "into the prompt in quotes beside each element, never translated or paraphrased; no other "
    "text",
    "en": "Labels are allowed and must be in English, short, spelled correctly; no other text",
    "none": "No text anywhere: no labels, no captions, no letters, no numbers",
}

#: request → structured picture prompt
_PLANNER_PROMPT = """너는 그림 모델(Gemini Image, GPT Image)에 줄 프롬프트를 쓰는 기획자다.
아래 요청을 그림 모델이 그대로 따를 수 있는 **영어 프롬프트 하나**로 바꿔라.

프롬프트의 형식 — 이 순서로, 문단을 나눠서:
1. 첫 문장: 무엇을 그리는지와 쓰임 (a system diagram of …, for a lecture slide).
2. 구도: 화면 어디에 무엇이 오는지 — top-left, center, right, bottom — 요소마다 이름과
   생김새(rounded rectangle, cylinder, circle, icon of …). 요소는 요청에 있는 것만.
3. 관계: 화살표·연결의 방향 (도식·흐름일 때). 화살표 위의 말은 요청이 그 흐름에 이름을
   준 경우에만 적는다(「원수」, 「100ms 윈도」). 이름이 없으면 화살표는 글자 없이 그리고,
   양끝 요소의 이름이나 "A -> B" 같은 관계 설명을 화살표 위에 쓰지 마라.
4. 글자: {label_rule}.
5. 마지막 줄 "Style: …" — 팔레트(색 이름 2~4개), 배경, 선 굵기, 글꼴 계열, 무엇에 쓸
   그림인지. {style_rule}

규칙:
- 요청에 없는 사실(숫자, 이름, 단계)을 지어내지 마라. 사용자가 적은 이름·라벨은 그대로 옮긴다.
- 사진·장면·인물이면 구도·조명·렌즈·시간대를 적고, 화살표나 상자를 넣지 마라.
- 슬라이드나 문서 화면 전체를 그리지 마라 — 그림 하나만.
- 120~220 단어. 프롬프트만 출력하고 설명·머리말·따옴표·코드펜스는 붙이지 마라.
{figure_rule}
형식 보기 — **모양만 따르고 낱말은 옮기지 마라.** 아래 보기의 요소·화살표 이름·용도는
보기의 것이고, 네 답의 요소·이름은 전부 요청에서 가져온다:
---
A process diagram of a small-town drinking-water treatment plant, for a middle-school
science handout.

Left to right across the canvas: River Intake ("취수", rounded rectangle with a wave
icon) -> Coagulation Tank ("응집", rounded rectangle) -> Sedimentation Basin ("침전",
wide low rectangle) -> Sand Filter ("여과", rectangle with a dotted fill) ->
Chlorination ("소독", small cylinder) -> Storage Tower ("배수지", tall cylinder, drawn
larger). Below the basin, a small Sludge Out box ("슬러지 배출").

Arrows: Intake -> Coagulation labeled "원수"; Basin -> Sludge Out, dashed, labeled
"침전물"; Filter -> Chlorination -> Storage labeled "정수". Every other arrow is plain,
with no text on it.

Labels in Korean, exactly the quoted strings, short. No other text.

Style: clean educational infographic, white background, blue / sand / green palette,
simple geometric icons, sans-serif labels. Suitable for a printed handout.
---
A photograph of a university library reading room at golden hour, for a brochure cover.

Wide shot from the entrance, long oak tables receding to tall windows on the far wall,
warm low sun through the glass, a few students reading, no one facing the camera.
35mm lens, eye level, soft shadows.

No text anywhere.

Style: photorealistic, natural light, true colour, calm and quiet mood.
---

요청: {request}"""

_STYLE_RULE_AUTO = (
    "프리셋이 없다. 요청이 무엇인지 보고 골라라 — 구조·흐름·비교면 clean academic vector "
    "diagram, 설명 그림이면 educational infographic, 장면·인물·제품이면 photograph 나 "
    "illustration."
)

_FIGURE_RULE = (
    "- 이 그림은 문서나 슬라이드 **안에** 들어간다. 제목·캡션·범례·페이지 틀 없이 그림 "
    "하나, 한 가지 주제, 작게 봐도 읽히게. 글자는 넣지 마라.\n"
)

#: in-slide/section picture: one figure, no text, no frame
_FIGURE_CLAUSE = (
    "a single illustrative figure to sit inside a document, not a page of its "
    "own: no text, no words, no letters, no title, no caption, no labels or "
    "legends, no slide or page frame, no user-interface chrome, one subject on "
    "an uncluttered ground, legible at a small size"
)

_DATA_URL = re.compile(r"^data:(image/[a-z+]+);base64,(.+)$", re.S)


class ImageError(RuntimeError):
    """Generation failed; user-facing message."""


@dataclass(slots=True)
class GeneratedImage:
    data: bytes
    mime: str
    input_tokens: int
    output_tokens: int
    #: 0 when unreadable
    width: int = 0
    height: int = 0
    #: upstream charge when reported (OpenRouter `usage.cost`)
    cost_usd: float | None = None

    @property
    def aspect(self) -> str:
        """Produced ratio ("16:9") or ""."""
        if not self.width or not self.height:
            return ""
        divisor = gcd(self.width, self.height)
        return f"{self.width // divisor}:{self.height // divisor}"


def _measure(data: bytes) -> tuple[int, int]:
    """(width, height), or (0, 0); never raises."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return int(image.width), int(image.height)
    except Exception as exc:  # noqa: BLE001 — any decode failure means unknown
        log.info("could not measure generated image: %s", exc)
        return 0, 0


#: image-only models that honour image_config.aspect_ratio
_ASPECT_FAMILIES = ("seedream", "grok-imagine", "recraft", "gpt-5.4-image")


def honours_aspect(model_id: str) -> bool:
    """Whether image_config.aspect_ratio is honoured (Gemini, self-hosted, _ASPECT_FAMILIES)."""
    lowered = model_id.lower()
    return (
        "gemini" in lowered
        or lowered.startswith(("google/", *_SELF_HOSTED))
        or any(family in lowered for family in _ASPECT_FAMILIES)
    )


#: GPT-5 Image, GPT-5.4 Image 2, …: a chat model that also draws
_GPT_IMAGE = re.compile(r"gpt-[0-9.]+-image")


def modalities_for(model_id: str) -> list[str]:
    """OpenRouter refuses image+text on image-only models; Gemini and GPT Image answer in both."""
    lowered = model_id.lower()
    if "gemini" in lowered or _GPT_IMAGE.search(lowered) or lowered.startswith(_SELF_HOSTED):
        return ["image", "text"]
    return ["image"]


#: Picture models that change a given picture as told. Recraft V4.1 is left out (keeps the
#: background and refuses `image_config` on edits); Z-Image and Qwen-Image draw from text alone;
#: Qwen-Image-Edit 2511 edits (`/images/edits`).
#: Read only when the gateway's `model_info` does not say (`kloudllm_edits_images`).
EDITING_MODELS = frozenset(
    {
        "google/gemini-3-pro-image",
        "openai/gpt-5.4-image-2",
        "bytedance-seed/seedream-5-0-flash",
        "x-ai/grok-imagine-image-2.0",
        "local/qwen-image-edit-2511",
    }
)

#: Picture models that only change a given picture: their server answers only
#: `/images/edits` (Qwen-Image-Edit 2511), so they are never asked for a new picture. Read
#: only when the gateway's `model_info` does not say (`kloudllm_draws_images`).
EDIT_ONLY_MODELS = frozenset({"local/qwen-image-edit-2511"})


def edits_images(model_id: str, info: dict[str, Any] | None = None) -> bool:
    """Whether this picture model can change a given picture: the gateway's `kloudllm_edits_images`
    when declared, else `EDITING_MODELS`."""
    declared = (info or {}).get("kloudllm_edits_images")
    if isinstance(declared, bool):
        return declared
    return model_id in EDITING_MODELS


def draws_images(model_id: str, info: dict[str, Any] | None = None) -> bool:
    """Whether this picture model draws from a prompt alone: the gateway's `kloudllm_draws_images`
    when declared, else every model outside `EDIT_ONLY_MODELS`."""
    declared = (info or {}).get("kloudllm_draws_images")
    if isinstance(declared, bool):
        return declared
    return model_id not in EDIT_ONLY_MODELS


#: the longest side a source picture is sent at; larger ones are scaled down first
SOURCE_MAX_SIDE = 2048
#: what the models take as an input picture; any other format goes as PNG
_SOURCE_MIMES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


@dataclass(slots=True)
class SourceImage:
    """The picture an edit starts from, ready to send."""

    data: bytes
    mime: str
    width: int
    height: int

    @property
    def data_url(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode()}"


def source_image(data: bytes) -> SourceImage:
    """The stored picture as sent: scaled to `SOURCE_MAX_SIDE`, PNG unless PNG/JPEG/WebP."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            kind = image.format or ""
            width, height = image.size
            if kind in _SOURCE_MIMES and max(width, height) <= SOURCE_MAX_SIDE:
                return SourceImage(data, _SOURCE_MIMES[kind], width, height)
            picture = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            picture.thumbnail((SOURCE_MAX_SIDE, SOURCE_MAX_SIDE))
            out = io.BytesIO()
            picture.save(out, "PNG")
            return SourceImage(out.getvalue(), "image/png", picture.width, picture.height)
    except Exception as exc:  # noqa: BLE001 — any decode failure: not a picture to edit
        raise ImageError("수정할 이미지를 읽지 못했습니다. 다른 이미지로 다시 시도하세요.") from exc


def edit_prompt(instruction: str, *, design: str = "") -> str:
    """The instruction as sent with the source picture; the stored prompt stays as typed."""
    parts = [
        f"Edit the attached image: {instruction.strip().rstrip('.').strip()}",
        "Make the change clearly visible. Keep the subjects, layout and text that the "
        "instruction does not mention; whatever it does mention — an object, or the overall "
        "style, colour, brightness or season — is to be changed fully",
    ]
    if design.strip():
        parts.append(design.strip())
    return ". ".join(parts)


#: composer ratios; 16:9 default
OFFERED_ASPECTS: tuple[str, ...] = ("16:9", "9:16", "4:3", "1:1")


def aspects_for(model_id: str) -> list[str]:
    """Composer ratios for this model (published with the catalogue)."""
    return list(OFFERED_ASPECTS) if honours_aspect(model_id) else ["1:1"]


def compose_prompt(
    prompt: str,
    *,
    aspect: str,
    style: str,
    design: str = "",
    figure: bool = False,
    square_only: bool = False,
    labels: str = "",
) -> str:
    """Prompt as sent; later phrases win; stored prompt stays as typed."""
    parts = [prompt.strip().rstrip(".").strip()]
    if figure:
        parts.append(_FIGURE_CLAUSE)
    # chosen text option holds with or without the planner
    if rule := _LABEL_RULE.get(labels):
        parts.append(rule)
    phrase = _STYLE_PHRASE.get(style)
    # planned prompt ends with its own Style line
    if phrase and "\nStyle:" not in prompt:
        parts.append(phrase)
    if design.strip():
        parts.append(design.strip())
    if square_only:
        # stated so the model composes square instead of clipping
        parts.append(
            "The canvas is square: compose everything to fit fully inside it with a clear "
            "margin on all sides; nothing may touch or cross the edge"
        )
    elif aspect and aspect != "1:1":
        parts.append(_shape_note(aspect))
    return ". ".join(p for p in parts if p)


_QUOTED_HANGUL = re.compile(r'["“「]([^"”」\n]*[가-힣][^"”」\n]*)["”」]')
_SENTENCE_END = re.compile(r"(?<=[.;])\s+")


def strip_foreign_labels(prompt: str, request: str) -> str:
    """The prompt without sentences quoting Korean text absent from the request: a picture
    model draws whatever is quoted."""
    asked = "".join(request.split())
    lines = []
    for line in prompt.split("\n"):
        kept = [
            sentence
            for sentence in _SENTENCE_END.split(line)
            if all("".join(found.split()) in asked for found in _QUOTED_HANGUL.findall(sentence))
        ]
        lines.append(" ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


async def plan(
    request: str,
    *,
    style: str,
    labels: str,
    figure: bool,
    model: str,
    api_key: str,
) -> tuple[str, dict[str, int]]:
    """(prompt, usage): structured picture prompt, or the request on planner failure."""

    label_rule = _LABEL_RULE.get(labels) or (
        "Decide from the request: a diagram or infographic carries short labels in the "
        "language the request is written in — the request's own words, quoted beside each "
        "element, never translated; a photograph, scene or object carries no text"
    )
    style_rule = (
        f"프리셋이 있다: 이 줄을 그대로 살려서 마지막 줄로 써라 — {_STYLE_PHRASE[style]}"
        if style in _STYLE_PHRASE
        else _STYLE_RULE_AUTO
    )
    prompt = _PLANNER_PROMPT.format(
        label_rule=label_rule,
        style_rule=style_rule,
        figure_rule=_FIGURE_RULE if figure else "",
        request=request.strip()[:2000],
    )
    base, _ = await settings_store.litellm_config()
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(90.0, connect=10.0),
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 700,
                    "temperature": 0.4,
                    **thinking.switch(model),
                },
            )
            if thinking.refused(model, response):
                # retry without the refused switch
                body = json.loads(response.request.content or b"{}")
                body.pop("reasoning", None)
                body.update(thinking.switch(model))
                response = await client.post("/v1/chat/completions", json=body)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("image prompt planner failed, sending the request as typed: %s", exc)
        return request.strip(), {"inputTokens": 0, "outputTokens": 0}
    raw = payload.get("usage") or {}
    text = str((payload.get("choices") or [{}])[0].get("message", {}).get("content") or "")
    text = strip_foreign_labels(_unfenced(text), request)
    if len(text) < 40 or "Style:" not in text:
        log.info("image prompt planner answered oddly; sending the request as typed")
        return request.strip(), usage_fields.spent(raw)
    return text, usage_fields.spent(raw)


def _unfenced(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\n?", "", text).rstrip("`").strip()
    return text.strip().strip('"').strip()


def _shape_note(aspect: str) -> str:
    """Aspect as ratio plus orientation word (word honoured more reliably)."""
    try:
        wide, tall = (float(part) for part in aspect.split(":", 1))
    except ValueError:
        return f"aspect ratio {aspect}"
    if wide > tall:
        return f"aspect ratio {aspect}, landscape orientation, wider than it is tall"
    if tall > wide:
        return f"aspect ratio {aspect}, portrait orientation, taller than it is wide"
    return f"aspect ratio {aspect}, square"


def _extract(message: dict[str, Any]) -> tuple[bytes, str]:
    images = message.get("images") or []
    if not images:
        # prose instead of an image: refusal
        text = (message.get("content") or "").strip()
        raise ImageError(text[:200] or "이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.")

    url = (images[0].get("image_url") or {}).get("url") or ""
    match = _DATA_URL.match(url)
    if not match:
        raise ImageError("이미지 응답 형식을 해석하지 못했습니다.")
    try:
        return base64.b64decode(match.group(2)), match.group(1)
    except (binascii.Error, ValueError) as exc:
        raise ImageError("이미지 데이터가 손상되었습니다.") from exc


#: image_config.aspect_ratio values; other models ignore it
_RATIOS = {"1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"}


_EDIT_PLANNER_PROMPT = (
    "Rewrite this picture-editing request as one clear English instruction for an "
    "image-editing model. Say what to change and, when the request is about the whole "
    "picture (style, medium, brightness, colour grade, season, time of day, weather), say "
    'so with "the whole image". Keep every quoted string exactly as written, in its own '
    "language. Make the change explicit: for a style or medium name its visible traits "
    "(a watercolor: soft washes, visible paper texture), for brightness or colour say how "
    "strongly (much, clearly) and in which direction. Add nothing else the request does not "
    "ask for. Output only the instruction, one or two sentences.\n\nRequest: {request}"
)

_HANGUL = re.compile(r"[가-힣]")


async def plan_edit(request: str, *, model: str, api_key: str) -> str:
    """The edit instruction in English for an in-house editing model, which follows Korean
    whole-picture edits (a style, brightness) far less than the same words in English. A failed
    planner, or an answer that lost a quoted string, gives the request as typed."""
    if not _HANGUL.search(request):
        return request
    base, _ = await settings_store.litellm_config()
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(60.0, connect=10.0),
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "user",
                            "content": _EDIT_PLANNER_PROMPT.format(request=request.strip()[:1000]),
                        }
                    ],
                    "max_tokens": 200,
                    "temperature": 0.2,
                    **thinking.switch(model),
                },
            )
            response.raise_for_status()
            answer = response.json()
            usage_fields.note(model, usage_fields.spent(answer.get("usage")))
            text = str(
                (answer.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            )
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("image edit planner failed, sending the instruction as typed: %s", exc)
        return request
    text = _unfenced(text)
    quoted = re.findall(r"""["'“‘「]([^"'”’」\n]+)["'”’」]""", request)
    if len(text) < 8 or _HANGUL.search(text.replace("\n", " ")) and not quoted:
        return request
    return text if all(q in text for q in quoted) else request


async def plan_text_overlay(
    request: str,
    strings: list[str],
    *,
    model: str,
    api_key: str,
    usage: dict[str, int] | None = None,
) -> tuple[str, list[image_text.Line]]:
    """(picture prompt with no text, placed lines) for an in-house picture model; the planner
    decides only where each quoted string goes. A failed planner gives the request without its
    quoted words and the default layout."""
    base, _ = await settings_store.litellm_config()
    raw = ""
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(90.0, connect=10.0),
        ) as client:
            response = await client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [
                        {"role": "user", "content": image_text.layout_request(request, strings)}
                    ],
                    "max_tokens": 900,
                    "temperature": 0.3,
                    **thinking.switch(model),
                },
            )
            response.raise_for_status()
            payload = response.json()
            if usage is not None:
                usage.update(usage_fields.spent(payload.get("usage") or {}))
            raw = str(
                (payload.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            )
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("image text layout planner failed, using the default layout: %s", exc)
    return image_text.parse_plan(raw, strings, request)


async def generate(
    *,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    aspect: str = "",
    source: SourceImage | None = None,
) -> GeneratedImage:
    """One picture, or ImageError. With `source`, the picture goes beside the prompt as an image
    content part and keeps its own shape (no `image_config`: Recraft refuses it on edits).
    A `local/` model goes to the images endpoints instead (`_generate_local`)."""
    if model.lower().startswith(_SELF_HOSTED):
        return await _generate_local(
            base_url=base_url, api_key=api_key, model=model, prompt=prompt, aspect=aspect,
            source=source,
        )
    content: str | list[dict[str, Any]] = prompt
    if source is not None:
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": source.data_url}},
        ]
    payload: dict = {
        "model": model,
        "modalities": modalities_for(model),
        "messages": [{"role": "user", "content": content}],
    }
    if aspect in _RATIOS and source is None:
        payload["image_config"] = {"aspect_ratio": aspect}
    timeout = _SELF_HOSTED_TIMEOUT if model.lower().startswith(_SELF_HOSTED) else _TIMEOUT
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{base_url.rstrip('/')}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
            )
    except httpx.HTTPError as exc:
        log.warning("image request failed: %s", exc)
        raise ImageError("이미지 생성 서버에 연결하지 못했습니다.") from exc

    if response.status_code >= 400:
        detail = response.text[:200]
        log.warning("image generation %s: %s", response.status_code, detail)
        raise ImageError("이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.")

    body = response.json()
    choices = body.get("choices") or []
    if not choices:
        raise ImageError("이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.")
    data, mime = _extract(choices[0].get("message") or {})
    usage = body.get("usage") or {}
    width, height = _measure(data)
    return GeneratedImage(
        data=data,
        mime=mime,
        width=width,
        height=height,
        input_tokens=int(usage.get("prompt_tokens") or 0),
        # image_tokens already in completion_tokens
        output_tokens=int(usage.get("completion_tokens") or 0),
        cost_usd=_reported_cost(usage),
    )


#: WIDTHxHEIGHT per aspect for self-hosted picture models. Qwen-Image's are the ones its card
#: lists; the rest are about one megapixel in multiples of 16.
_QWEN_SIZES = {
    "1:1": "1328x1328", "16:9": "1664x928", "9:16": "928x1664", "4:3": "1472x1104",
    "3:4": "1104x1472", "3:2": "1584x1056", "2:3": "1056x1584",
}
_MEGAPIXEL_SIZES = {
    "1:1": "1024x1024", "16:9": "1360x768", "9:16": "768x1360", "4:3": "1152x864",
    "3:4": "864x1152", "3:2": "1248x832", "2:3": "832x1248", "4:5": "896x1120",
    "5:4": "1120x896", "21:9": "1568x672",
}

#: Per self-hosted family: sizes and the sampling its card recommends (vllm-omni extras,
#: passed through by LiteLLM). `qwen-image-edit` is listed before `qwen-image`, whose key is
#: part of its name; an edit takes the size of its source picture.
_LOCAL_FAMILIES: dict[str, dict[str, Any]] = {
    "qwen-image-edit": {
        "sizes": {},
        "params": {"num_inference_steps": 40, "true_cfg_scale": 4.0, "guidance_scale": 1.0,
                   "negative_prompt": " "},
    },
    "qwen-image": {
        "sizes": _QWEN_SIZES,
        "params": {"num_inference_steps": 30, "true_cfg_scale": 4.0, "negative_prompt": " "},
    },
    "z-image": {"sizes": _MEGAPIXEL_SIZES,
                "params": {"num_inference_steps": 9, "guidance_scale": 0.0}},
    "flux2-klein": {"sizes": _MEGAPIXEL_SIZES,
                    "params": {"num_inference_steps": 4, "guidance_scale": 1.0}},
}


def _local_family(model: str) -> dict[str, Any]:
    name = model.lower()
    found = (family for key, family in _LOCAL_FAMILIES.items() if key in name)
    return next(found, _LOCAL_FAMILIES["z-image"])


def _local_size(model: str, aspect: str) -> str:
    """`WIDTHxHEIGHT` a self-hosted model draws `aspect` at (its square when not listed)."""
    sizes = _local_family(model)["sizes"] or _MEGAPIXEL_SIZES
    return sizes.get(aspect) or sizes["1:1"]


async def _local_url(url: str, root: str, headers: dict[str, str]) -> tuple[bytes, str]:
    """The picture behind a local model's `data[0].url`: a `data:` URL, or an address on the
    gateway's own origin (never another host: the key goes with it). Empty when neither."""
    if url.startswith("data:"):
        head, _, payload = url.partition(",")
        mime = head[5:].split(";", 1)[0] or "image/png"
        if not mime.startswith("image/") or ";base64" not in head:
            return b"", "image/png"
        return base64.b64decode(payload, validate=True), mime
    target, gateway = httpx.URL(url), httpx.URL(root)
    if not url or (target.scheme, target.host, target.port) != (
            gateway.scheme, gateway.host, gateway.port):
        return b"", "image/png"
    async with httpx.AsyncClient(timeout=_SELF_HOSTED_TIMEOUT) as client:
        response = await client.get(target, headers=headers)
    mime = response.headers.get("content-type", "").split(";", 1)[0]
    if response.status_code >= 400 or not mime.startswith("image/"):
        return b"", "image/png"
    return response.content, mime


async def _generate_local(
    *, base_url: str, api_key: str, model: str, prompt: str, aspect: str,
    source: SourceImage | None,
) -> GeneratedImage:
    """One picture from a `local/` model: `/images/generations`, or `/images/edits` with a
    source picture. Self-hosted pictures cost nothing."""
    params = _local_family(model)["params"]
    headers = {"Authorization": f"Bearer {api_key}"}
    root = base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=_SELF_HOSTED_TIMEOUT) as client:
            if source is None:
                response = await client.post(
                    f"{root}/images/generations",
                    json={"model": model, "prompt": prompt, "n": 1,
                          "size": _local_size(model, aspect), "response_format": "b64_json",
                          **params},
                    headers=headers,
                )
            else:
                form = {"model": model, "prompt": prompt, "n": "1", "size": "auto",
                        "response_format": "b64_json",
                        **{k: str(v) for k, v in params.items()}}
                extension = source.mime.rsplit("/", 1)[-1]
                response = await client.post(
                    f"{root}/images/edits",
                    data=form,
                    files={"image": (f"source.{extension}", source.data, source.mime)},
                    headers=headers,
                )
    except httpx.HTTPError as exc:
        log.warning("image request failed: %s", exc)
        raise ImageError("이미지 생성 서버에 연결하지 못했습니다.") from exc
    if response.status_code >= 400:
        log.warning("image generation %s: %s", response.status_code, response.text[:200])
        raise ImageError("이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.")
    try:
        first = (response.json().get("data") or [{}])[0] or {}
        b64 = str(first.get("b64_json") or "")
        data = base64.b64decode(b64, validate=True) if b64 else b""
        mime = "image/png"
        if not data:
            # LiteLLM drops `response_format` on /images/generations: a server that then
            # answers with a URL still gives the picture (inline, or on the gateway itself)
            data, mime = await _local_url(str(first.get("url") or ""), root, headers)
    except (ValueError, binascii.Error, AttributeError, IndexError, httpx.HTTPError) as exc:
        raise ImageError("이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.") from exc
    if not data:
        raise ImageError("이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.")
    width, height = _measure(data)
    return GeneratedImage(
        data=data, mime=mime, width=width, height=height,
        input_tokens=0, output_tokens=0, cost_usd=0.0,
    )


def _reported_cost(usage: dict[str, Any]) -> float | None:
    """OpenRouter's charge for the call; per-image models bill flat whatever the token count."""
    cost = usage.get("cost")
    return float(cost) if isinstance(cost, (int, float)) and cost >= 0 else None


def store(user_id: str, image: GeneratedImage) -> tuple[str, str]:
    """Write the blob: (file_id, storage_key)."""
    file_id = uuid.uuid4().hex
    extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(
        image.mime, "png"
    )
    key = file_service.write_blob(user_id, file_id, f"image.{extension}", image.data)
    return file_id, key


__all__ = [
    "EDITING_MODELS",
    "EDIT_ONLY_MODELS",
    "GeneratedImage",
    "ImageError",
    "SourceImage",
    "compose_prompt",
    "draws_images",
    "edit_prompt",
    "edits_images",
    "generate",
    "source_image",
    "store",
]
